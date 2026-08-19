import json
import logging
import sys
import traceback
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional


class StructuredFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0]:
            log_entry["exception"] = "".join(
                traceback.format_exception(*record.exc_info)
            ).strip()
        if hasattr(record, "extra_fields"):
            log_entry.update(record.extra_fields)
        return json.dumps(log_entry, default=str)


class StructuredLogger:
    def __init__(self, name: str):
        self._logger = logging.getLogger(name)

    def _log(self, level: int, msg: str, **kwargs):
        if kwargs:
            extra = {"extra_fields": kwargs}
        else:
            extra = None
        self._logger.log(level, msg, extra=extra)

    def info(self, msg: str, **kwargs):
        self._log(logging.INFO, msg, **kwargs)

    def warning(self, msg: str, **kwargs):
        self._log(logging.WARNING, msg, **kwargs)

    def error(self, msg: str, **kwargs):
        self._log(logging.ERROR, msg, **kwargs)

    def debug(self, msg: str, **kwargs):
        self._log(logging.DEBUG, msg, **kwargs)

    def exception(self, msg: str, **kwargs):
        self._log(logging.ERROR, msg, exc_info=True, **kwargs)


def get_logger(name: str) -> StructuredLogger:
    return StructuredLogger(name)


def setup_logging(name: str = "project214",
                  log_dir: Optional[str] = None,
                  level: Optional[str] = None,
                  max_mb: Optional[int] = None,
                  backup_count: Optional[int] = None,
                  use_json: bool = True) -> logging.Logger:
    from core.config import LOG_DIR, LOG_LEVEL, LOG_MAX_MB, LOG_BACKUP_COUNT, PROJECT_ROOT

    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    log_level = (level or LOG_LEVEL).upper()
    logger.setLevel(getattr(logging, log_level, logging.INFO))

    text_fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(text_fmt)
    logger.addHandler(ch)

    dir_path = log_dir or LOG_DIR
    if dir_path:
        dir_path = Path(dir_path)
    else:
        dir_path = PROJECT_ROOT / "logs"
    dir_path.mkdir(parents=True, exist_ok=True)

    mb = max_mb or LOG_MAX_MB
    count = backup_count or LOG_BACKUP_COUNT
    fh = RotatingFileHandler(
        str(dir_path / f"{name}.log"),
        maxBytes=mb * 1024 * 1024,
        backupCount=count,
    )
    if use_json:
        fh.setFormatter(StructuredFormatter())
    else:
        fh.setFormatter(text_fmt)
    logger.addHandler(fh)

    return logger
