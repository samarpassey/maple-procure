"""Which capabilities the current caller holds.

Tool handlers ask one question — "does this caller hold `pii`?" — and never care where the
answer came from. That indirection is the whole point of this module: component 4 will resolve
scopes from a bearer token, and nothing in the tool layer has to change when it does.

Over stdio there is no token and no transport to carry one, so scopes come from the
environment and default to `read` alone. Personal data therefore stays off unless a human
running the server has deliberately turned it on.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

READ = "read"
PII = "pii"
EXPORT = "export"
KNOWN_SCOPES = frozenset({READ, PII, EXPORT})

#: Comma- or space-separated scope list used when no transport supplied one.
SCOPES_ENV = "MAPLE_PROCURE_SCOPES"
DEFAULT_SCOPES = frozenset({READ})


class ScopeError(PermissionError):
    """The caller asked for something their scopes do not cover."""


# Set per request by whatever layer knows the caller. `None` means "nobody said", which is
# not the same as "no scopes" — see `current()`.
_granted: ContextVar[frozenset[str] | None] = ContextVar("maple_procure_scopes", default=None)


def parse(raw: str | None) -> frozenset[str]:
    """Parse a scope list. An unknown name raises rather than being dropped.

    Silently ignoring `MAPLE_PROCURE_SCOPES=pii,red` would leave an operator staring at a
    permission error with no hint that they typo'd `read`.
    """
    if not raw or not raw.strip():
        return DEFAULT_SCOPES
    names = frozenset(token for token in raw.replace(",", " ").split() if token)
    unknown = sorted(names - KNOWN_SCOPES)
    if unknown:
        raise ValueError(
            f"unknown scope(s) {', '.join(unknown)}; valid scopes are "
            f"{', '.join(sorted(KNOWN_SCOPES))}"
        )
    return names


def from_environment(environ: dict[str, str] | None = None) -> frozenset[str]:
    return parse((environ if environ is not None else os.environ).get(SCOPES_ENV))


@contextmanager
def granted(scopes: Iterable[str]) -> Iterator[frozenset[str]]:
    """Run a block with an explicit scope set. Component 4 wraps each request in this."""
    resolved = frozenset(scopes)
    token = _granted.set(resolved)
    try:
        yield resolved
    finally:
        _granted.reset(token)


def current() -> frozenset[str]:
    """The scopes in force right now, falling back to the environment."""
    granted_scopes = _granted.get()
    return from_environment() if granted_scopes is None else granted_scopes


def require(scope: str) -> None:
    """Raise `ScopeError` unless the caller holds `scope`.

    The message names the scope and how to obtain it, because the most likely reader is a
    model deciding what to tell the user — "ask an administrator for X" is actionable,
    "permission denied" is not.
    """
    if scope not in current():
        raise ScopeError(
            f"this request needs the {scope!r} scope, which this caller does not hold. "
            f"Held scopes: {', '.join(sorted(current())) or 'none'}."
        )
