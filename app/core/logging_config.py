import logging
import sys

LOG_FORMAT = "%(levelprefix)-9s %(name)s - %(message)s"


class _UvicornStyleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        record.levelprefix = f"{record.levelname}:"
        return super().format(record)


def configure_logging(level: str = "INFO") -> None:
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    app_logger = logging.getLogger("app")
    app_logger.setLevel(numeric_level)

    if not app_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(_UvicornStyleFormatter(LOG_FORMAT))
        app_logger.addHandler(handler)
    else:
        for handler in app_logger.handlers:
            handler.setLevel(numeric_level)
