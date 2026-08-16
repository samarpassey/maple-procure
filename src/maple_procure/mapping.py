"""Declarative mapping from CSV columns to database fields.

One `Field` per database column, in table order. This is the single place a field is
declared: the DDL column list, the INSERT column order, and the row builder all derive
from these tuples, so a field can never be added to one and forgotten in another.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import normalize as nz
from .sources import AWARD_COLUMNS, TENDER_COLUMNS, TENDER_CONTACT_COLUMNS, canonical_url

Raw = dict[str, str]


@dataclass(frozen=True)
class Field:
    """One database column and how to produce its value from a CSV row.

    Either `column` (read that column and apply `transform`) or `derive` (compute from the
    whole row), never both.
    """

    name: str
    sql_type: str = "TEXT"
    column: str | None = None
    transform: Callable[[str | None], Any] = nz.text
    derive: Callable[[Raw], Any] | None = None

    def value(self, raw: Raw) -> Any:
        if self.derive is not None:
            return self.derive(raw)
        return self.transform(raw.get(self.column or ""))


def build_row(fields: tuple[Field, ...], raw: Raw) -> tuple:
    return tuple(field.value(raw) for field in fields)


def names(fields: tuple[Field, ...]) -> tuple[str, ...]:
    return tuple(field.name for field in fields)


def _mapped(
    columns: dict[str, str],
    key: str,
    *,
    sql_type: str = "TEXT",
    transform: Callable[[str | None], Any] = nz.text,
) -> Field:
    """A field named after its key in the column map — the common case."""
    return Field(name=key, sql_type=sql_type, column=columns[key], transform=transform)


def _tender(key: str, transform: Callable[[str | None], Any] = nz.text) -> Field:
    return _mapped(TENDER_COLUMNS, key, transform=transform)


def _award(
    key: str, transform: Callable[[str | None], Any] = nz.text, sql_type: str = "TEXT"
) -> Field:
    return _mapped(AWARD_COLUMNS, key, sql_type=sql_type, transform=transform)


def _reference(columns: dict[str, str], raw: Raw) -> str | None:
    return nz.text(raw.get(columns["reference_number"]))


def _award_value(raw: Raw) -> float | None:
    return nz.award_value(
        nz.money(raw.get(AWARD_COLUMNS["contract_amount"])),
        nz.money(raw.get(AWARD_COLUMNS["total_contract_value"])),
    )


TENDER_FIELDS: tuple[Field, ...] = (
    _tender("reference_number"),
    _tender("amendment_number"),
    _tender("solicitation_number"),
    _tender("title"),
    _tender("description"),
    _tender("status"),
    _tender("publication_date", nz.date),
    _tender("closing_date", nz.date),
    _tender("expected_start_date", nz.date),
    _tender("expected_end_date", nz.date),
    Field("category", column=TENDER_COLUMNS["category"], transform=nz.category_labels),
    Field("category_code", column=TENDER_COLUMNS["category"], transform=nz.joined),
    _tender("gsin"),
    _tender("gsin_description"),
    _tender("unspsc"),
    _tender("unspsc_description"),
    _tender("notice_type"),
    _tender("procurement_method"),
    _tender("trade_agreements", nz.joined),
    _tender("regions_of_delivery", nz.joined),
    _tender("regions_of_opportunity", nz.joined),
    _tender("buyer_name"),
    _tender("buyer_city"),
    _tender("buyer_province"),
    _tender("end_user_name"),
    Field(
        "notice_url",
        derive=lambda raw: canonical_url(_reference(TENDER_COLUMNS, raw) or "", "tender"),
    ),
    _tender("external_url"),
)

CONTACT_FIELDS: tuple[Field, ...] = (
    Field("reference_number", derive=lambda raw: _reference(TENDER_COLUMNS, raw)),
    _mapped(TENDER_CONTACT_COLUMNS, "contact_name"),
    _mapped(TENDER_CONTACT_COLUMNS, "contact_email"),
    _mapped(TENDER_CONTACT_COLUMNS, "contact_phone"),
)

AWARD_FIELDS: tuple[Field, ...] = (
    _award("reference_number"),
    _award("amendment_number"),
    _award("solicitation_number"),
    _award("contract_number"),
    _award("title"),
    _award("description"),
    _award("status"),
    _award("publication_date", nz.date),
    _award("award_date", nz.date),
    _award("contract_start_date", nz.date),
    _award("contract_end_date", nz.date),
    _award("contract_amount", nz.money, "REAL"),
    _award("total_contract_value", nz.money, "REAL"),
    Field("award_value", sql_type="REAL", derive=_award_value),
    _award("currency"),
    _award("instrument_type"),
    _award("amendment_type"),
    Field("category", column=AWARD_COLUMNS["category"], transform=nz.category_labels),
    Field("category_code", column=AWARD_COLUMNS["category"], transform=nz.joined),
    _award("gsin"),
    _award("gsin_description"),
    _award("unspsc"),
    _award("unspsc_description"),
    _award("procurement_method"),
    _award("regions_of_delivery", nz.joined),
    _award("supplier_name"),
    _award("supplier_city"),
    _award("supplier_province"),
    _award("supplier_country"),
    _award("buyer_name"),
    _award("buyer_province"),
    _award("end_user_name"),
    Field(
        "notice_url",
        derive=lambda raw: canonical_url(_reference(AWARD_COLUMNS, raw) or "", "award"),
    ),
)
