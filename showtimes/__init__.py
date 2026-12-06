"""Showtimes.lb: every movie showtime in Lebanon in one place."""

from pathlib import Path
from zoneinfo import ZoneInfo

BEIRUT = ZoneInfo("Asia/Beirut")

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
STATIC_DIR = ROOT / "static"
SITE_DIR = ROOT / "site"
