"""Did any Aito call fail while this page was computed?

The services behind most pages catch `AitoError` and carry on: one failed
prediction should not take a page down. The answer they return is then
partly or wholly an outage, and storing it would show it to every visitor
until it expires (td-20261105161953190031). Both clients record each
failed call here, and an endpoint that caches watches for failures and
stores only an answer computed without one.

The record is per request, through a ContextVar. Worker threads do not
inherit the caller's context, so a function a pool runs is wrapped in
`in_this_context`; without it, its failures would go unseen.
"""

import contextvars
from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar

T = TypeVar("T")

_failures: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("aito_failures", default=None)


@contextmanager
def watching_aito() -> Iterator[list[str]]:
    """Collect the Aito calls that fail inside the block, this thread's and its wrapped workers'."""
    failures: list[str] = []
    token = _failures.set(failures)
    try:
        yield failures
    finally:
        _failures.reset(token)


def record_failure(description: str) -> None:
    failures = _failures.get()
    if failures is not None:
        failures.append(description)


def in_this_context(fn: Callable[..., T]) -> Callable[..., T]:
    """`fn`, run in a worker thread with the caller's context, so its failures are recorded."""
    parent = contextvars.copy_context()

    def run(*args, **kwargs) -> T:
        # One copy per call: a Context can be entered by one thread at a
        # time. The copies share the caller's failure list.
        return parent.copy().run(fn, *args, **kwargs)

    return run
