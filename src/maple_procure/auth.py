"""Static scoped bearer tokens.

This is a stand-in, and the README says so. The spec's authorization model is OAuth 2.1 with
this server as a resource server; standing up an authorization server is out of proportion to
the project. What is real here is the *boundary*: a token carries scopes, the scopes are
enforced, and 401 and 403 mean different things.

Deliberately not using the SDK's `AuthSettings` path. It requires an `issuer_url` and mounts
`/.well-known/oauth-protected-resource` advertising an authorization server we do not run —
which would be claiming a capability that does not exist. See `docs/DECISIONS.md`.

Tokens are configured as `MAPLE_PROCURE_TOKENS`, space-separated, each entry
`subject:secret:scope,scope`:

    MAPLE_PROCURE_TOKENS="analyst:s3cret:read,pii  ci:0th3r:read"

`subject` is a label for logs (component 5) and never a credential.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass

from .scopes import KNOWN_SCOPES, parse

TOKENS_ENV = "MAPLE_PROCURE_TOKENS"

# RFC 6750 §3.1 error codes. The distinction is the point: `invalid_token` means the credential
# is wrong, `insufficient_scope` means it is right but does not reach far enough.
INVALID_REQUEST = "invalid_request"
INVALID_TOKEN = "invalid_token"  # noqa: S105 — an RFC 6750 error code, not a credential
INSUFFICIENT_SCOPE = "insufficient_scope"


class TokenConfigError(RuntimeError):
    """The token configuration is unusable. Raised at startup, never per request."""


@dataclass(frozen=True)
class Token:
    subject: str
    secret: str
    scopes: frozenset[str]


@dataclass(frozen=True)
class AuthError(Exception):
    """A rejected request, carrying everything the HTTP response needs.

    `status` separates "we do not know who you are" (401) from "we do, and the answer is no"
    (403) — the two must never collapse into one, or a client cannot tell a bad token from a
    token that simply lacks a scope.
    """

    status: int
    code: str
    description: str


def parse_tokens(raw: str | None) -> tuple[Token, ...]:
    """Parse the token configuration. Malformed entries raise; none are skipped.

    A dropped entry would mean a token that silently stops working, which is indistinguishable
    from a stolen-and-revoked one at the moment someone is trying to debug it.
    """
    if not raw or not raw.strip():
        return ()
    tokens: list[Token] = []
    for entry in raw.split():
        parts = entry.split(":")
        if len(parts) != 3 or not all(part.strip() for part in parts):
            # The entry may contain a live secret, so report the position, not the text.
            raise TokenConfigError(
                f"{TOKENS_ENV} entry {len(tokens) + 1} is malformed; expected "
                "'subject:secret:scope,scope'"
            )
        subject, secret, raw_scopes = (part.strip() for part in parts)
        try:
            granted = parse(raw_scopes)
        except ValueError as exc:
            raise TokenConfigError(f"{TOKENS_ENV} entry for {subject!r}: {exc}") from exc
        tokens.append(Token(subject=subject, secret=secret, scopes=granted))

    subjects = [token.subject for token in tokens]
    if len(set(subjects)) != len(subjects):
        raise TokenConfigError(f"{TOKENS_ENV} has duplicate subjects; logs would be ambiguous")
    return tuple(tokens)


def load_tokens(environ: dict[str, str] | None = None) -> tuple[Token, ...]:
    return parse_tokens((environ if environ is not None else os.environ).get(TOKENS_ENV))


def bearer_secret(header: str | None) -> str:
    """Pull the credential out of an `Authorization` header, or raise 401."""
    if not header:
        raise AuthError(401, INVALID_REQUEST, "an Authorization header is required")
    kind, _, secret = header.partition(" ")
    if kind.lower() != "bearer" or not secret.strip():
        raise AuthError(401, INVALID_REQUEST, "expected 'Authorization: Bearer <token>'")
    return secret.strip()


def authenticate(tokens: tuple[Token, ...], header: str | None) -> Token:
    """Resolve an `Authorization` header to a token, or raise `AuthError`.

    Every configured token is compared, with no early exit and `compare_digest` throughout, so
    the time taken does not depend on which token matched or how far a guess got.
    """
    presented = bearer_secret(header)
    matched: Token | None = None
    for token in tokens:
        if hmac.compare_digest(token.secret, presented):
            matched = token
    if matched is None:
        raise AuthError(401, INVALID_TOKEN, "the bearer token is not recognised")
    return matched


def authorize(token: Token, required: str) -> None:
    """Check a token reaches a scope, or raise 403.

    Authenticated and refused is a different answer from unauthenticated, and retrying with the
    same token will never help — so it must not look like a 401 the client should re-auth for.
    """
    if required not in token.scopes:
        raise AuthError(
            403,
            INSUFFICIENT_SCOPE,
            f"this token lacks the {required!r} scope",
        )


def resolve(tokens: tuple[Token, ...], header: str | None, required: str) -> Token:
    """Authenticate a header and check it reaches `required`, or raise `AuthError`.

    The whole boundary in one call, so the two transports that enforce it cannot drift apart.
    `BearerAuth` guards the MCP mount and a FastAPI dependency guards the REST routes; if they
    each built the sequence themselves, a later change to one would silently leave the other
    answering a different status for the same credential — and `.claude/rules/tests.md` §2
    treats that boundary as the thing most worth protecting.
    """
    token = authenticate(tokens, header)
    authorize(token, required)
    return token


def challenge(error: AuthError) -> str:
    """The `WWW-Authenticate` value for a rejection (RFC 6750 §3)."""
    parts = [f'error="{error.code}"', f'error_description="{error.description}"']
    if error.code == INSUFFICIENT_SCOPE:
        parts.append(f'scope="{" ".join(sorted(KNOWN_SCOPES))}"')
    return "Bearer " + ", ".join(parts)
