"""Well-known locations inside the repo."""

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config.json"
STATIC_DIR = ROOT_DIR / "static"
