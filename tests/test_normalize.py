"""Parser tests.

Every case here is a real value shape observed in the live CanadaBuys files, not an invented
one. Where a case is included because the field is frequently absent or malformed, the
docstring says so.
"""

from __future__ import annotations

import pytest

from maple_procure import normalize as nz


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("  spaced  ", "spaced"), ("", None), ("   ", None), (None, None)],
)
def test_text_collapses_blanks_to_none(raw, expected):
    assert nz.text(raw) == expected


def test_date_handles_both_shapes_the_files_use():
    # Publication dates are date-only; tender closing dates carry a time.
    assert nz.date("2026-05-19") == "2026-05-19"
    assert nz.date("2029-03-31T13:00:00") == "2029-03-31T13:00:00"


def test_date_returns_none_rather_than_raising_on_junk():
    # One malformed date must not abort a 3,000-row load.
    assert nz.date("not a date") is None
    assert nz.date("") is None


def test_money_parses_the_plain_decimal_strings_the_files_use():
    assert nz.money("2000000.00") == 2000000.00
    assert nz.money("324013.99") == 324013.99


def test_money_tolerates_formatting_and_rejects_junk():
    assert nz.money("$1,234.50") == 1234.50
    assert nz.money("") is None
    assert nz.money("N/A") is None
    assert nz.money("-5") is None


def test_multi_splits_the_newline_star_format():
    # Categories arrive as e.g. "*GD\n*SRV" for a notice covering both.
    assert nz.multi("*GD\n*SRV") == ["GD", "SRV"]
    assert nz.multi("*CNST") == ["CNST"]
    assert nz.multi("") == []


def test_category_labels_translate_codes_a_reader_cannot_decipher():
    assert nz.category_labels("*GD") == "Goods"
    assert nz.category_labels("*GD\n*SRV") == "Goods; Services"
    assert nz.category_labels("*SRVTGD") == "Services related to goods"


def test_unknown_category_codes_pass_through_rather_than_vanishing():
    assert nz.category_labels("*NEWCODE") == "NEWCODE"


class TestAwardValue:
    """Choosing which amount field to aggregate on.

    In the FY2026-27 file, 1,496 of 2,751 rows have contractAmount == 0 and 866 have
    totalContractValue == 0. Zero means "not disclosed", not "free".
    """

    def test_prefers_total_contract_value_when_both_are_present(self):
        assert nz.award_value(100.0, 250.0) == 250.0

    def test_falls_back_to_contract_amount_when_total_is_zero(self):
        assert nz.award_value(100.0, 0.0) == 100.0

    def test_returns_none_when_neither_is_usable(self):
        # Excluded from totals rather than counted as zero, which would understate spend.
        assert nz.award_value(0.0, 0.0) is None
        assert nz.award_value(None, None) is None
