"""Source definitions for the CanadaBuys open data files.

Column names are verified against the live files — see `docs/DATA.md`. The `required`
set is the drift guard: if any of these disappear or get renamed, ingest fails rather
than silently writing nulls.
"""

from __future__ import annotations

from dataclasses import dataclass

BASE = "https://canadabuys.canada.ca/opendata/pub"

# Canonical CanadaBuys notice URLs can be constructed from the reference number, but only
# for these prefixes. Legacy `PW-` and `SSC-` references 404 on the modern site, so we leave
# their URL null and fall back to whatever the file supplies. Verified 2026-08-16.
URL_CONSTRUCTIBLE_PREFIXES = ("MX-", "cb-", "WS")

TENDER_URL = "https://canadabuys.canada.ca/en/tender-opportunities/tender-notice/{ref}"
AWARD_URL = "https://canadabuys.canada.ca/en/tender-opportunities/award-notice/{ref}"

# Procurement category codes as they appear in the files, with display labels.
CATEGORY_LABELS = {
    "GD": "Goods",
    "SRV": "Services",
    "CNST": "Construction",
    "SRVTGD": "Services related to goods",
}


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    table: str
    required: frozenset[str]


TENDER_COLUMNS = {
    "reference_number": "referenceNumber-numeroReference",
    "amendment_number": "amendmentNumber-numeroModification",
    "solicitation_number": "solicitationNumber-numeroSollicitation",
    "title": "title-titre-eng",
    "description": "tenderDescription-descriptionAppelOffres-eng",
    "status": "tenderStatus-appelOffresStatut-eng",
    "publication_date": "publicationDate-datePublication",
    "closing_date": "tenderClosingDate-appelOffresDateCloture",
    "expected_start_date": "expectedContractStartDate-dateDebutContratPrevue",
    "expected_end_date": "expectedContractEndDate-dateFinContratPrevue",
    "category": "procurementCategory-categorieApprovisionnement",
    "gsin": "gsin-nibs",
    "gsin_description": "gsinDescription-nibsDescription-eng",
    "unspsc": "unspsc",
    "unspsc_description": "unspscDescription-eng",
    "notice_type": "noticeType-avisType-eng",
    "procurement_method": "procurementMethod-methodeApprovisionnement-eng",
    "trade_agreements": "tradeAgreements-accordsCommerciaux-eng",
    "regions_of_delivery": "regionsOfDelivery-regionsLivraison-eng",
    "regions_of_opportunity": "regionsOfOpportunity-regionAppelOffres-eng",
    "buyer_name": "contractingEntityName-nomEntitContractante-eng",
    "buyer_city": "contractingEntityAddressCity-entiteContractanteAdresseVille-eng",
    "buyer_province": "contractingEntityAddressProvince-entiteContractanteAdresseProvince-eng",
    "end_user_name": "endUserEntitiesName-nomEntitesUtilisateurFinal-eng",
    "external_url": "noticeURL-URLavis-eng",
}

TENDER_CONTACT_COLUMNS = {
    "contact_name": "contactInfoName-informationsContactNom",
    "contact_email": "contactInfoEmail-informationsContactCourriel",
    "contact_phone": "contactInfoPhone-contactInfoTelephone",
}

AWARD_COLUMNS = {
    "reference_number": "referenceNumber-numeroReference",
    "amendment_number": "amendmentNumber-numeroModification",
    "solicitation_number": "solicitationNumber-numeroSollicitation",
    "contract_number": "contractNumber-numeroContrat",
    "title": "title-titre-eng",
    "description": "awardDescription-descriptionAttribution-eng",
    "status": "awardStatus-attributionStatut-eng",
    "publication_date": "publicationDate-datePublication",
    "award_date": "contractAwardDate-dateAttributionContrat",
    "contract_start_date": "contractStartDate-contratDateDebut",
    "contract_end_date": "contractEndDate-dateFinContrat",
    "contract_amount": "contractAmount-montantContrat",
    "total_contract_value": "totalContractValue-valeurTotaleContrat",
    "currency": "contractCurrency-contratMonnaie",
    "instrument_type": "instrumentType-typeInstrument-eng",
    "amendment_type": "amendmentType-typeModification-eng",
    "category": "procurementCategory-categorieApprovisionnement",
    "gsin": "gsin-nibs",
    "gsin_description": "gsinDescription-nibsDescription-eng",
    "unspsc": "unspsc",
    "unspsc_description": "unspscDescription-eng",
    "procurement_method": "procurementMethod-methodeApprovisionnement-eng",
    "regions_of_delivery": "regionsOfDelivery-regionsLivraison-eng",
    "supplier_name": "supplierLegalName-nomLegalFournisseur-eng",
    "supplier_city": "supplierAddressCity-fournisseurAdresseVille-eng",
    "supplier_province": "supplierAddressProvince-fournisseurAdresseProvince-eng",
    "supplier_country": "supplierAddressCountry-fournisseurAdressePays-eng",
    "buyer_name": "contractingEntityName-nomEntitContractante-eng",
    "buyer_province": "contractingEntityAddressProvince-entiteContractanteAdresseProvince-eng",
    "end_user_name": "endUserEntitiesName-nomEntitesUtilisateurFinal-eng",
}

OPEN_TENDERS = Source(
    name="open_tenders",
    url=f"{BASE}/openTenderNotice-ouvertAvisAppelOffres.csv",
    table="tenders",
    required=frozenset({*TENDER_COLUMNS.values(), *TENDER_CONTACT_COLUMNS.values()}),
)

AWARDS_CURRENT_FY = Source(
    name="awards_fy2026_27",
    url=f"{BASE}/2026-2027-awardNotice-avisAttribution.csv",
    table="awards",
    required=frozenset(AWARD_COLUMNS.values()),
)

SOURCES = (OPEN_TENDERS, AWARDS_CURRENT_FY)


def canonical_url(reference_number: str, kind: str) -> str | None:
    """Build the canadabuys.canada.ca notice URL, or None if this reference can't resolve."""
    if not reference_number.startswith(URL_CONSTRUCTIBLE_PREFIXES):
        return None
    template = TENDER_URL if kind == "tender" else AWARD_URL
    return template.format(ref=reference_number)
