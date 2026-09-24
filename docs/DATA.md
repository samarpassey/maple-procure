# Source data

Verified against the live endpoints and a full load of both files on **2026-08-16**. Do not
re-derive this by hand; if something looks wrong, check it and update this file in the same
commit.

Publisher: Public Services and Procurement Canada, via CanadaBuys.
Licence: **Open Government Licence – Canada**. Attribution required; redistribution permitted.
We do not redistribute the data — it is downloaded at runtime.

## Endpoints in use

| File | URL | Size | Rows | Refresh |
|---|---|---|---|---|
| Open tender notices | `.../openTenderNotice-ouvertAvisAppelOffres.csv` | 6.6 MB | **936** | Daily, 07:00–08:30 ET |
| Award notices FY2026-27 | `.../2026-2027-awardNotice-avisAttribution.csv` | 9.9 MB | **2,751** | Daily |

Base: `https://canadabuys.canada.ca/opendata/pub`

The row counts are small; the file size is mostly long description text. Ingest is dominated by
download time, not by processing. The row counts above are what a full load showed on the date at
the top of this file, and they move as CanadaBuys publishes: a load on 2026-09-23 read 916 tenders
and 4,049 awards.

## Endpoints deliberately not used

| File | Why not |
|---|---|
| `newTenderNotice-…csv` (26 KB, every 2h) | Delta file. Useful for incremental refresh later; the full file is simpler now. |
| `tenderNoticeComplete-…csv` | Includes expired and cancelled notices. Out of scope. |
| `awardNoticeComplete-…csv` (**97 MB**) | Full history since 2022. Scope decision — see `DECISIONS.md`. |
| `2012-2022-awardNoticeHistorical-…csv` | Legacy schema, different columns. |

Fiscal years run April 1 → March 31. A new FY award file appears each April 1.

## Fetching

**The endpoint sits behind a WAF with two quirks that cost real debugging time:**

1. It returns **403 to httpx's default User-Agent**, and also to any User-Agent **containing a
   URL** — so the conventional `Name/0.1 (+https://project.url)` form is refused. A plain
   product token (`MapleProcure/0.1`) works.
2. **HEAD is refused outright.** Only GET works.

Bulk downloading repeatedly in quick succession also draws transient 403s.

## Shape

Both files are CSV, UTF-8 with BOM (read with `encoding="utf-8-sig"`), and **bilingual**: most
fields appear twice, suffixed `-eng` and `-fra`. We keep English plus the language-neutral
columns and drop `-fra` at ingest.

- Tenders: **67 columns** (we read 28)
- Awards: **80 columns** (we read 30)

Some tender descriptions exceed Python's default 128 KB csv field limit, which has to be raised.

## Traps

Each of these was found by loading the real files, and several contradict what the shape of the
data suggests.

1. **Reference numbers are unique.** 936 tenders, 936 distinct references; 2,751 awards, 2,751
   distinct references. Amendments do **not** reuse a reference number — each amendment is
   published as its own notice, tagged by `amendmentType` (`Original` / `Amendment` /
   `Termination`). So the primary key is `reference_number` alone. An earlier version of this
   file claimed the opposite; it was wrong.
2. **Awards have no URL column at all**, and 520 of 936 tenders have an empty `noticeURL`. Where
   it is populated it usually points at a third-party portal (Ariba, MERX), not CanadaBuys. See
   *Notice URLs* below.
3. **Amount fields are mostly zero.** In FY2026-27, `contractAmount` is 0 in 1,496 of 2,751 rows
   and blank in 204; `totalContractValue` is 0 in 866 and blank in 18. Zero means *not
   disclosed*, not *free*. Only **1,941 rows (70.6%)** have a usable figure. The two fields
   disagree in 82 rows where both are populated.
4. **Currency is not always CAD and is often missing**: 2,527 CAD, 178 blank, 42 USD, 4 EUR.
   Never sum across currencies.
5. **Tender closing dates carry a time and no timezone** — `2029-03-31T13:00:00`. The source
   does not publish an offset. Publication dates are date-only.
6. **Category is a code, and is multi-valued.** Values look like `*GD`, `*SRV`, `*CNST`,
   `*SRVTGD`, and a notice covering two categories holds `*GD\n*SRV` — newline-separated, each
   `*`-prefixed. `regionsOfDelivery` and `tradeAgreements` use the same convention.
   Codes: `GD` Goods, `SRV` Services, `CNST` Construction, `SRVTGD` Services related to goods.
7. **`regionsOfDelivery` is blank on 126 of 936 open tenders**, so region filtering silently
   misses them.
8. **Contact details are in the clear** — `contactInfoName`, `contactInfoEmail`,
   `contactInfoPhone` — on essentially every tender row. See `DECISIONS.md`.
9. **Freshness.** The database is only as current as the last `make ingest`. Every tool result
   carries `as_of` from `ingest_runs`. The README must never say "real-time" or "live".

## Notice URLs

CanadaBuys serves a canonical page per notice, and the URL can be constructed from the
reference number:

- Tenders: `https://canadabuys.canada.ca/en/tender-opportunities/tender-notice/{reference}`
- Awards: `https://canadabuys.canada.ca/en/tender-opportunities/award-notice/{reference}`

The two paths are type-specific — an award reference 404s under `tender-notice/` — and a
fabricated reference 404s, so these are real lookups rather than a catch-all route.

Constructed URLs resolve for references beginning `MX-`, `cb-`, or `WS`, which covers **889 of
936** open tenders. Legacy `PW-` and `SSC-` references 404, so we store NULL for those rather
than emit a link that breaks. The publisher's own `noticeURL`, where present, is kept separately
as `external_url`.

## Provenance

Every ingest writes one row per source to `ingest_runs`: source URL, HTTP `Last-Modified`,
sha256 of the downloaded bytes, byte count, row count, rows skipped, any unread columns, and the
ingest timestamp. That table is the only source of truth for the `as_of` field on tool results.
