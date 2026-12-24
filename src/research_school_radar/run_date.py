"""One calendar day for decisions and dated outputs, separate from real fetch times.

Use copy_context().run per executor submission. New worker threads do not
inherit the evaluation day automatically.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from typing import Callable, Iterator

_day: ContextVar[date | None] = ContextVar("summa_evaluation_day", default=None)


def current_date(fallback: Callable[[], date] | date = date.today) -> date:
    """Outside a run, a standalone listing can use its recorded fetch day."""
    return _day.get() or (fallback() if callable(fallback) else fallback)


@contextmanager
def evaluation_date(as_of: date | None = None) -> Iterator[date]:
    day = as_of or current_date()
    token = _day.set(day)
    try:
        yield day
    finally:
        _day.reset(token)
