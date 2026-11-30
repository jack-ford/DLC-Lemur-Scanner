"""Logging setup shared by every entry point."""

import logging


def setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format="%(asctime)s [%(name)s] %(message)s")
