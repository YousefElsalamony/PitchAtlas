"""Structured logging helpers shared across the pipeline."""

from __future__ import annotations

import logging
import sys

import structlog


def get_logger(name: str = "pitchatlas"):
    """Configure structlog once and return a bound logger."""
    if not structlog.is_configured():
        logging.basicConfig(format="%(message)s", stream=sys.stdout, level=logging.INFO)
        structlog.configure(
            processors=[
                structlog.contextvars.merge_contextvars,
                structlog.processors.add_log_level,
                structlog.processors.TimeStamper(fmt="iso", utc=True),
                structlog.dev.ConsoleRenderer(colors=False),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
            logger_factory=structlog.PrintLoggerFactory(),
            cache_logger_on_first_use=True,
        )
    return structlog.get_logger(name)


def log_section(title: str) -> None:
    """Print a visible section banner to stdout (used by pipeline phases)."""
    bar = "=" * 78
    print(f"\n{bar}\n{title}\n{bar}")
