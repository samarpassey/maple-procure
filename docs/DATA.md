# Source data

Verified against the live endpoints on **2026-08-15**. Do not re-derive this by hand; if
something looks wrong, check it and update this file in the same commit.

Publisher: Public Services and Procurement Canada, via CanadaBuys.
Licence: **Open Government Licence – Canada**. Attribution required; redistribution permitted.
We do not redistribute the data — it is downloaded at runtime.

## Endpoints in use

| File | URL | Size | Refresh |
|---|---|---|---|
| Open tender notices | `https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv` | 6.6 MB | Daily, 07:00–08:30 ET |
| Award notices FY2026-27 | `https://canadabuys.canada.ca/opendata/pub/2026-2027-awardNotice-avisAttribution.csv` | 9.9 MB | Daily |

## Endpoints deliberately not used

| File | Size | Why not |
|---|---|---|
| `newTenderNotice-nouvelAvisAppelOffres.csv` | 26 KB | Delta file, every 2h. Useful later for incremental refresh; full file is simpler for now. |
| `tenderNoticeComplete-avisAppelOffresComplet.csv` | large | Includes expired and cancelled notices. Out of scope. |
| `awardNoticeComplete-avisAttributionComplet.csv` | **97 MB** | Full history since 2022. Scope decision — see `DECISIONS.md`. |
| `2012-2022-awardNoticeHistorical-*.csv` | — | Legacy schema, different columns. |

Fiscal years run April 1 → March 31. A new FY award file appears each April 1.

## Shape

Both files are CSV, UTF-8 with BOM (read with `encoding="utf-8-sig"`), and **bilingual**: most
fields appear twice, suffixed `-eng` and `-fra`. We keep English plus the language-neutral
columns and drop `-fra` at ingest.

- Tenders: **67 columns**
- Awards: **68 columns**

### Tender columns that matter

| Column | Use |
|---|---|
| `referenceNumber-numeroReference` | Primary key |
| `title-titre-eng` | Title; FTS |
| `tenderDescription-descriptionAppelOffres-eng` | Description; FTS |
| `tenderClosingDate-appelOffresDateCloture` | `closing_before` filter |
| `publicationDate-datePublication` | Sort |
| `tenderStatus-appelOffresStatut-eng` | Status |
| `procurementCategory-categorieApprovisionnement` | Category filter |
| `gsin-nibs`, `gsinDescription-nibsDescription-eng` | Goods/services classification |
| `unspsc`, `unspscDescription-eng` | Alternate classification |
| `regionsOfDelivery-regionsLivraison-eng` | Region filter |
| `contractingEntityName-nomEntitContractante-eng` | Buyer |
| `noticeURL-URLavis-eng` | Citation URL — always return this |
| `contactInfoName / Email / Phone` | **PII — separate table, `pii` scope only** |

### Award columns that matter

Adds to the above:

| Column | Use |
|---|---|
| `supplierLegalName-nomLegalFournisseur-eng` | Vendor |
| `contractAmount-montantContrat` | Amount |
| `totalContractValue-valeurTotaleContrat` | Amount incl. amendments |
| `contractAwardDate-dateAttributionContrat` | `since` filter |
| `contractNumber-numeroContrat` | Contract id |
| `contractCurrency-contratMonnaie` | Currency — do not assume CAD |
| `awardStatus-attributionStatut-eng` | Status |
| `amendmentNumber-numeroModification` | **Amendments repeat the reference number** |

## Traps

1. **Amendments.** A notice can appear multiple times with different `amendmentNumber`. The
   primary key is `(referenceNumber, amendmentNumber)`, not `referenceNumber` alone. Naive
   `SUM(contractAmount)` double-counts amended contracts — this is exactly what the
   reconciliation test exists to catch.
2. **Currency.** `contractCurrency` is not always CAD. Never sum across currencies silently.
3. **Amounts are strings** and can be blank, `0`, or carry formatting. Parse defensively.
4. **Dates** arrive in more than one format. Normalise to ISO-8601 at ingest; never parse at
   query time.
5. **Schema drift.** Column names have changed before. Ingest asserts the expected column set and
   fails loudly rather than silently writing nulls.
6. **Freshness.** The database is only as current as the last `make ingest`. Every tool result
   carries `as_of` from the `ingest_runs` table. The README must never say "real-time" or "live".

## Provenance

Every ingest writes a row to `ingest_runs`: source URL, HTTP `Last-Modified`, sha256 of the
downloaded bytes, row count, and local ingest timestamp. That table is the only source of truth
for the `as_of` field on tool results.
