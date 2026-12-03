"""repo paths"""

from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = SRC_DIR.parent
CONFIG_PATH = ROOT_DIR / "config.json"
STATIC_DIR = SRC_DIR / "static"
