/* Ролик о том, как работает итоговая модель. Кадр — чистая функция времени: window.renderAt(t).
   analysis/model_video.py передаёт window.DATA (данные релизной модели), window.TL (кто что говорит и когда)
   и window.SCALE (масштаб кадра). Моменты привязаны к репликам: S("c3") — начало реплики,
   atWord("c3", "384") — когда в ней произносится слово. */

(() => {
  "use strict";

  const DATA = window.DATA;
  const TL = window.TL;
  const FADE = TL.fade;
  document.documentElement.style.zoom = window.SCALE;

  // те же цвета, что в scene.css: canvas их из CSS не читает
  const C = {
    bg: "#16161d",
    text: "#e9e9f2",
    muted: "#a3a3ba",
    dim: "#6a6a84",
    yellow: "#ffd866",
    blue: "#58c4dd",
    teal: "#5cd0b3",
    green: "#83c167",
    red: "#fc6255",
    purple: "#b190c9",
    orange: "#ff9f5a",
    grey: "#9a9ab2",
  };

  // --- математика движения ----------------------------------------------------------------------------------------

  const clamp = (v, lo = 0, hi = 1) => (v < lo ? lo : v > hi ? hi : v);
  const lerp = (a, b, p) => a + (b - a) * p;
  const E = {
    linear: (t) => t,
    out: (t) => 1 - (1 - t) ** 3,
    in: (t) => t ** 3,
    inOut: (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2),
    back: (t) => 1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2,
  };
  // насколько завершилось движение, начавшееся в момент start и длящееся dur секунд
  const P = (t, start, dur, ease = E.out) => ease(clamp((t - start) / dur));
  // всплеск: 0 → 1 → 0 за dur секунд
  const bump = (t, start, dur) => {
    const u = (t - start) / dur;
    return u < 0 || u > 1 ? 0 : Math.sin(Math.PI * u);
  };
  const fmt = (v, digits = 0) => v.toLocaleString("ru-RU", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const rgba = (hex, a) =>
    `rgba(${parseInt(hex.slice(1, 3), 16)}, ${parseInt(hex.slice(3, 5), 16)}, ${parseInt(hex.slice(5, 7), 16)}, ${a})`;
  // детерминированный перемешанный порядок 0..n-1
  function shuffle(n, seed) {
    let s = seed >>> 0;
    const a = Array.from({ length: n }, (_, i) => i);
    for (let i = n - 1; i > 0; i--) {
      s = (s * 1664525 + 1013904223) >>> 0;
      [a[i], a[s % (i + 1)]] = [a[s % (i + 1)], a[i]];
    }
    return a;
  }
  // три разных по смыслу слова вкуса: короткие и без общих начал («машины» и «машин» — одно и то же)
  const pickWords = (words) =>
    words
      .filter((w) => w.length <= 7)
      .filter((w, i, all) => all.findIndex((x) => x.slice(0, 4) === w.slice(0, 4)) === i)
      .slice(0, 3);

  // --- страница ----------------------------------------------------------------------------------------------------

  const el = (tag, cls, parent, html) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    if (parent) parent.appendChild(e);
    return e;
  };
  const at = (e, x, y) => {
    e.style.left = x + "px";
    e.style.top = y + "px";
  };
  // абсолютно позиционированный контейнер в точке (x, y)
  const box = (parent, x, y, w, h) => {
    const e = el("div", "abs", parent);
    at(e, x, y);
    if (w) e.style.width = w + "px";
    if (h) e.style.height = h + "px";
    return e;
  };
  // текстовый блок в точке (x, y)
  const label = (parent, cls, x, y, html) => {
    const e = el("div", "abs " + cls, parent, html);
    at(e, x, y);
    return e;
  };
  // положение элемента: прозрачность, сдвиг, масштаб, поворот
  const pose = (e, o, x = 0, y = 0, s = 1, r = 0) => {
    e.style.opacity = o;
    e.style.transform = `translate(${x}px, ${y}px) scale(${s}) rotate(${r}deg)`;
  };
  // проявить с подъёмом снизу
  const rise = (e, p, px = 26) => pose(e, p, 0, (1 - p) * px);

  const G = (id) => DATA.games[id];
  const point = (id) => {
    const r = G(id).row;
    return [DATA.map.x[r], DATA.map.y[r]];
  };
  const cover = (game, parent, cls) => {
    const e = cls ? el("div", cls, parent) : parent;
    if (game.img) el("img", "", e).src = game.img;
    return e;
  };
  // маленькая карточка: обложка и название
  const mini = (game, parent, x, y, w) => {
    const e = box(parent, x, y, w);
    const card = el("div", "gcard mini", e);
    cover(game, card, "cover");
    el("div", "t", card, game.title);
    return e;
  };
  const thumb = (game, like, parent) => {
    const e = el("div", "abs thumb " + (like ? "yes" : "no"), parent);
    cover(game, e);
    el("i", "mark", e, like ? "✓" : "✕");
    return e;
  };
  // solid — плашка целиком цветная с тёмным текстом: так её видно на тёмном фоне и в массе точек
  const pill = (parent, html, color, solid = false) => {
    const e = el("div", solid ? "abs tag solid" : "abs tag", parent, html);
    e.style.borderColor = color;
    if (solid) e.style.background = color;
    return e;
  };

  // --- реплики и слова ---------------------------------------------------------------------------------------------

  const S = (id) => TL.cues[id].s; // начало реплики
  const END = (id) => TL.cues[id].e; // конец последнего слова
  // момент, когда в реплике произносится слово; нет такого слова — середина реплики
  function atWord(id, word, fallback = 0.5) {
    const c = TL.cues[id];
    const w = word.toLowerCase();
    const texts = c.ws.map((x) => x[2].toLowerCase());
    const hit = c.ws[texts.findIndex((x) => x.startsWith(w))] || c.ws[texts.findIndex((x) => x.includes(w))];
    return c.s + (hit ? hit[0] : (c.e - c.s) * fallback);
  }
  // насколько сцена ещё видна: со своего конца она гаснет за первую половину перехода к следующей
  const leaving = (t, id) => 1 - P(t, TL.scenes[id].e - FADE, FADE / 2, E.linear);

  // --- карта игр: 19 548 точек на canvas ----------------------------------------------------------------------------

  const overlays = []; // рисуют поверх точек (линии, стрелки) — сцены добавляют своё
  const MapView = (() => {
    const cv = document.getElementById("map");
    const ctx = cv.getContext("2d");
    const D = DATA.map;
    const n = D.x.length;
    const SIZE = 960;
    const OX = 870;
    const OY = 40; // карта — квадрат SIZE×SIZE в правой части кадра
    const SPAN = 1.12; // единиц карты приходится на квадрат
    const CENTER = [0.1, 0.11]; // точка карты в центре квадрата
    const BATCHES = 18; // точки появляются пачками вперемешку
    const COLOR = {
      race: C.yellow,
      puzzles: C.blue,
      arcade: C.teal,
      for_boys: "#7fb8ea",
      simulator: C.purple,
      for_girls: "#e58bc0",
      kids: C.green,
      action: C.red,
      adventure: C.orange,
      quiz: "#c9c25a",
    };
    const view = { x: CENTER[0], y: CENTER[1] };
    const k0 = SIZE / SPAN; // пикселей на единицу карты
    const radius = 2.3 / k0;
    const batch = new Uint8Array(n);
    shuffle(n, 7).forEach((i, rank) => {
      batch[i] = Math.min(BATCHES - 1, Math.floor((rank * BATCHES) / n));
    });
    const dots = new Map(); // «цвет + номер пачки» → Path2D
    const cand = new Map();
    const isCand = new Set(D.cand);
    const add = (store, key, x, y, r) => {
      if (!store.has(key)) store.set(key, new Path2D());
      store.get(key).moveTo(x + r, y);
      store.get(key).arc(x, y, r, 0, Math.PI * 2);
    };
    for (let i = 0; i < n; i++) {
      const key = (COLOR[D.genre[i]] || "#5a5a70") + batch[i];
      add(dots, key, D.x[i], D.y[i], radius);
      if (isCand.has(i)) add(cand, key, D.x[i], D.y[i], radius * 1.8);
    }
    const paint = (store, strength) => {
      for (const [key, path] of store) {
        ctx.globalAlpha = strength(key);
        ctx.fillStyle = key.slice(0, 7);
        ctx.fill(path);
      }
    };
    function draw({ alpha, reveal, dim = 0, cand: hot = 0, glow = null }, t) {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, cv.width, cv.height);
      if (alpha <= 0) return;
      ctx.setTransform(k0, 0, 0, -k0, OX + SIZE / 2 - k0 * view.x, OY + SIZE / 2 + k0 * view.y);
      const shown = (key) => alpha * clamp(reveal * BATCHES - Number(key.slice(7)));
      paint(dots, (key) => shown(key) * (1 - 0.88 * dim));
      if (glow) paint(dots, (key) => shown(key) * glow.strength * +key.startsWith(glow.color));
      if (hot > 0) paint(cand, (key) => shown(key) * hot);
      ctx.globalAlpha = 1;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      overlays.forEach((draw2) => draw2(ctx, t));
    }
    return {
      draw,
      X: (x) => OX + SIZE / 2 + (x - view.x) * k0,
      Y: (y) => OY + SIZE / 2 - (y - view.y) * k0,
    };
  })();

  // стрелка в экранных координатах
  function arrow(ctx, x0, y0, x1, y1, color, alpha, width = 5, head = 20) {
    const len = Math.hypot(x1 - x0, y1 - y0) || 1;
    const ux = (x1 - x0) / len;
    const uy = (y1 - y0) / len;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.strokeStyle = ctx.fillStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1 - ux * head * 0.7, y1 - uy * head * 0.7);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x1 - ux * head - uy * head * 0.55, y1 - uy * head + ux * head * 0.55);
    ctx.lineTo(x1 - ux * head + uy * head * 0.55, y1 - uy * head - ux * head * 0.55);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
  // линия поверх точек карты: под ней тёмная подложка — без неё линия тонет в карте
  function trace(ctx, x0, y0, x1, y1, color, alpha, dash = []) {
    if (alpha <= 0) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.lineCap = "round";
    for (const [paint, width, pattern] of [[C.bg, 9.5, []], [color, 3.5, dash]]) {
      ctx.strokeStyle = paint;
      ctx.lineWidth = width;
      ctx.setLineDash(pattern);
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      ctx.stroke();
    }
    ctx.restore();
  }
  // кольцо вокруг точки карты; исходный размер хранится в dataset
  function ring(parent, size, color) {
    const e = el("div", "abs dot", parent);
    e.dataset.size = size;
    e.style.borderColor = color;
    return e;
  }
  function placeRing(e, x, y, o, grow = 1) {
    const s = e.dataset.size * grow;
    Object.assign(e.style, {
      opacity: o,
      left: x - s / 2 + "px",
      top: y - s / 2 + "px",
      width: s + "px",
      height: s + "px",
    });
  }
  // подпись у точки карты: (ax, ay) — какая часть подписи смотрит на точку, (dx, dy) — отступ в пикселях
  function placeTag(e, x, y, o, ax, ay, dx = 0, dy = 0) {
    e.style.opacity = o;
    e.style.transform = `translate(${x + dx}px, ${y + dy}px) translate(${ax * 100}%, ${ay * 100}%)`;
  }

  // --- сцены -------------------------------------------------------------------------------------------------------

  const scenes = [];
  function scene(id, build) {
    const root = el("section", "scene", document.getElementById("scenes"));
    root.id = id;
    scenes.push({ id, root, render: build(root) });
  }
  // точки поверх карты, общие для сцен 3 и 4: вектор игрока и отмеченные игры
  const stage = document.getElementById("stage");
  const marks = box(stage, 0, 0, 1920, 1080);
  stage.insertBefore(marks, document.getElementById("scenes"));
  const marksLayers = [];

  // 1. «Во что сыграть дальше?»: лента карточек и ответы игрока
  const ANSWER = [atWord("c2", "ответа") - 0.4, 0, 0];
  ANSWER[1] = ANSWER[0] + 1.2;
  ANSWER[2] = ANSWER[1] + 1.2;

  scene("s1", (root) => {
    const s = TL.scenes.s1.s;
    const head = box(root, 110, 300, 760);
    const chap = label(head, "chap", 0, 0, "сервис для Яндекс Игр");
    const h1 = label(head, "h1", 0, 60, "Во что сыграть<br />дальше?");
    const lead = label(head, "lead", 0, 262, "Модель показывает по одной игре<br />и учится на каждом ответе");
    const hist = box(head, 0, 380, 760, 80);
    const feed = box(root, 1040, 150, 800, 720);
    const ghosts = [0, 1].map(() => {
      const g = el("div", "abs gcard", feed);
      Object.assign(g.style, { left: "0px", top: "0px", width: "800px", height: "680px" });
      return g;
    });
    const cards = DATA.session.cards.map((c, i) => {
      const g = G(c.id);
      const card = el("div", "abs gcard", feed);
      Object.assign(card.style, { left: "0px", top: "0px", width: "800px", transformOrigin: "50% 100%" });
      cover(g, card, "cover");
      el("div", "t", card, g.title);
      const chips = el("div", "chips", card);
      g.genres.slice(0, 3).forEach((x) => el("span", "chip", chips, x));
      const btns = el("div", "btns", card);
      const no = el("div", "btn no", btns, "Неинтересно");
      const yes = el("div", "btn yes", btns, "Интересно");
      const mark = i < 3 ? thumb(g, c.like, hist) : null;
      if (mark) at(mark, i * 136, 4);
      return { card, btn: c.like ? yes : no, mark, like: c.like, i };
    });
    return (t) => {
      rise(chap, P(t, s + 0.1, 0.6));
      rise(h1, P(t, s + 0.25, 0.8), 34);
      rise(lead, P(t, atWord("c1", "На") - 0.2, 0.7));
      ghosts.forEach((g, k) =>
        pose(g, P(t, s + 0.4, 0.6) * (0.7 - 0.25 * k), 0, 30 + 28 * k, 1 - 0.03 * (k + 1)),
      );
      cards.forEach(({ card, btn, mark, like, i }) => {
        const p = P(t, i === 0 ? s + 0.4 : ANSWER[i - 1] + 0.3, 0.5); // карточка въезжает
        const q = i < 3 ? P(t, ANSWER[i], 0.55, E.in) : 0; // …и улетает после ответа
        const dir = like ? 1 : -1;
        card.style.zIndex = q > 0 && q < 1 ? 40 : 10 + i;
        pose(card, p * (1 - q), dir * 1150 * q, (1 - p) * 40, 0.94 + 0.06 * p, dir * 16 * q);
        if (i < 3) {
          const press = bump(t, ANSWER[i] - 0.22, 0.34);
          btn.style.background = rgba(like ? C.green : C.red, press);
          btn.style.color = press > 0.5 ? C.bg : "";
          btn.style.transform = `scale(${1 - 0.07 * press})`;
          const m = P(t, ANSWER[i] + 0.15, 0.45, E.back);
          pose(mark, clamp(m), 0, 0, 0.6 + 0.4 * m);
        }
      });
    };
  });

  // 2. игра — это вектор; все игры — карта
  const MAP_AT = S("c6") - 0.55; // карта появляется с репликой про неё
  scene("s2", (root) => {
    const va = box(root, 0, 0, 1920, 1080); // фаза «вектор»
    const chap = label(va, "chap", 110, 84, "как модель видит игру");
    const h1 = label(va, "h1", 110, 128, "Каждая игра — это вектор");
    const game = G(DATA.session.cards[3].id);
    const card = box(va, 110, 270, 330);
    const gcard = el("div", "gcard mid", card);
    cover(game, gcard, "cover");
    el("div", "t", gcard, game.title);
    const genres = el("div", "chips", gcard);
    game.genres.forEach((x) => el("span", "chip", genres, x));
    const link = box(va, 462, 350, 160, 60);
    link.innerHTML =
      '<svg width="160" height="60" viewBox="0 0 160 60"><defs><marker id="head" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10z" fill="#e9e9f2"/></marker></defs>' +
      '<line id="link-line" x1="6" y1="30" x2="150" y2="30" stroke="#e9e9f2" stroke-width="5" stroke-linecap="round" marker-end="url(#head)"/></svg>';
    const line = link.querySelector("#link-line");
    line.style.strokeDasharray = "144";
    const t3 = atWord("c3", "384");
    const t4 = atWord("c4", "Первая");
    const t5 = atWord("c5", "Вторая");
    // карточки похожих — с первыми словами про игроков: иначе их видно меньше секунды до карты
    const tNear = atWord("c5", "игроков");

    const count = label(va, "big num yellow", 650, 232, "0");
    const countWord = label(va, "lead", 880, 304, "числа");
    const frames = [box(va, 638, 352, 1202, 80), box(va, 638, 496, 1202, 56)];
    frames.forEach((f, i) => {
      Object.assign(f.style, {
        borderRadius: "14px",
        border: `2px solid ${rgba(i ? C.teal : C.yellow, 0.5)}`,
        background: rgba(i ? C.teal : C.yellow, 0.06),
      });
    });
    const strip = box(va, 650, 364);
    const ROW = [0, 32, 144];
    const order = shuffle(384, 3);
    // яркость ячейки — по рангу числа: у LSA первые компоненты в разы больше остальных,
    // линейная шкала оставила бы полосу почти пустой; порядок «больше — ярче» при этом сохраняется
    const magnitude = DATA.vector.map(Math.abs);
    const rank = magnitude.map((v) => magnitude.filter((x) => x <= v).length / magnitude.length);
    const cells = DATA.vector.map((v, i) => {
      const c = el("div", "abs", strip);
      at(c, (i % 128) * 9.2, ROW[Math.floor(i / 128)]);
      Object.assign(c.style, {
        width: "7.6px",
        height: "24px",
        borderRadius: "2px",
        background: rgba(v >= 0 ? C.yellow : C.blue, 0.2 + 0.8 * rank[i]),
      });
      return c;
    });
    const label1 = label(va, "h2", 650, 440, '<span class="yellow">256</span> — про саму игру: описание, жанры и теги');
    const label2 = label(va, "h2", 650, 562, '<span style="color:#5cd0b3">128</span> — про игроков: кто в неё играет');
    const words = box(va, 110, 680, 620);
    Object.assign(words.style, { display: "flex", gap: "12px" });
    const chips = pickWords(DATA.vector_words).map((w) => el("div", "word", words, w));
    const nearTitle = label(va, "h2", 650, 650, "Играют одни и те же игроки → векторы похожи");
    const near = DATA.neighbours.map((n, k) => {
      const e = mini(G(n.id), va, 650 + k * 400, 710, 340);
      el("div", "sim", e.querySelector(".cover"), `сходство ${fmt(n.sim, 2)}`);
      return e;
    });

    // карта и подписи на ней
    const vb = box(root, 0, 0, 1920, 1080);
    const chapB = label(vb, "chap", 110, 84, "карта игр");
    const h1B = label(vb, "h1", 110, 128, "Похожие игры — рядом");
    const total = label(vb, "big num", 110, 250, "0");
    const totalWord = label(vb, "lead", 116, 366, "игр в каталоге");
    const LEGEND = [
      ["Гонки", C.yellow],
      ["Головоломки", C.blue],
      ["Аркады", C.teal],
      ["Симуляторы", C.purple],
      ["Для мальчиков", "#7fb8ea"],
      ["Для девочек", "#e58bc0"],
      ["Боевики", C.red],
      ["остальные жанры", "#5a5a70"],
    ];
    const legend = box(vb, 110, 460, 700, 300);
    const legendItems = LEGEND.map(([name, color], k) => {
      const e = label(legend, "", (k % 2) * 350, Math.floor(k / 2) * 48, `<i class="swatch" style="background:${color}"></i>${name}`);
      e.style.fontSize = "25px";
      return e;
    });
    const mover = DATA.session.cards[3].id;
    const ringM = ring(vb, 26, C.yellow);
    const tagM = pill(vb, `<b>${G(mover).title}</b>`, C.yellow, true);
    const SHOW_M = atWord("c6b", "Вот") - 0.15; // игра появляется с началом реплики про неё
    const NEAR_AT = atWord("c6b", "вокруг") - 0.15; // похожие — когда о них говорят
    const FAR_LINE = atWord("c6b", "рядом") - 0.15; // пунктир к непохожей — с её названием
    const ringsN = DATA.map.near.map(() => ring(vb, 16, C.green));
    const tagsN = DATA.map.near.map((n) =>
      pill(vb, `<b>${G(n.id).title}</b><span>сходство ${fmt(n.sim, 2)}</span>`, C.green),
    );
    const tagH = [0, 0]; // высоты этих подписей — измеряются, когда сцена видима
    // подписи похожих игр стоят столбиком правее и ниже игры: у своих точек они закрывали бы её
    const tagSpot = (k) => {
      const m = point(mover);
      const top = tagH.slice(0, k).reduce((y, h) => y + h + 10, MapView.Y(m[1]) + 20);
      return [MapView.X(m[0]) + 46, top];
    };
    const far = DATA.map.far;
    const FAR_AT = FAR_LINE + 0.55; // подпись непохожей — когда пунктир дошёл
    const tagF = pill(vb, `<b>${G(far.id).title}</b><span>сходство ${fmt(far.sim, 2)}</span>`, "#5a5a70");
    overlays.push((ctx, t) => {
      const fade = leaving(t, "s2"); // линии уходят вместе со сценой
      const m = point(mover);
      const x0 = MapView.X(m[0]);
      const y0 = MapView.Y(m[1]);
      const oN = fade * P(t, NEAR_AT, 0.4);
      DATA.map.near.forEach((n, k) => {
        const p = point(n.id);
        const [tx, ty] = tagSpot(k);
        trace(ctx, MapView.X(p[0]), MapView.Y(p[1]), tx - 6, ty + tagH[k] / 2, C.green, oN);
      });
      const f = point(far.id);
      const u = P(t, FAR_AT, 0.6); // пунктир дорисовывается до непохожей игры
      trace(
        ctx,
        x0,
        y0,
        lerp(x0, MapView.X(f[0]), u),
        lerp(y0, MapView.Y(f[1]), u),
        C.text,
        fade * P(t, FAR_AT, 0.25),
        [10, 12],
      );
    });

    return (t) => {
      rise(chap, P(t, TL.scenes.s2.s + 0.1, 0.6));
      rise(h1, P(t, S("c3") - 0.25, 0.7));
      rise(card, P(t, S("c3") - 0.1, 0.6));
      const linkP = P(t, t3, 0.5);
      pose(link, linkP, (1 - linkP) * -24, 0);
      line.style.strokeDashoffset = 144 * (1 - linkP);
      count.textContent = fmt(Math.round(384 * P(t, t3, 0.9)));
      rise(count, P(t, t3 - 0.15, 0.3), 0);
      rise(countWord, P(t, t3, 0.3), 0);
      const fade2 = P(t, t4, 0.4) * (1 - P(t, t5, 0.4)); // блок «игроки» гаснет, пока речь про саму игру
      const fade1 = P(t, t5, 0.4);
      cells.forEach((c, i) => {
        const shown = P(t, t3 + (order[i] / order.length) * 0.7, 0.3, E.linear);
        c.style.opacity = shown * (i < 256 ? 1 - 0.62 * fade1 : 1 - 0.78 * fade2);
      });
      frames.forEach((f, i) => (f.style.opacity = i ? P(t, t5, 0.4) : P(t, t4, 0.4)));
      rise(label1, P(t, t4 - 0.1, 0.5), 14);
      rise(label2, P(t, t5 - 0.1, 0.5), 14);
      chips.forEach((c, k) => rise(c, P(t, atWord("c4", "описание") + k * 0.42, 0.4, E.back), 14));
      rise(nearTitle, P(t, tNear, 0.5));
      near.forEach((e, k) => {
        const p = P(t, tNear + k * 0.12, 0.5);
        pose(e, p, (1 - p) * 60, 0);
      });

      // фазы сменяются по очереди (сперва гаснет вектор, потом идёт карта) — тексты не налагаются
      va.style.opacity = 1 - P(t, MAP_AT, 0.25);
      vb.style.opacity = P(t, MAP_AT + 0.25, 0.25);
      rise(chapB, P(t, MAP_AT + 0.4, 0.5));
      rise(h1B, P(t, MAP_AT + 0.5, 0.6));
      rise(total, P(t, MAP_AT + 0.4, 0.5), 0);
      total.textContent = fmt(Math.round(19548 * P(t, MAP_AT + 0.25, 2.0, E.linear)));
      rise(totalWord, P(t, MAP_AT + 1.3, 0.5));
      legendItems.forEach((e, k) => rise(e, P(t, MAP_AT + 2.0 + k * 0.07, 0.4), 10));
      const m = point(mover);
      placeRing(ringM, MapView.X(m[0]), MapView.Y(m[1]), P(t, SHOW_M, 0.4), 1 + 0.5 * bump(t, SHOW_M, 0.8));
      placeTag(tagM, MapView.X(m[0]), MapView.Y(m[1]), P(t, SHOW_M + 0.1, 0.4), -1, -1, -16, -12);
      const oN = P(t, NEAR_AT, 0.45);
      ringsN.forEach((e, k) => {
        const p = point(DATA.map.near[k].id);
        placeRing(e, MapView.X(p[0]), MapView.Y(p[1]), oN);
      });
      tagsN.forEach((e, k) => {
        tagH[k] = e.offsetHeight || tagH[k];
        const [tx, ty] = tagSpot(k);
        placeTag(e, tx, ty, oN, 0, 0);
      });
      const f = point(far.id);
      placeTag(tagF, MapView.X(f[0]), MapView.Y(f[1]), P(t, FAR_AT, 0.5), 0, -0.5, 20, 0);
    };
  });

  // 3. вектор игрока: ответы подтягивают его к играм и отталкивают от них
  const BORN = atWord("c7", "Игрок");
  const PULL = [atWord("c8", "интересно"), atWord("c8", "подтягивает"), atWord("c8", "неинтересно")];
  const RACE_AT = atWord("c9", "гонок");
  const TRAIL = DATA.session.trajectory;
  const profileAt = (t) => {
    let p = TRAIL[0];
    PULL.forEach((start, i) => {
      const u = P(t, start, 0.9, E.inOut);
      p = [lerp(p[0], TRAIL[i + 1][0], u), lerp(p[1], TRAIL[i + 1][1], u)];
    });
    return p;
  };
  scene("s3", (root) => {
    const chap = label(root, "chap", 110, 84, "шаг 1 · вектор игрока");
    const h1 = label(root, "h1", 110, 128, "Игрок — тоже<br />точка на карте");
    const start = label(root, "lead", 110, 300, `Старт: игрок выбрал<br />«${DATA.session.genres[0]}» и «${DATA.session.genres[1]}»`);
    const answers = box(root, 110, 420, 700, 230);
    const rows = DATA.session.cards.slice(0, 3).map((c, i) => {
      const g = G(c.id);
      const row = box(answers, 0, i * 74, 700, 66);
      at(thumb(g, c.like, row), 0, 0);
      const text = el("div", "abs", row, `${c.like ? "Интересно" : "Неинтересно"} · <b>${g.title}</b>`);
      Object.assign(text.style, { fontSize: "24px", lineHeight: "1.25", color: c.like ? C.green : C.red });
      text.querySelector("b").style.color = C.text;
      at(text, 140, 17);
      return row;
    });
    const formula = box(root, 110, 660, 660);
    formula.innerHTML =
      '<div class="box"><div class="bt">вектор игрока</div><div class="formula">= старт по жанрам<br /><span class="green">+ среднее «интересно»</span><br /><span class="red">− среднее «неинтересно»</span></div></div>';

    const dot = ring(marks, 22, C.text);
    dot.style.background = C.text;
    const tagP = pill(marks, "вектор игрока", C.text);
    const rings = DATA.session.cards.slice(0, 3).map((c) => ring(marks, 20, c.like ? C.green : C.red));
    const words = box(marks, 890, 690, 420);
    Object.assign(words.style, { display: "flex", gap: "10px" });
    const chips = pickWords(DATA.profile_words.map((w) => w[0])).map((w) => el("div", "word", words, w));

    // след вектора и слова вкуса уходят вместе со сценой; вектор игрока и отмеченные игры остаются до конца поиска
    const gone = (t) => leaving(t, "s3");
    marksLayers.push((t) => {
      const p = profileAt(t);
      const px = MapView.X(p[0]);
      const py = MapView.Y(p[1]);
      placeRing(dot, px, py, clamp(P(t, BORN, 0.6, E.back)));
      placeTag(tagP, px, py, P(t, BORN + 0.3, 0.4), 0, -0.5, 26, 0);
      rings.forEach((r, i) => {
        const g = point(DATA.session.cards[i].id);
        placeRing(r, MapView.X(g[0]), MapView.Y(g[1]), P(t, PULL[i] - 0.1, 0.35), 1 + 0.7 * bump(t, PULL[i] - 0.1, 0.7));
      });
      chips.forEach((c, k) => rise(c, P(t, RACE_AT - 0.2 + k * 0.2, 0.45, E.back) * gone(t), 12));
    });
    overlays.push((ctx, t) => {
      const p = profileAt(t);
      const px = MapView.X(p[0]);
      const py = MapView.Y(p[1]);
      const trail = P(t, atWord("c9", "Три"), 1.4, E.inOut);
      if (trail > 0) {
        // след вектора: ломаная по посещённым точкам, прорисовывается по длине
        const pts = TRAIL.map((q) => [MapView.X(q[0]), MapView.Y(q[1])]);
        const lengths = pts.slice(1).map((q, i) => Math.hypot(q[0] - pts[i][0], q[1] - pts[i][1]));
        let left = trail * lengths.reduce((a, b) => a + b, 0);
        ctx.save();
        Object.assign(ctx, { strokeStyle: C.text, lineWidth: 8, lineCap: "round", globalAlpha: 0.9 * gone(t) });
        ctx.setLineDash([0.1, 18]);
        ctx.beginPath();
        ctx.moveTo(pts[0][0], pts[0][1]);
        lengths.forEach((len, i) => {
          const share = Math.min(1, left / len);
          left -= len;
          ctx.lineTo(lerp(pts[i][0], pts[i + 1][0], share), lerp(pts[i][1], pts[i + 1][1], share));
        });
        ctx.stroke();
        ctx.restore();
      }
      DATA.session.cards.slice(0, 3).forEach((c, i) => {
        const o = P(t, PULL[i] - 0.05, 0.3) * (1 - P(t, PULL[i] + 1.2, 0.4));
        if (o <= 0) return;
        const g = point(c.id);
        const gx = MapView.X(g[0]);
        const gy = MapView.Y(g[1]);
        if (c.like) arrow(ctx, px, py, gx, gy, C.green, o);
        else arrow(ctx, gx, gy, px + (px - gx) * 0.5, py + (py - gy) * 0.5, C.red, o); // толкает от игры
      });
    });
    return (t) => {
      rise(chap, P(t, TL.scenes.s3.s + 0.1, 0.5));
      rise(h1, P(t, TL.scenes.s3.s + 0.2, 0.6));
      rise(start, P(t, BORN - 0.2, 0.5));
      rows.forEach((row, i) => rise(row, P(t, PULL[i], 0.45, E.back), 12));
      rise(formula, P(t, END("c8") + 0.05, 0.6));
    };
  });

  // 4. поиск ближайших: 300 кандидатов из всего каталога
  scene("s4", (root) => {
    const chap = label(root, "chap", 110, 84, "шаг 2 · 300 ближайших");
    const h1 = label(root, "h1", 110, 128, "Поиск<br />ближайших");
    const from = label(root, "big num", 110, 300, "0");
    from.style.fontSize = "88px";
    const fromWord = label(root, "lead", 116, 396, "игр в каталоге");
    const middle = label(root, "lead", 116, 458, "берём ближайшие к вектору игрока ↓");
    const to = label(root, "big num yellow", 110, 516, "0");
    const toWord = label(root, "lead", 116, 632, "кандидатов");
    const plus = label(root, "big num", 522, 738, "+");
    plus.style.fontSize = "64px";
    const w1 = box(root, 110, 716, 400);
    const w2 = box(root, 576, 716, 340);
    w1.innerHTML =
      '<div class="box"><div class="bt blue">формула</div><div class="bs" style="white-space:nowrap">близость к вектору игрока<br />+ популярность</div></div>';
    w2.innerHTML =
      '<div class="box"><div class="bt purple">SASRec</div><div class="bs" style="white-space:nowrap">что играют после<br />понравившегося</div></div>';
    return (t) => {
      rise(chap, P(t, TL.scenes.s4.s + 0.1, 0.5));
      rise(h1, P(t, TL.scenes.s4.s + 0.2, 0.6));
      const t10 = S("c10");
      const t300 = atWord("c10", "300");
      from.textContent = fmt(19548);
      rise(from, P(t, t10, 0.5), 0);
      rise(fromWord, P(t, t10 + 0.2, 0.5));
      rise(middle, P(t, atWord("c10", "поиск"), 0.5));
      to.textContent = fmt(Math.round(300 * P(t, t300, 1.1)));
      rise(to, P(t, t300 - 0.1, 0.4), 0);
      rise(toWord, P(t, t300 + 0.5, 0.5));
      rise(w1, P(t, atWord("c11", "формула") - 0.1, 0.5));
      rise(plus, P(t, atWord("c11", "модель") - 0.1, 0.4));
      rise(w2, P(t, atWord("c11", "САСрек") - 0.1, 0.5));
    };
  });

  // 5. реранкер: обученная модель перераспределяет места
  scene("s5", (root) => {
    const chap = label(root, "chap", 110, 84, "шаг 3 · реранкер");
    const h1 = label(root, "h1", 110, 128, "Места распределяет<br />обученная модель");
    const sub = label(root, "lead", 110, 300, "300 кандидатов —<br />и порядок покажет реранкер");
    const LIST = { x: 110, y: 420, pitch: 58, shown: 7 };
    const low = LIST.shown * LIST.pitch + 22; // строка «⋯» — под списком
    const bottom = low + 40; // строка карточки, которая была на 22-м месте
    const gutter = box(root, LIST.x, LIST.y, 60);
    const numbers = Array.from({ length: LIST.shown }, (_, i) => label(gutter, "slot", 0, i * LIST.pitch + 8, i + 1));
    const dots = label(gutter, "slot", 0, low, "⋯");
    const slot22 = label(gutter, "slot num", 0, bottom + 8, DATA.rank.from);
    const rowsBox = box(root, LIST.x + 78, LIST.y, 740);
    const rows = DATA.rank.rows.map((r) => {
      const g = G(r.id);
      const row = el("div", "abs row", rowsBox);
      at(row, 0, 0);
      cover(g, el("div", "thumb", row));
      el("div", "rt", row, g.title);
      el("div", "rg", row, g.genres.join(" · "));
      return { ...r, row, mover: r.id === DATA.rank.mover, shown: r.id === DATA.rank.shown };
    });
    // место в списке → отступ от начала списка; 8-е и дальше уходят под него
    const spot = (rank) => (rank <= LIST.shown ? (rank - 1) * LIST.pitch : low + (rank - LIST.shown) * 2);
    const seen = (rank) => clamp(LIST.shown + 1 - rank); // 7-е место ещё видно, 8-е уже нет
    const ANSWER_AT = atWord("c13", "неинтересно");
    const MOVE = atWord("c13", "перераспределились") - 0.35;
    const JUMP = atWord("c14", "прыгнул");

    // правая колонка: что такое реранкер, ответ игрока, «было → стало», почему карточка первая
    const model = box(root, 950, 128, 880);
    model.innerHTML =
      '<div class="box"><div class="bt">Реранкер · LightGBM</div><div class="bs">обученная модель: градиентный бустинг на 26 признаках кандидата</div></div>';
    const toast = box(root, 950, 350, 880);
    const shownGame = G(DATA.rank.shown);
    at(thumb(shownGame, false, toast), 0, 0);
    const toastText = label(toast, "", 140, 2, 'Игрок ответил <b class="red">«неинтересно»</b>');
    toastText.style.fontSize = "30px";
    const toastTitle = label(toast, "", 140, 42, shownGame.title);
    Object.assign(toastTitle.style, { fontSize: "22px", color: C.muted });
    const badge = box(root, 950, 470, 880, 150);
    const was = label(badge, "big num", 0, 44, `${DATA.rank.from}-е`);
    const wasWord = label(badge, "lead", 6, 0, "было");
    const arrow2 = label(badge, "big num yellow", 300, 46, "→");
    const now = label(badge, "big num yellow", 470, 44, `${DATA.rank.to}-е`);
    const nowWord = label(badge, "lead", 476, 0, "стало");
    [was, arrow2, now].forEach((e) => (e.style.fontSize = "96px"));
    const why = box(root, 950, 670, 880);
    const whyTitle = label(why, "h2", 0, 0, "Почему она первая");
    const top = Math.max(...DATA.reasons.map((r) => r.value));
    const COLORS = [
      ["форму", C.blue],
      ["SASRec", C.purple],
      ["интересно", C.green],
      ["популяр", C.orange],
    ];
    const reasons = DATA.reasons.map((r, k) => {
      const y = 64 + k * 50;
      const name = label(why, "", 0, y, r.title);
      name.style.fontSize = "24px";
      const bar = box(why, 350, y + 30, 0, 12);
      Object.assign(bar.style, { borderRadius: "6px", background: COLORS.find(([key]) => r.title.includes(key))[1] });
      const valueEl = label(why, "bar-val num", 780, y, `+${fmt(r.value, 2)}`);
      valueEl.style.lineHeight = "32px";
      const lit = r.title.includes("SASRec")
        ? atWord("c15", "САСрек")
        : r.title.includes("интересно")
          ? atWord("c15", "похож")
          : null;
      return { name, bar, valueEl, amount: r.value, lit };
    });
    const because = label(why, "", 350, 272, `похожа на «${G(DATA.because.id).title}» · ${fmt(DATA.because.sim, 2)}`);
    Object.assign(because.style, { fontSize: "19px", color: C.muted });

    return (t) => {
      rise(chap, P(t, TL.scenes.s5.s + 0.1, 0.5));
      rise(h1, P(t, TL.scenes.s5.s + 0.2, 0.6));
      rise(sub, P(t, TL.scenes.s5.s + 0.3, 0.6));
      rise(model, P(t, atWord("c12", "решает") - 0.2, 0.6));
      numbers.forEach((e, i) => rise(e, P(t, TL.scenes.s5.s + 0.4 + i * 0.07, 0.4), 10));
      // «⋯» и «22» нужны, пока карточка стоит внизу; после перестановки места внизу нет
      const lowLeft = 1 - P(t, MOVE + 0.6, 0.4);
      [
        [dots, 0.95],
        [slot22, 1.0],
      ].forEach(([e, at0]) => {
        const p = P(t, TL.scenes.s5.s + at0, 0.4);
        pose(e, p * lowLeft, 0, (1 - p) * 10);
      });
      rows.forEach((r, i) => {
        const appear = P(t, TL.scenes.s5.s + 0.4 + i * 0.07, 0.45);
        const u = P(t, MOVE + i * 0.03, 1.5, E.inOut);
        let o = r.mover ? 1 : lerp(seen(r.before), seen(r.after), u);
        let y = r.mover ? lerp(bottom, 0, u) : lerp(spot(r.before), spot(r.after), u);
        let x = 0;
        if (r.shown && t >= MOVE) {
          // показанную карточку убирают из выдачи: она улетает к ответу игрока
          const gone = P(t, MOVE, 0.6, E.in);
          x = gone * 560;
          y = 0;
          o = 1 - gone;
          pose(r.row, appear * o, x, -x * 0.2, 1, gone * 8);
        } else pose(r.row, appear * o, 0, y);
        const hot = r.mover ? 0.2 + 0.5 * bump(t, JUMP, 0.6) : 0;
        const warn = r.shown ? 0.24 * P(t, ANSWER_AT, 0.3) * (1 - P(t, MOVE, 0.2)) : 0;
        r.row.style.boxShadow = hot || warn ? `inset 0 0 0 999px ${rgba(hot ? C.yellow : C.red, hot || warn)}` : "";
        r.row.querySelector(".rt").style.color = r.mover ? C.yellow : "";
        r.row.style.zIndex = r.mover && u > 0 && u < 1 ? 30 : 10;
      });
      rise(toast, P(t, ANSWER_AT - 0.05, 0.5));
      rise(wasWord, P(t, JUMP - 0.1, 0.4), 10);
      rise(was, P(t, JUMP - 0.1, 0.4), 0);
      rise(arrow2, P(t, JUMP + 0.4, 0.4), 0);
      rise(nowWord, P(t, JUMP + 0.55, 0.4), 10);
      rise(now, P(t, JUMP + 0.55, 0.5, E.back), 0);
      rise(whyTitle, P(t, S("c15") - 0.1, 0.5));
      const lit = (at0) => (at0 ? P(t, at0, 0.35) : 0);
      const any = Math.max(...reasons.map((r) => lit(r.lit)));
      reasons.forEach((r, k) => {
        const p = P(t, S("c15") + 0.1 + k * 0.12, 0.6);
        const o = 1 - 0.6 * any * (1 - lit(r.lit));
        rise(r.name, p, 10);
        r.name.style.opacity = p * o;
        r.bar.style.opacity = p * o;
        r.bar.style.width = ((r.amount / top) * 400 * p) + "px";
        r.valueEl.style.opacity = p * o;
      });
      rise(because, P(t, atWord("c15", "похож") + 0.1, 0.5), 10);
    };
  });

  // 6. на что смотрит реранкер: вклад групп признаков
  scene("s6", (root) => {
    const chap = label(root, "chap", 110, 84, "на что смотрит модель");
    const h1 = label(root, "h1", 110, 128, "На что смотрит реранкер");
    const lead = label(root, "lead", 110, 214, "Доля группы признаков во вкладе реранкера в решение");
    const X0 = 600;
    const SCALE = 640 / 30; // пикселей на один процент
    const Y0 = 310;
    const PITCH = 84;
    const COLOR = {
      formula: C.blue,
      sequence: C.purple,
      liked: C.green,
      game: C.orange,
      genres: C.teal,
      disliked: C.red,
      session: C.grey,
    };
    // когда реплика называет группу — полоса загорается
    const LIT = {
      formula: atWord("c17", "формулу"),
      sequence: atWord("c17", "САСрек"),
      liked: atWord("c18", "похожа"),
      game: atWord("c18", "свойства"),
    };
    const bars = DATA.importance.map((g, k) => {
      const y = Y0 + k * PITCH;
      const text = label(
        root,
        "bar-label",
        110,
        y - 6,
        `<div class="bl">${g.title}</div><div class="bs">главное: ${g.top} — ${fmt(g.top_value, 1)} %</div>`,
      );
      const bar = box(root, X0, y, 0, 46);
      Object.assign(bar.style, { borderRadius: "10px", background: COLOR[g.key], transformOrigin: "0 50%" });
      const valueEl = label(root, "bar-val num", X0 + 18, y, "0 %");
      return { ...g, text, bar, valueEl };
    });
    const both = DATA.importance[0].value + DATA.importance[1].value;
    const brace = box(root, 1330, Y0, 320, PITCH + 46);
    brace.innerHTML = `<svg width="60" height="${PITCH + 46}" viewBox="0 0 60 ${PITCH + 46}"><path d="M4 0H24V${
      PITCH + 46
    }H4" fill="none" stroke="#e9e9f2" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    const bothVal = label(brace, "h2 num", 76, PITCH / 2 - 12, `${fmt(both, 1)} %`);
    const bothWord = label(brace, "note", 78, PITCH / 2 + 34, "формула и SASRec вместе");
    const notes = [
      [atWord("c19", "качество"), "+ качество игры", C.green, "за высокие оценки игроков:<br />байесовское среднее, вес 0,5"],
      [
        atWord("c19", "однообразие"),
        "− однообразие",
        C.red,
        "штраф за похожесть на последние<br />пять карточек и на того же разработчика",
      ],
    ].map(([at0, title, color, text], k) => {
      const e = box(root, 1350, 470 + k * 230, 480);
      e.innerHTML = `<div class="box"><div class="bt" style="color:${color}">${title}</div><div class="bs" style="font-size:23px">${text}</div></div>`;
      return { e, at0 };
    });
    return (t) => {
      rise(chap, P(t, TL.scenes.s6.s + 0.1, 0.5));
      rise(h1, P(t, TL.scenes.s6.s + 0.2, 0.6));
      rise(lead, P(t, TL.scenes.s6.s + 0.3, 0.5));
      const lit = (key) => (LIT[key] ? P(t, LIT[key], 0.35) : 0);
      const any = Math.max(...bars.map((b) => lit(b.key)));
      bars.forEach((b, k) => {
        const p = P(t, S("c16") + 0.3 + k * 0.1, 0.8);
        const width = b.value * SCALE * p;
        b.bar.style.width = width + "px";
        at(b.valueEl, X0 + width + 18, Y0 + k * PITCH);
        b.valueEl.textContent = `${fmt(b.value * p, 1)} %`;
        const o = 1 - 0.62 * any * (1 - lit(b.key));
        rise(b.text, p, 10);
        b.text.style.opacity = p * o;
        b.bar.style.opacity = o;
        b.valueEl.style.opacity = p * o;
        b.bar.style.transform = `scaleY(${1 + 0.3 * lit(b.key) * bump(t, LIT[b.key] || 0, 0.5)})`;
      });
      rise(brace, P(t, atWord("c17", "половина") - 0.5, 0.5), 10);
      rise(bothVal, P(t, atWord("c17", "половина") - 0.3, 0.4), 10);
      rise(bothWord, P(t, atWord("c17", "половина") - 0.1, 0.4), 10);
      notes.forEach((n) => rise(n.e, P(t, n.at0 - 0.1, 0.5)));
    };
  });

  // 7. итог: модель против популярности
  scene("s7", (root) => {
    const chap = label(root, "chap", 110, 84, "итог");
    const h1 = label(root, "h1", 110, 128, "Модель против популярности");
    const { hr, tail, ms } = DATA.results;
    const SCALE = 760 / 100; // пикселей на один процент
    const metric = (y, title, note, values) => {
      const head = label(root, "h2", 110, y, title);
      const sub = label(root, "note", 110, y + 56, note);
      Object.assign(sub.style, { fontSize: "24px", color: C.muted });
      const rows = [
        ["Популярность", values.base, "#5a5a70"],
        ["Наша модель", values.model, C.yellow],
      ].map(([name, value, color], k) => {
        const ry = y + 104 + k * 64;
        const text = label(root, "bar-name", 110, ry, name);
        const bar = box(root, 430, ry, 0, 40);
        Object.assign(bar.style, { borderRadius: "10px", background: color });
        const val = label(root, "bar-val num", 430, ry, "");
        val.style.lineHeight = "40px";
        return { text, bar, val, value, y: ry };
      });
      return { head, sub, rows };
    };
    const a = metric(
      250,
      "Следующая игра игрока — в первых 10 рекомендациях",
      "по 10 сыгранным играм · 2 000 игроков, которых модель не видела",
      hr,
    );
    const b = metric(
      540,
      "То же для редких игр — вне топ-200 популярных",
      "те же игроки; 200 самых популярных игр не считаются",
      tail,
    );
    // правая колонка: два числа и под ними финальная фраза
    const times = label(root, "big num yellow", 1300, 300, `${ms} мс`);
    const timesWord = label(root, "lead", 1300, 416, "на одну карточку");
    const more = label(root, "big num yellow", 1300, 530, `× ${fmt(tail.model / tail.base, 1)}`);
    more.style.fontSize = "72px";
    const moreWord = label(root, "lead", 1300, 610, "чаще находит редкие игры");
    const fin = label(root, "h2", 1300, 726, "Во что сыграете вы?");
    Object.assign(fin.style, { fontSize: "54px", fontWeight: 700 });
    const team = label(root, "note", 1300, 804, "Crows from HSE<br />трек «Вовлечение и возвращение»");
    // полоса растёт в момент, когда названо число; подпись строки видна с начала блока
    const grow = (row, at0, shown, t) => {
      const p = P(t, at0, 0.9);
      const width = row.value * SCALE * p;
      row.bar.style.width = width + "px";
      at(row.val, 430 + width + 18, row.y);
      row.val.textContent = `${fmt(row.value * p, 1)} %`;
      row.bar.style.opacity = p > 0 ? 1 : 0;
      row.val.style.opacity = p;
      rise(row.text, Math.max(p, shown), 8);
    };
    return (t) => {
      rise(chap, P(t, TL.scenes.s7.s + 0.1, 0.5));
      rise(h1, P(t, TL.scenes.s7.s + 0.2, 0.6));
      const shownA = P(t, S("c20") + 0.2, 0.5);
      rise(a.head, P(t, S("c20") - 0.1, 0.5));
      rise(a.sub, P(t, S("c20"), 0.5));
      grow(a.rows[1], atWord("c20", "82%") - 0.1, shownA, t);
      grow(a.rows[0], atWord("c20", "58%") - 0.1, shownA, t);
      const shownB = P(t, S("c21") + 0.1, 0.5);
      rise(b.head, P(t, S("c21") - 0.1, 0.5));
      rise(b.sub, P(t, S("c21"), 0.5));
      grow(b.rows[0], atWord("c21", "четыре") - 0.4, shownB, t);
      grow(b.rows[1], atWord("c21", "четыре") - 0.25, shownB, t);
      rise(more, P(t, atWord("c21", "четыре") + 0.2, 0.5, E.back), 0);
      rise(moreWord, P(t, atWord("c21", "четыре") + 0.5, 0.5));
      rise(times, P(t, atWord("c22", "9") - 0.05, 0.5), 0);
      rise(timesWord, P(t, atWord("c22", "9") + 0.3, 0.5));
      rise(fin, P(t, atWord("c22", "Во") - 0.1, 0.6));
      rise(team, P(t, atWord("c22", "Во") + 0.3, 0.6));
    };
  });

  // --- общий кадр --------------------------------------------------------------------------------------------------

  // состояние карты в момент t: появляется со сценой 2, гаснет с концом сцены 4
  function mapState(t) {
    return {
      alpha: P(t, MAP_AT, 0.4, E.linear) * leaving(t, "s4"),
      reveal: P(t, MAP_AT + 0.15, 2.0, E.linear),
      dim: P(t, atWord("c10", "поиск"), 0.9), // всё, кроме кандидатов, гаснет
      cand: P(t, atWord("c10", "300"), 1.2),
      glow: { color: C.yellow, strength: 0.9 * P(t, RACE_AT, 0.5) }, // гонки подсвечиваются
    };
  }

  const subs = document.getElementById("subs");
  const black = document.getElementById("black");
  function subtitles(t) {
    const c = Object.values(TL.cues).find((x) => t >= x.s - 0.05 && t <= x.e + 0.25);
    subs.textContent = c ? c.sub : "";
    subs.style.opacity = c ? Math.min(P(t, c.s - 0.05, 0.15, E.linear), 1 - P(t, c.e + 0.05, 0.2, E.linear)) : 0;
  }

  function renderAt(t) {
    MapView.draw(mapState(t), t);
    for (const { id, root, render } of scenes) {
      const s = TL.scenes[id].s;
      // сцены меняются по очереди: старая гаснет в первой половине перехода, новая идёт во второй —
      // иначе полсекунды на экране тексты обеих
      const a = Math.min(P(t, s + FADE / 2, FADE / 2, E.linear), leaving(t, id));
      if (a <= 0) {
        root.style.display = "none";
        continue;
      }
      root.style.display = "block";
      root.style.opacity = a;
      render(t);
    }
    marks.style.opacity = P(t, BORN - 0.1, 0.3) * leaving(t, "s4");
    marksLayers.forEach((update) => update(t));
    subtitles(t);
    black.style.opacity = P(t, TL.duration - 0.6, 0.6, E.linear);
  }
  window.renderAt = renderAt;

  Promise.all([...document.images].map((img) => img.decode().catch(() => {})))
    .then(() => document.fonts.ready)
    .then(() => {
      renderAt(0);
      window.READY = true;
    });
})();
