"""Ролик «как работает итоговая модель» (docs/model-video.mp4): данные модели → озвучка → кадры → mp4.

Анимация — analysis/video/scene.*: чистая функция времени, кадры снимает Chromium (playwright). Каждая реплика
озвучивается отдельно, и по границам слов картинка привязывается к речи.

Запуск из корня репозитория (с VPN в режиме TUN — с DIRECT_INTERFACE=en0, как в README):
    uv run --group browser --with edge-tts python analysis/model_video.py               # ролик целиком
    uv run --group browser --with edge-tts python analysis/model_video.py --stills 12,40
    uv run --group browser --with edge-tts python analysis/model_video.py --start 30 --end 40 --scale 0.5

Модель — релизная сборка (--artifacts): карта игр, векторы, кандидаты, места до и после ответа и вклад признаков
в ролике настоящие. Пример сессии — как в docs/model.pdf: игрок выбрал «Гонки» и «Головоломки», а отмечает
«интересно» только гонки и игры про машины. Промежуточные файлы — в data/video/.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import hashlib
import json
import os
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from recommender import Recommender
from recommender.data import COLLECTIONS
from recommender.rerank import FEATURES

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "video"
SCENE = Path(__file__).resolve().parent / "video"
OUT = ROOT / "docs" / "model-video.mp4"

W, H = 1920, 1080  # размер кадра
FPS = 30
VOICE = "ru-RU-DmitryNeural"
RATE = "+8%"
ATTEMPTS = 4
LEAD_IN = 0.1  # с такой паузы начинается запись Edge TTS
TAIL = 0.35  # сколько тишины оставить после последнего слова реплики

DEMO_GENRES = ["race", "puzzles"]
DEMO_WORDS = ("гонк", "дрифт", "машин", "авто", "bmw", "тачк")  # «интересно» — гонки и игры про машины
DEMO_CARDS = 4
LISTED = 7  # сколько мест списка кандидатов показано в ролике «до и после»
FAR_TITLE = "Три в ряд"  # непохожая игра на карте: про неё говорит реплика c6b

# Цифры итоговой модели — docs/model.pdf, раздел 6 (2 000 игроков, которых модель не видела).
RESULTS = {
    "hr": {"base": 58.2, "model": 82.5},  # следующая игра игрока оказалась в первых 10 рекомендациях
    "tail": {"base": 16.4, "model": 64.5},  # то же для игр вне топ-200 популярных
    "ms": 9,  # одна карточка на обычном ноутбуке
}


# --- сценарий -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Cue:
    """Реплика озвучки: say — что произносят, sub — что написано в субтитрах, если иначе."""

    scene: str
    say: str
    sub: str = ""


CUES = {
    "c1": Cue("s1", "Во что сыграть дальше? На этот вопрос отвечает наша модель."),
    "c2": Cue("s1", "Сервис показывает по одной игре за раз — и после каждого ответа пересчитывает следующие."),
    "c3": Cue("s2", "Каждая игра — это вектор из 384 чисел."),
    "c4": Cue("s2", "Первая половина — про саму игру: описание, жанры и теги."),
    "c5": Cue("s2", "Вторая — про игроков: если играют одни и те же, векторы похожи."),
    "c6": Cue("s2", "Нарисуем все игры на карте: похожие окажутся рядом."),
    "c6b": Cue(
        "s2",
        f"Вот игра про гонки: вокруг неё похожие, а {FAR_TITLE} — далеко.",
        f"Вот игра про гонки: вокруг неё — похожие, а «{FAR_TITLE}» — далеко.",
    ),
    "c7": Cue("s3", "Игрок — тоже точка на этой карте: вектор его вкуса."),
    "c8": Cue("s3", "«Интересно» подтягивает вектор к игре, а «неинтересно» — отталкивает."),
    "c9": Cue("s3", "Три ответа — и вектор уже уехал в сторону гонок."),
    "c10": Cue("s4", "Дальше — поиск ближайших: берём 300 игр, ближе всех к вектору игрока."),
    "c11": Cue(
        "s4",
        "Отбирают формула «похожесть плюс популярность» и модель САСрек — она знает, "
        "во что играют после понравившегося.",
        "Отбирают формула «похожесть плюс популярность» и модель SASRec — она знает, "
        "во что играют после понравившегося.",
    ),
    "c12": Cue("s5", "Кто из них выйдет первым? Это решает обученная модель — реранкер."),
    "c13": Cue("s5", "Игрок ответил «неинтересно» — и места перераспределились."),
    "c14": Cue(
        "s5", "«Дрифт на БМВ» прыгнул с 22-го места на первое.", "«Дрифт на BMW» прыгнул с 22-го места на первое."
    ),
    "c15": Cue(
        "s5",
        "Он похож на понравившуюся «М5 Асфальт 8» и стоит высоко у САСрек.",
        "Он похож на понравившуюся «М5 Асфальт 8» и стоит высоко у SASRec.",
    ),
    "c16": Cue("s6", "На что смотрит реранкер? Вот вклад каждой группы признаков."),
    "c17": Cue(
        "s6",
        "Больше всего — на формулу и на САСрек: вместе почти половина.",
        "Больше всего — на формулу и на SASRec: вместе почти половина.",
    ),
    "c18": Cue(
        "s6", "Дальше — похожа ли игра на то, что уже понравилось, и её свойства: популярность, оценки, возраст."
    ),
    "c19": Cue("s6", "За качество игры модель добавляет, а за однообразие — штрафует."),
    "c20": Cue("s7", "В итоге модель угадывает следующую игру у 82% игроков. У популярности — 58%."),
    "c21": Cue("s7", "А редкие игры находит в четыре раза чаще."),
    "c22": Cue("s7", "Одна карточка — 9 миллисекунд. Во что сыграете вы?"),
}
SCENES = ["s1", "s2", "s3", "s4", "s5", "s6", "s7"]
GAP = 0.35  # пауза между репликами одной сцены
FADE = 0.8  # переход между сценами: одна гаснет, другая появляется
# Сколько секунд сцена идёт до первой реплики и после последней — в это время картинка договаривает сама.
LEAD = {"s1": 0.5, "s2": 0.4, "s3": 0.4, "s4": 0.4, "s5": 0.4, "s6": 0.4, "s7": 0.4}
HOLD = {"s1": 2.8, "s2": 1.6, "s3": 1.4, "s4": 1.4, "s5": 1.8, "s6": 1.8, "s7": 2.6}

# Признак реранкера → как он называется в ролике.
FEATURE_LABELS = {
    "formula": "оценка формулы",
    "formula_rank": "место в формуле",
    "cf_like_mean": "похожесть на «интересно»",
    "cf_like_max": "похожесть на «интересно»",
    "cf_dis_mean": "похожесть на «неинтересно»",
    "cf_dis_max": "похожесть на «неинтересно»",
    "ct_like_mean": "похожесть на «интересно» (описание)",
    "ct_like_max": "похожесть на «интересно» (описание)",
    "ct_dis_mean": "похожесть на «неинтересно» (описание)",
    "ct_dis_max": "похожесть на «неинтересно» (описание)",
    "seed_sim": "близость к выбранным жанрам",
    "in_genres": "игра из выбранного жанра",
    "liked_genre_share": "общий жанр с «интересно»",
    "pop": "популярность",
    "rating": "рейтинг",
    "log_rating_count": "число оценок",
    "age_days": "возраст игры",
    "has_cf": "есть история игроков",
    "n_liked": "сколько «интересно»",
    "n_disliked": "сколько «неинтересно»",
    "step": "номер карточки в сессии",
    "recent_max_sim": "похожесть на недавние карточки",
    "same_dev_last": "тот же разработчик",
    "item_female_share": "доля девушек среди игроков",
    "seq_score": "оценка SASRec",
    "seq_rank": "место у SASRec",
}
assert set(FEATURE_LABELS) == set(FEATURES), "у каждого признака реранкера должно быть название"
# Группы признаков на диаграмме: ключ, название, признаки.
GROUPS = [
    ("formula", "формула", ("formula", "formula_rank")),
    ("sequence", "SASRec", ("seq_score", "seq_rank")),
    (
        "liked",
        "похожесть на «интересно»",
        ("cf_like_max", "cf_like_mean", "ct_like_max", "ct_like_mean", "liked_genre_share"),
    ),
    ("game", "свойства игры", ("pop", "rating", "log_rating_count", "age_days", "has_cf", "item_female_share")),
    ("genres", "выбранные жанры", ("seed_sim", "in_genres")),
    ("disliked", "похожесть на «неинтересно»", ("cf_dis_max", "cf_dis_mean", "ct_dis_max", "ct_dis_mean")),
    ("session", "ход сессии и повторы", ("n_liked", "n_disliked", "step", "recent_max_sim", "same_dev_last")),
]
assert sorted(f for _, _, feats in GROUPS for f in feats) == sorted(FEATURES), "группы должны покрывать все признаки"


# --- данные модели ------------------------------------------------------------------------------------------------


def is_liked(rec: Recommender, card) -> bool:
    row = rec.row[card.app_id]
    is_race = "race" in rec.games[row]["genre_names"]
    return is_race or any(w in card.title.lower() for w in DEMO_WORDS)


def download(url: str, path: Path) -> bool:
    """Качает обложку. С VPN в режиме TUN Яндекс часто доступен только напрямую: DIRECT_INTERFACE=en0."""
    interface = ["--interface", os.environ["DIRECT_INTERFACE"]] if os.environ.get("DIRECT_INTERFACE") else []
    subprocess.run(["curl", "-s", "--fail", "--max-time", "20", *interface, "-o", str(path), url], check=False)
    return path.exists() and path.stat().st_size > 1000


def cover(url: str | None) -> str | None:
    """Обложка как data:URL (кеш — data/video/covers). Берём крупнее карточки каталога; нет сети — без картинки."""
    if not url:
        return None
    for variant in (url.replace("pjpg464x261", "pjpg928x522"), url):
        path = CACHE / "covers" / (hashlib.sha1(variant.encode()).hexdigest()[:16] + ".jpg")
        if path.exists() or download(variant, path):
            return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()
    return None


def show_order(rec: Recommender, state: tuple[list, list, list, list]) -> list[int]:
    """Строки каталога в порядке показа (формула, SASRec, реранкер, штраф за однообразие) для состояния сессии."""
    sel = rec.selection_scores(rec.personal_scores(*state), state[3])
    cand = np.flatnonzero(np.isfinite(sel))
    return cand[np.argsort(-sel[cand], kind="stable")].tolist()


def model_data(artifacts: Path) -> dict:
    """Всё, что ролик показывает про модель: карта, векторы, кандидаты, места до и после ответа, вклад признаков."""
    rec = Recommender.load(artifacts)
    titles = {g["name"]: g["title"] for g in rec.genres}
    games: dict[int, dict] = {}

    def show_game(row: int) -> int:
        """Добавляет игру каталога в данные ролика, возвращает app_id."""
        g = rec.games[row]
        if g["app_id"] not in games:
            games[g["app_id"]] = {
                "id": g["app_id"],
                "title": g["title"],
                "genres": [titles[n] for n in g["genre_names"] if n not in COLLECTIONS],
                "img": cover(g["image"]),
                "row": int(row),
            }
        return g["app_id"]

    # сессия и состояние после каждого ответа
    liked: list[int] = []
    disliked: list[int] = []
    shown: list[int] = []
    states: list[tuple[list, list, list, list]] = [(liked, disliked, DEMO_GENRES, shown)]
    cards = []
    for _ in range(DEMO_CARDS):
        card, _ = rec.recommend(*states[-1])
        like = is_liked(rec, card)
        cards.append({"id": show_game(rec.row[card.app_id]), "like": like})
        shown = [*shown, card.app_id]
        if like:
            liked = [*liked, card.app_id]
        else:
            disliked = [*disliked, card.app_id]
        states.append((liked, disliked, DEMO_GENRES, shown))
    before, after = states[DEMO_CARDS - 2 : DEMO_CARDS]  # выдача до последнего ответа и после него
    _, explanation = rec.recommend(*after)

    points = rec.game_map()
    xy = np.array([[p["x"], p["y"]] for p in points])
    mover = rec.row[cards[-1]["id"]]
    content_mean = rec.content_part.mean(axis=0)

    def nearest(rows: list[int], part: np.ndarray, k: int) -> list[dict]:
        """k ближайших к карточке игр по одной части вектора; similarity — по ней же."""
        rows = np.array(rows)
        return [
            {"id": show_game(int(rows[i])), "sim": round(float(part[rows[i]] @ part[mover]), 2)}
            for i in np.argsort(-(part[rows] @ part[mover]))[:k]
        ]

    unseen_race = [i for i, g in enumerate(rec.games) if "race" in g["genre_names"] and i not in rec.rows(shown)]
    far = next(i for i, g in enumerate(rec.games) if g["title"] == FAR_TITLE)

    # места до ответа и после: показываем верх списка обеих выдач и саму карточку
    old_rank = {rec.games[r]["app_id"]: i + 1 for i, r in enumerate(show_order(rec, before))}
    new_rank = {rec.games[r]["app_id"]: i + 1 for i, r in enumerate(show_order(rec, after))}
    listed = [*old_rank.keys()][:LISTED] + [*new_rank.keys()][:LISTED] + [cards[-1]["id"]]
    importance = dict(rec.ranker.importance())
    profile = rec.profile_view(*after)
    trajectory = [rec.profile_view(*s)["map"]["profile"] for s in states[:DEMO_CARDS]]

    return {
        "games": games,
        "session": {
            "cards": cards,
            "genres": [titles[g] for g in DEMO_GENRES],
            "liked": liked,
            "disliked": disliked,
            "trajectory": [[p["x"], p["y"]] for p in trajectory],
        },
        "vector": rec.vectors[mover].round(4).tolist(),
        "vector_words": [k["word"] for k in rec.keywords.top(rec.content_part[mover], content_mean, k=5)],
        "neighbours": nearest([i for i in range(len(rec.games)) if i != mover], rec.cf_part, 3),  # те же игроки
        "map": {
            "x": xy[:, 0].round(4).tolist(),
            "y": xy[:, 1].round(4).tolist(),
            "genre": [p.get("genre") for p in points],
            "cand": [int(i) for i in rec.candidates(*after)[0]],
            "near": nearest(unseen_race, rec.vectors, 2),  # похожие гонки
            "far": nearest([far], rec.vectors, 1)[0],  # непохожая игра
        },
        "profile_words": [[k["word"], k["weight"]] for k in profile["keywords"][:6]],
        "rank": {
            "rows": [
                {"id": show_game(rec.row[a]), "before": old_rank.get(a), "after": new_rank.get(a)}
                for a in dict.fromkeys(listed)
            ],
            "shown": shown[DEMO_CARDS - 2],
            "mover": cards[-1]["id"],
            "from": explanation["rank_change"]["before"],
            "to": explanation["rank_change"]["after"],
        },
        "reasons": [
            {"title": FEATURE_LABELS[r["feature"]], "value": round(r["contribution"], 2)}
            for r in sorted(explanation["reasons"], key=lambda r: -r["contribution"])
            if r["contribution"] > 0
        ][:4],
        "because": {
            "id": explanation["similar_to"][0]["app_id"],
            "sim": explanation["similar_to"][0]["similarity"],
        },
        "importance": [
            {
                "key": key,
                "title": title,
                "value": round(100 * sum(importance[f] for f in feats), 1),
                "top": FEATURE_LABELS[max(feats, key=importance.get)],
                "top_value": round(100 * max(importance[f] for f in feats), 1),
            }
            for key, title, feats in GROUPS
        ],
        "results": RESULTS,
    }


# --- озвучка и таймлайн -------------------------------------------------------------------------------------------


async def edge_speech(text: str, voice: str, rate: str) -> tuple[str, bytes, list[list[float]]]:
    """Реплика из Edge TTS: расширение, звук и границы слов [начало, длительность, слово] от начала записи."""
    try:
        import edge_tts
    except ImportError as e:
        raise SystemExit("нужен edge-tts: uv run --group browser --with edge-tts python analysis/model_video.py") from e
    for attempt in range(1, ATTEMPTS + 1):
        audio, words = bytearray(), []
        try:
            speech = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
            async for chunk in speech.stream():
                if chunk["type"] == "audio":
                    audio += chunk["data"]
                elif chunk["type"] == "WordBoundary":
                    words.append([chunk["offset"] / 1e7, chunk["duration"] / 1e7, chunk["text"]])
            if audio and words:
                return ".mp3", bytes(audio), words
        except Exception:  # сервис иногда закрывает соединение, не прислав звук
            words = []
        await asyncio.sleep(2 * attempt)
    raise RuntimeError(f"Edge TTS не озвучил реплику: {text!r}")


def macos_speech(text: str, voice: str) -> tuple[str, bytes, list[list[float]]]:
    """То же голосом macOS (say) — без сети. Границ слов нет: раскладываем их равномерно по длительности."""
    sound = subprocess.run(
        ["say", "-v", voice, "-o", "-", "--data-format=LEI16@22050", "--", text], capture_output=True, check=True
    ).stdout
    words = text.split()
    step = (len(sound) / 2 / 22050 - 2 * LEAD_IN) / len(words)
    return ".aiff", sound, [[LEAD_IN + i * step, step, w] for i, w in enumerate(words)]


def voice_over(cues: dict[str, Cue], voice: str, rate: str, tts: str) -> dict[str, dict]:
    """Звук и границы слов каждой реплики; озвучка кешируется в data/video/voice по тексту, голосу и скорости."""
    folder = CACHE / "voice"
    folder.mkdir(parents=True, exist_ok=True)
    clips, pending = {}, []
    for cid, cue in cues.items():
        key = hashlib.sha1(f"{tts}|{voice}|{rate}|{cue.say}".encode()).hexdigest()[:16]
        meta = folder / f"{key}.json"
        if meta.exists():
            saved = json.loads(meta.read_text(encoding="utf-8"))
            clips[cid] = {"path": folder / saved["file"], "words": saved["words"]}
        else:
            pending.append((cid, key))
    done = [macos_speech(cues[cid].say, voice) for cid, _ in pending] if tts == "say" else []
    if tts == "edge":

        async def speak() -> list[tuple[str, bytes, list[list[float]]]]:
            out = []
            for n, (cid, _) in enumerate(pending):
                out.append(await edge_speech(cues[cid].say, voice, rate))
                print(f"озвучка {n + 1}/{len(pending)}: {cid}", flush=True)
            return out

        done = asyncio.run(speak())
    for (cid, key), (ext, sound, words) in zip(pending, done, strict=True):
        (folder / f"{key}{ext}").write_bytes(sound)
        (folder / f"{key}.json").write_text(
            json.dumps({"file": f"{key}{ext}", "words": words}, ensure_ascii=False), encoding="utf-8"
        )
        clips[cid] = {"path": folder / f"{key}{ext}", "words": words}
    return clips


def timeline(voice: str, rate: str, tts: str) -> tuple[dict, list[tuple[float, Path, float]]]:
    """Раскладывает реплики и сцены по времени. Второе — где начинается каждая реплика и сколько она звучит."""
    clips = voice_over(CUES, voice, rate, tts)
    cues, scenes, opening = {}, {}, 0.0
    for scene in SCENES:
        t = opening + LEAD[scene]
        for cid, cue in CUES.items():
            if cue.scene != scene:
                continue
            end = clips[cid]["words"][-1][0] + clips[cid]["words"][-1][1]  # конец последнего слова
            cues[cid] = {"s": round(t, 3), "e": round(t + end, 3), "ws": clips[cid]["words"], "sub": cue.sub or cue.say}
            t += end + GAP
        scenes[scene] = {"s": round(opening, 3), "e": round(t - GAP + HOLD[scene], 3)}
        opening = scenes[scene]["e"] - FADE
    sound = [(cues[cid]["s"], clip["path"], cues[cid]["e"] - cues[cid]["s"]) for cid, clip in clips.items()]
    return {"duration": scenes[SCENES[-1]]["e"], "fade": FADE, "cues": cues, "scenes": scenes}, sound


def audio_track(sound: list[tuple[float, Path, float]], duration: float, out: Path) -> Path:
    """Все реплики на одной дорожке 48 кГц: каждая со своего момента, тишина после слов подрезана."""
    rate = 48000
    track = np.zeros(int(duration * rate), dtype=np.float32)
    for start, path, speech in sound:
        pcm = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(rate), "-"],
            capture_output=True,
            check=True,
        ).stdout
        clip = np.frombuffer(pcm, dtype=np.float32)[: int((speech + TAIL) * rate)].copy()
        clip[-int(0.08 * rate) :] *= np.linspace(1, 0, int(0.08 * rate), dtype=np.float32)
        at = int(start * rate)
        track[at : at + len(clip)] += clip
    with wave.open(str(out), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes((np.clip(track, -1, 1) * 32767).astype("<i2").tobytes())
    return out


# --- кадры и сборка -----------------------------------------------------------------------------------------------


@contextlib.contextmanager
def open_scene(data: dict, tl: dict, scale: float):
    """Страница анимации в headless Chromium, готовая к renderAt(t)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--disable-gpu-vsync",
                "--force-device-scale-factor=1",
                "--hide-scrollbars",
                "--font-render-hinting=none",
            ]
        )
        page = browser.new_page(viewport={"width": round(W * scale), "height": round(H * scale)}, device_scale_factor=1)
        init = f"window.DATA = {json.dumps(data, ensure_ascii=False)};\nwindow.TL = {json.dumps(tl)};\n"
        page.add_init_script(init + f"window.SCALE = {scale};")
        page.goto((SCENE / "scene.html").as_uri())
        page.wait_for_function("window.READY === true", timeout=60000)
        try:
            yield page
        finally:
            browser.close()


def stills(data: dict, tl: dict, times: list[float], scale: float) -> None:
    """Отдельные кадры для просмотра: data/video/preview/<секунда>.png."""
    folder = CACHE / "preview"
    folder.mkdir(parents=True, exist_ok=True)
    with open_scene(data, tl, scale) as page:
        for t in times:
            page.evaluate("(t) => window.renderAt(t)", t)
            page.screenshot(path=str(folder / f"t{t:06.2f}.png"))
    print(f"кадры: {folder}")


def video(data: dict, tl: dict, out: Path, fps: int, scale: float, start: float, end: float) -> None:
    """Кадры анимации → mp4 без звука."""
    encoder = subprocess.Popen(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "image2pipe",
            "-framerate",
            str(fps),
            "-i",
            "-",
            # Chromium отдаёт sRGB: кодируем в bt709, иначе плееры читают цвета по bt601
            "-vf",
            "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-tune",
            "animation",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-movflags",
            "+faststart",
            str(out),
        ],
        stdin=subprocess.PIPE,
    )
    try:
        with open_scene(data, tl, scale) as page:
            for n in range(max(1, round((end - start) * fps))):
                page.evaluate("(t) => window.renderAt(t)", start + (n + 0.5) / fps)
                assert encoder.stdin is not None
                encoder.stdin.write(page.screenshot(type="png"))
                if n % 300 == 0:
                    print(f"кадр {n}", flush=True)
    finally:
        if encoder.stdin is not None:
            encoder.stdin.close()
        encoder.wait()
    if encoder.returncode:
        raise SystemExit(f"ffmpeg завершился с кодом {encoder.returncode}")


def mux(silent: Path, sound: list[tuple[float, Path, float]], duration: float, limit: float, out: Path) -> None:
    """Склеить видео с озвучкой (дорожка длиной duration) и выровнять громкость; limit — длина картинки.

    Вместо -shortest длина задана явно: когда видео копируется без перекодирования, а звук длиннее
    хоть на несколько миллисекунд, ffmpeg 9.1 не завершает склейку (озвучка Светланой висела часами)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(silent),
            "-i",
            str(audio_track(sound, duration, CACHE / "voice.wav")),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            # loudnorm внутри работает на 192 кГц — без явной частоты дорожка выйдет нестандартной
            "-ar",
            "48000",
            "-b:a",
            "192k",
            "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-t",
            f"{limit:.6f}",
            "-movflags",
            "+faststart",
            str(out),
        ],
        check=True,
    )
    print(f"готово: {out} ({out.stat().st_size / 1e6:.1f} МБ)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ролик о том, как работает итоговая модель")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "data" / "release" / "model", help="сборка модели")
    parser.add_argument("--out", type=Path, default=OUT, help="куда записать ролик")
    parser.add_argument("--voice", default=VOICE, help="голос Edge TTS или macOS, например Milena")
    parser.add_argument("--rate", default=RATE, help="скорость речи Edge TTS, например +8%%")
    parser.add_argument("--tts", choices=("edge", "say"), default="edge", help="озвучка: Edge TTS или голос macOS")
    parser.add_argument("--fps", type=int, default=FPS)
    parser.add_argument("--scale", type=float, default=1.0, help="масштаб кадра: 0.5 — 960×540, черновая сборка")
    parser.add_argument("--start", type=float, default=0.0, help="снимать с этой секунды")
    parser.add_argument("--end", type=float, default=None, help="снимать по эту секунду")
    parser.add_argument("--stills", default="", help="снять отдельные кадры вместо ролика: 12,40.5")
    parser.add_argument("--no-audio", action="store_true", help="только видео")
    args = parser.parse_args()

    data = model_data(args.artifacts.resolve())
    tl, sound = timeline(args.voice, args.rate, args.tts)
    for key, scene in tl["scenes"].items():
        print(f"{key}: {scene['s']:6.2f}–{scene['e']:6.2f}")
    print(f"длительность {tl['duration']:.1f} с")
    CACHE.mkdir(parents=True, exist_ok=True)
    # таймлайн — рядом с черновиком: по нему сверяют звук и кадры готового ролика
    (CACHE / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), encoding="utf-8")
    if args.stills:
        stills(data, tl, [float(t) for t in args.stills.split(",")], args.scale)
        return
    end = tl["duration"] if args.end is None else min(args.end, tl["duration"])
    if args.no_audio or args.start > 0 or end < tl["duration"]:  # черновик: без звука, в data/video/
        video(data, tl, CACHE / "video.mp4", args.fps, args.scale, args.start, end)
        print(f"черновик без звука: {CACHE / 'video.mp4'}")
    else:
        video(data, tl, CACHE / "video.mp4", args.fps, args.scale, 0.0, end)
        # длина картинки — целое число кадров, звук подрезается по ней
        mux(CACHE / "video.mp4", sound, tl["duration"], max(1, round(end * args.fps)) / args.fps, args.out)


if __name__ == "__main__":
    main()
