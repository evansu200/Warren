from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from warren.config import PROJECT_ROOT

_CONFIGURED = False


def setup_logging(verbose: bool = False, console: bool = True) -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    _CONFIGURED = True
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fh = RotatingFileHandler(log_dir / "warren.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(fh)
    if console:
        ch = logging.StreamHandler()
        ch.setLevel(logging.DEBUG if verbose else logging.INFO)
        ch.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        root.addHandler(ch)
    for noisy in ("urllib3", "yfinance", "peewee", "curl_cffi", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
