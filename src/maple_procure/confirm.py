"""Server-minted confirmation handles: the thing that makes a write need two calls.

Spec `2026-07-28` removed protocol sessions and names this as the replacement for cross-call
state — a server-minted handle passed back as an ordinary tool argument. So this is the
prescribed pattern, not a workaround for missing elicitation.

Four properties, and it is worth being clear which come from where:

* **Unforgeable** — `AESGCMRequestStateCodec`, the SDK's own encrypted-and-authenticated codec.
  A handle is ciphertext; a client cannot read it, edit it, or mint one.
* **Expiring** — five minutes, checked here on redemption.
* **Payload-bound** — the handle carries a hash of the exact rendered content. If the report
  would differ from the one that was previewed, the handle no longer matches it.
* **Single-use** — a nonce recorded on redemption. This is the one property encryption cannot
  provide on its own: a sealed token is perfectly replayable unless something remembers it.

The spent-nonce set is in memory, so it is per process. That is sound for a single instance and
handles live five minutes; a multi-instance deployment would need shared storage, and
`KNOWN_LIMITATIONS.md` says so.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.request_state import AESGCMRequestStateCodec, InvalidRequestState

#: PLAN §6. Long enough for a human to read a preview, short enough that a leaked handle rots.
DEFAULT_TTL_SECONDS = 300.0

#: Space-separated keys, each ≥32 bytes. Unset means a key generated at startup and held only
#: by this process — handles then do not survive a restart, which is safe but surprising.
KEYS_ENV = "MAPLE_PROCURE_CONFIRM_KEYS"


class ConfirmationError(ValueError):
    """A handle that cannot be honoured. Never raised for a *missing* handle — that is a
    preview request, which is the normal first step and not an error."""


@dataclass(frozen=True)
class Handle:
    payload_hash: str
    subject: str
    nonce: str
    expires_at: float


def load_keys(environ: dict[str, str] | None = None) -> list[bytes]:
    """Keys from the environment, or one generated now.

    The codec rejects anything under 32 bytes, so a short key fails at startup rather than
    quietly weakening the seal.
    """
    raw = (environ if environ is not None else os.environ).get(KEYS_ENV)
    if not raw or not raw.strip():
        return [os.urandom(32)]
    return [key.encode() for key in raw.split()]


class ConfirmationStore:
    """Mints and redeems handles. One per server."""

    def __init__(
        self,
        keys: list[bytes] | None = None,
        *,
        ttl: float = DEFAULT_TTL_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._codec = AESGCMRequestStateCodec(keys if keys is not None else load_keys())
        self._ttl = ttl
        self._clock = clock
        self._spent: dict[str, float] = {}

    @property
    def ttl(self) -> float:
        return self._ttl

    def mint(self, *, payload_hash: str, subject: str) -> str:
        """A handle authorising exactly this content, for exactly this caller, for `ttl`."""
        handle = Handle(
            payload_hash=payload_hash,
            subject=subject,
            nonce=secrets.token_urlsafe(16),
            expires_at=self._clock() + self._ttl,
        )
        return self._codec.seal(
            json.dumps(
                {
                    "payload_hash": handle.payload_hash,
                    "subject": handle.subject,
                    "nonce": handle.nonce,
                    "expires_at": handle.expires_at,
                }
            ).encode("utf-8")
        )

    def redeem(self, token: str, *, payload_hash: str, subject: str) -> Handle:
        """Verify and consume a handle, or raise `ConfirmationError`.

        Consuming happens *before* the caller writes anything. If the write then fails the
        handle is still spent and the export must be re-confirmed — the safe direction, since
        the alternative risks writing twice.

        The messages distinguish the failures on purpose: "expired", "already used" and "the
        report changed" call for different next steps, and a handle is not an authentication
        credential — it is already bound to a subject who holds one.
        """
        self._prune()
        try:
            payload = json.loads(self._codec.unseal(token))
        except InvalidRequestState as exc:
            raise ConfirmationError("that is not a confirmation handle this server issued") from exc
        except (ValueError, TypeError) as exc:
            raise ConfirmationError("that confirmation handle is malformed") from exc

        handle = Handle(
            payload_hash=str(payload.get("payload_hash", "")),
            subject=str(payload.get("subject", "")),
            nonce=str(payload.get("nonce", "")),
            expires_at=float(payload.get("expires_at", 0.0)),
        )
        if self._clock() >= handle.expires_at:
            raise ConfirmationError(
                f"that confirmation expired; confirmations last {int(self._ttl)} seconds. "
                "Call again without a handle to preview and confirm afresh."
            )
        if not secrets.compare_digest(handle.subject, subject):
            raise ConfirmationError("that confirmation was issued to a different caller")
        if not secrets.compare_digest(handle.payload_hash, payload_hash):
            raise ConfirmationError(
                "the report has changed since it was previewed, so that confirmation no longer "
                "applies to it. Preview again and confirm the new version."
            )
        if handle.nonce in self._spent:
            raise ConfirmationError(
                "that confirmation has already been used. Each one authorises a single export."
            )
        self._spent[handle.nonce] = handle.expires_at
        return handle

    def _prune(self) -> None:
        """Forget nonces that could no longer be redeemed anyway."""
        now = self._clock()
        expired = [nonce for nonce, expiry in self._spent.items() if expiry <= now]
        for nonce in expired:
            del self._spent[nonce]
