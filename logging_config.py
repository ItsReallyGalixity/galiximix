import logging
import os
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path


def setup_logging(enabled: bool = True, logs_dir: str | None = None) -> None:
    """Configure root logging with timed rotating file handlers.

    :param enabled: If False, set INFO level; if True, set DEBUG.
    :param logs_dir: Path to logs directory. Defaults to env LOGS_PATH or ./logs
    """
    try:
        default = Path.cwd() / "logs"
        logs_path = Path(logs_dir or os.getenv("LOGS_PATH") or default)
        logs_path.mkdir(parents=True, exist_ok=True)

        level = logging.DEBUG if enabled else logging.INFO

        formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

        root = logging.getLogger()
        root.setLevel(level)

        # Avoid adding duplicate handlers when reloading in dev
        existing = {type(h) for h in root.handlers}

        if TimedRotatingFileHandler not in existing:
            file_handler = TimedRotatingFileHandler(str(logs_path / "bot.log"), when="midnight", backupCount=30, encoding="utf-8")
            file_handler.setFormatter(formatter)
            root.addHandler(file_handler)

        if TimedRotatingFileHandler not in existing:
            err_handler = TimedRotatingFileHandler(str(logs_path / "error.log"), when="midnight", backupCount=90, encoding="utf-8")
            err_handler.setLevel(logging.ERROR)
            err_handler.setFormatter(formatter)
            root.addHandler(err_handler)

        # Always log to console as well
        if logging.StreamHandler not in existing:
            stream = logging.StreamHandler()
            stream.setFormatter(formatter)
            root.addHandler(stream)

        # Tame noisy external libs
        logging.getLogger("disnake").setLevel(logging.INFO)
        logging.getLogger("aiohttp").setLevel(logging.WARNING)

        root.debug(f"Logging initialized. Directory: {logs_path}")
    except Exception as exc:  # pragma: no cover
        print(f"⚠️ Failed to initialize logging: {exc}")

