---
paths:
  - "src/maple_procure/ingest*.py"
  - "src/maple_procure/ingest/**"
---

# Ingest rules

Read `docs/DATA.md` before changing anything here. It has the verified endpoints, the column map,
and the traps.

- **Fail loudly on schema drift.** Assert the expected column set on every download. A missing or
  renamed column raises; it never silently writes nulls. This is the whole reason the ingest tests
  exist — the CSV is the untrusted input boundary.
- **Stream, don't buffer.** Files are 6–10 MB now and grow each fiscal year.
- **Read with `encoding="utf-8-sig"`.** The files carry a BOM.
- **Drop `-fra` columns.** Keep English plus language-neutral fields.
- **Normalise at ingest, never at query time.** Dates → ISO-8601. Amounts → numeric, with blanks
  and malformed values recorded as NULL rather than 0.
- **Primary key is `(referenceNumber, amendmentNumber)`.** Amendments repeat the reference number.
- **Never assume CAD.** Carry `contractCurrency` through.
- **Contacts go to `tender_contacts`**, never into the main tender rows.
- **Write an `ingest_runs` row every time**: source URL, HTTP `Last-Modified`, sha256 of the
  bytes, row count, ingest timestamp. This table is the sole source of the `as_of` value that
  every tool result carries.
- Ingest is idempotent — running it twice produces the same database.
