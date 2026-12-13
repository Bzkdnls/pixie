"""python -m pixie_db migrate."""

import argparse
from pathlib import Path

from alembic import command
from alembic.config import Config

from pixie_db.config import database_url


def migrate() -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url().replace("%", "%%"))
    command.upgrade(cfg, "head")


def main() -> None:
    parser = argparse.ArgumentParser(prog="pixie_db")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    args = parser.parse_args()
    if args.cmd == "migrate":
        migrate()


if __name__ == "__main__":
    main()
