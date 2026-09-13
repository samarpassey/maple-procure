"""Token parsing and the authenticate/authorise split, without HTTP in the way.

The boundary itself is tested over real requests in `test_app.py`. This file covers the
decisions underneath it: what counts as a valid configuration, and which refusal is which.
"""

from __future__ import annotations

import pytest

from maple_procure import auth, scopes
from maple_procure.auth import AuthError, Token, TokenConfigError

TOKENS = (
    Token("analyst", "sec-analyst", frozenset({"read", "pii"})),
    Token("basic", "sec-basic", frozenset({"read"})),
)


# --- configuration ----------------------------------------------------------------------


def test_no_configuration_yields_no_tokens():
    assert auth.parse_tokens(None) == ()
    assert auth.parse_tokens("   ") == ()


def test_entries_parse_into_subject_secret_and_scopes():
    (token,) = auth.parse_tokens("analyst:s3cret:read,pii")
    assert token.subject == "analyst"
    assert token.secret == "s3cret"
    assert token.scopes == {"read", "pii"}


def test_several_tokens_are_whitespace_separated():
    parsed = auth.parse_tokens("analyst:a:read,pii   ci:b:read")
    assert [token.subject for token in parsed] == ["analyst", "ci"]


@pytest.mark.parametrize(
    "raw", ["analyst:s3cret", "analyst", "analyst:s3cret:read:extra", "a::read"]
)
def test_a_malformed_entry_raises_rather_than_being_skipped(raw):
    # A silently dropped entry is a token that mysteriously stops working — indistinguishable,
    # while debugging, from one that was revoked.
    with pytest.raises(TokenConfigError, match="malformed"):
        auth.parse_tokens(raw)


def test_a_malformed_entry_does_not_echo_the_secret():
    # The value may be a live credential and the message goes to stderr and process logs.
    with pytest.raises(TokenConfigError) as raised:
        auth.parse_tokens("analyst:sup3rs3cret")
    assert "sup3rs3cret" not in str(raised.value)


def test_an_unknown_scope_in_a_token_raises():
    with pytest.raises(TokenConfigError, match="unknown scope"):
        auth.parse_tokens("analyst:s3cret:read,wombat")


def test_duplicate_subjects_are_rejected():
    with pytest.raises(TokenConfigError, match="duplicate subjects"):
        auth.parse_tokens("analyst:a:read analyst:b:read")


def test_load_tokens_reads_the_environment():
    parsed = auth.load_tokens({auth.TOKENS_ENV: "ci:b:read"})
    assert parsed[0].subject == "ci"


# --- authentication: 401 ----------------------------------------------------------------


def test_a_missing_header_is_rejected_as_a_bad_request():
    with pytest.raises(AuthError) as raised:
        auth.authenticate(TOKENS, None)
    assert raised.value.status == 401
    assert raised.value.code == auth.INVALID_REQUEST


@pytest.mark.parametrize("header", ["sec-basic", "Basic sec-basic", "Bearer", "Bearer    "])
def test_a_malformed_header_is_rejected(header):
    with pytest.raises(AuthError) as raised:
        auth.authenticate(TOKENS, header)
    assert raised.value.status == 401


def test_an_unknown_token_is_invalid_token_not_invalid_request():
    # The two 401s differ: one says "you sent no credential", the other "that one is wrong".
    with pytest.raises(AuthError) as raised:
        auth.authenticate(TOKENS, "Bearer not-a-real-token")
    assert raised.value.code == auth.INVALID_TOKEN


def test_a_known_token_authenticates():
    assert auth.authenticate(TOKENS, "Bearer sec-analyst").subject == "analyst"


def test_the_scheme_is_case_insensitive():
    # RFC 7235: the scheme token is case-insensitive, and clients vary.
    assert auth.authenticate(TOKENS, "bearer sec-basic").subject == "basic"


def test_a_prefix_of_a_real_token_does_not_authenticate():
    with pytest.raises(AuthError):
        auth.authenticate(TOKENS, "Bearer sec-")


def test_no_token_is_accepted_when_none_are_configured():
    with pytest.raises(AuthError) as raised:
        auth.authenticate((), "Bearer sec-analyst")
    assert raised.value.status == 401


# --- authorisation: 403 -----------------------------------------------------------------


def test_a_token_reaching_the_scope_is_allowed():
    auth.authorize(TOKENS[0], scopes.PII)  # does not raise


def test_a_token_short_of_the_scope_is_forbidden_not_unauthorized():
    # The single most important distinction in this file: retrying with the same token will
    # never help, so it must not look like a 401 the client should re-authenticate for.
    with pytest.raises(AuthError) as raised:
        auth.authorize(TOKENS[1], scopes.PII)
    assert raised.value.status == 403
    assert raised.value.code == auth.INSUFFICIENT_SCOPE


# --- resolve: the whole boundary in one call ---------------------------------------------


def test_resolve_returns_the_token_when_it_reaches_the_scope():
    assert auth.resolve(TOKENS, "Bearer sec-analyst", scopes.PII).subject == "analyst"


def test_resolve_keeps_the_401_and_403_answers_apart():
    # Both transports enforce the boundary through this one function, so the split has to
    # survive here or it survives nowhere.
    with pytest.raises(AuthError) as missing:
        auth.resolve(TOKENS, None, scopes.READ)
    with pytest.raises(AuthError) as unknown:
        auth.resolve(TOKENS, "Bearer nope", scopes.READ)
    with pytest.raises(AuthError) as short:
        auth.resolve(TOKENS, "Bearer sec-basic", scopes.PII)
    assert (missing.value.status, unknown.value.status, short.value.status) == (401, 401, 403)
    assert missing.value.code == auth.INVALID_REQUEST
    assert unknown.value.code == auth.INVALID_TOKEN
    assert short.value.code == auth.INSUFFICIENT_SCOPE


def test_resolve_checks_the_credential_before_the_scope():
    # An unknown token that also lacks the scope is a 401, not a 403: answering 403 would
    # confirm the token exists.
    with pytest.raises(AuthError) as raised:
        auth.resolve(TOKENS, "Bearer not-a-real-token", scopes.PII)
    assert raised.value.status == 401


# --- the challenge header ---------------------------------------------------------------


def test_the_challenge_names_the_error():
    challenge = auth.challenge(AuthError(401, auth.INVALID_TOKEN, "nope"))
    assert challenge.startswith("Bearer ")
    assert 'error="invalid_token"' in challenge


def test_a_scope_refusal_advertises_the_scopes_that_exist():
    challenge = auth.challenge(AuthError(403, auth.INSUFFICIENT_SCOPE, "nope"))
    assert 'scope="export pii read"' in challenge


def test_the_challenge_never_contains_a_secret():
    for error in (
        AuthError(401, auth.INVALID_TOKEN, "the bearer token is not recognised"),
        AuthError(401, auth.INVALID_REQUEST, "an Authorization header is required"),
    ):
        assert "sec-" not in auth.challenge(error)
