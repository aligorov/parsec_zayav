from __future__ import annotations

import logging
import sys
import uuid
from contextvars import ContextVar

correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="-")


class CorrelationFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = correlation_id_ctx.get("-")
        return True


def new_correlation_id() -> str:
    return uuid.uuid4().hex[:12]


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)-7s | cid=%(correlation_id)s | %(name)s | %(message)s"
        )
    )
    handler.addFilter(CorrelationFilter())

    root.handlers.clear()
    root.addHandler(handler)
