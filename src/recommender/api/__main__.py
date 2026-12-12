"""CLI для выгрузки результатов и бэкапа БД: `python -m recommender.api export --out results.csv`."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from .config import Settings
from .db import Database

EXPORT_COLUMNS = (
    "result_id",
    "session_id",
    "mode",
    "manual_mode",
    "genres",
    "position",
    "app_id",
    "answer",
    "liked",
    "played_seconds",
    "created_at",
    "updated_at",
)


def export_csv(db_path: Path, out_path: Path) -> int:
    """Выгрузить результаты игр в CSV без личных данных. Возвращает число строк."""
    db = Database(db_path)
    try:
        with db.read() as conn:
            rows = db.export_results(conn)
    finally:
        db.close()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EXPORT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def backup_db(db_path: Path, out_path: Path) -> None:
    """Сделать онлайн-бэкап SQLite (безопасно при активном WAL)."""
    db = Database(db_path)
    try:
        db.backup_to(out_path)
    finally:
        db.close()


def reset_db(db_path: Path) -> int:
    """Удалить все сессии (обнулить живой тест). Возвращает число удалённых сессий."""
    db = Database(db_path)
    try:
        with db.transaction() as conn:
            return db.delete_all_sessions(conn)
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    default_db = Settings.from_env().db_path
    parser = argparse.ArgumentParser(prog="python -m recommender.api")
    sub = parser.add_subparsers(dest="command", required=True)

    p_export = sub.add_parser("export", help="выгрузить результаты игр в CSV без личных данных")
    p_export.add_argument("--db", type=Path, default=default_db, help="путь к SQLite-базе")
    p_export.add_argument("--out", type=Path, required=True, help="выходной CSV-файл")

    p_backup = sub.add_parser("backup", help="сделать горячий бэкап SQLite-базы")
    p_backup.add_argument("--db", type=Path, default=default_db, help="путь к SQLite-базе")
    p_backup.add_argument("--out", type=Path, required=True, help="файл бэкапа")

    p_reset = sub.add_parser("reset", help="удалить все сессии и обнулить живой тест (необратимо)")
    p_reset.add_argument("--db", type=Path, default=default_db, help="путь к SQLite-базе")
    p_reset.add_argument("--yes", action="store_true", help="подтвердить удаление")

    args = parser.parse_args(argv)
    if args.command == "reset":
        if not args.yes:
            print("Удалит все сессии, ответы и результаты. Повторите с --yes.", file=sys.stderr)
            return 1
        print(f"Удалено сессий: {reset_db(args.db)}")
        return 0
    if args.command == "export":
        count = export_csv(args.db, args.out)
        print(f"Выгружено строк: {count} -> {args.out}")
    else:
        backup_db(args.db, args.out)
        print(f"Бэкап сохранен: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
