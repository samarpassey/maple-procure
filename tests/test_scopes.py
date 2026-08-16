"""Scope resolution — the mechanism the PII gate rests on.

Component 4 replaces where scopes come from, not what they mean, so these tests should survive
that change untouched. If they don't, the abstraction leaked.
"""

from __future__ import annotations

import pytest

from maple_procure import scopes


def test_no_environment_variable_grants_read_only():
    assert scopes.from_environment({}) == {scopes.READ}


def test_empty_environment_variable_grants_read_only():
    assert scopes.from_environment({scopes.SCOPES_ENV: "   "}) == {scopes.READ}


def test_pii_is_never_granted_by_default():
    # The single most important assertion in this file: personal data is off unless someone
    # deliberately turned it on.
    assert scopes.PII not in scopes.from_environment({})


@pytest.mark.parametrize("raw", ["read,pii", "read pii", " read , pii ", "pii,read"])
def test_scope_lists_accept_commas_and_spaces(raw):
    assert scopes.parse(raw) == {scopes.READ, scopes.PII}


def test_an_unknown_scope_name_raises_rather_than_being_dropped():
    # A typo'd scope that is silently discarded leaves an operator debugging a permission
    # error with no clue that the cause is three characters in an env var.
    with pytest.raises(ValueError, match="unknown scope"):
        scopes.parse("read,piii")


def test_the_error_names_the_valid_scopes():
    with pytest.raises(ValueError, match="export, pii, read"):
        scopes.parse("nonsense")


def test_granted_overrides_the_environment(monkeypatch):
    monkeypatch.setenv(scopes.SCOPES_ENV, "read")
    with scopes.granted({scopes.READ, scopes.EXPORT}):
        assert scopes.current() == {scopes.READ, scopes.EXPORT}


def test_granted_is_restored_on_exit(monkeypatch):
    monkeypatch.setenv(scopes.SCOPES_ENV, "read")
    with scopes.granted({scopes.PII}):
        pass
    assert scopes.current() == {scopes.READ}


def test_granted_nests():
    with scopes.granted({scopes.READ}):
        with scopes.granted({scopes.READ, scopes.PII}):
            assert scopes.PII in scopes.current()
        assert scopes.PII not in scopes.current()


def test_require_passes_when_the_scope_is_held():
    with scopes.granted({scopes.READ, scopes.PII}):
        scopes.require(scopes.PII)  # does not raise


def test_require_raises_when_the_scope_is_missing():
    with scopes.granted({scopes.READ}):
        with pytest.raises(scopes.ScopeError, match="'pii' scope"):
            scopes.require(scopes.PII)


def test_the_refusal_says_what_the_caller_does_hold():
    # A model reading this decides what to tell the user; "denied" alone is not actionable.
    with scopes.granted({scopes.READ}):
        with pytest.raises(scopes.ScopeError, match="Held scopes: read"):
            scopes.require(scopes.EXPORT)
