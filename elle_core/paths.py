"""Sanitized path defaults for standalone showcase execution."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PLUGIN_DATA_DIR = DATA_DIR / "plugin_data" / "elle"
DB_PATH = PLUGIN_DATA_DIR / "elle.sqlite3"
