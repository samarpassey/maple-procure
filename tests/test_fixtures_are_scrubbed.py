"""The committed fixtures must not contain anyone's real contact details.

This exists because the first version of these fixtures did. The generator replaced the
three contact columns and stopped there — but free-text description fields in the source
also contain email addresses and phone numbers, so four real government addresses came
through. Contact details are not confined to the contact columns.

That has a consequence beyond the fixtures, recorded in KNOWN_LIMITATIONS.md: withholding
the `tender_contacts` table does not by itself guarantee a tool result is free of personal
data, because a description can carry an address inline.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

FIXTURES = sorted((Path(__file__).parent / "fixtures").glob("*.csv"))

EMAIL = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?1[-. ])?\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?!\d)")

ALLOWED_EMAIL_DOMAIN = "example.invalid"
ALLOWED_PHONES = {"555-555-0100", "999-999-9999"}


def test_there_are_fixtures_to_check():
    assert FIXTURES, "no fixture CSVs found — this test would pass vacuously"


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_no_real_email_addresses(path: Path):
    found = set(EMAIL.findall(path.read_text(encoding="utf-8")))
    real = {address for address in found if not address.endswith(ALLOWED_EMAIL_DOMAIN)}
    assert not real, f"real email address(es) in {path.name}: {sorted(real)[:5]}"


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_no_real_phone_numbers(path: Path):
    found = {match.strip() for match in PHONE.findall(path.read_text(encoding="utf-8"))}
    real = found - ALLOWED_PHONES
    assert not real, f"real phone number(s) in {path.name}: {sorted(real)[:5]}"
