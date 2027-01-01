---
name: ccworks
description: Drive SAP Concur through the ccworks CLI — list, inspect, reconcile, and submit expense reports; attach receipts; manage chartstring allocations, card transactions, and delegates. Use whenever the user asks about Concur expense reports, receipts, corporate card transactions, chartstrings/cost centers, expense delegates, or mentions ccworks.
---

# ccworks — SAP Concur automation

`ccworks` drives Concur via Playwright browser automation against a saved
session. Commands are grouped by resource: `ccworks <group> <subcommand>`.

## Invocation

`ccworks <group> <sub>` (installed) and `./ccworks <group> <sub>` (repo checkout)
take identical arguments — the launcher forwards verbatim. The launcher
additionally owns checkout-only chores that do not exist in the CLI: `setup`,
`test-local`, `test-docker`, `test-browser-smoke`, `test-reports-live`,
`test-receipts-live`.

**A stale install is the common trap.** The installed binary tracks whatever
version was released, not the working tree. If a command fails with
`invalid choice: 'report'` and the error lists flat names (`query`,
`report-details`, …), the binary on PATH predates this surface — do not rewrite
the command to the old names. Prefer `./ccworks` from the checkout, and tell the
user their install is stale.

From a checkout without the package on PATH, use `.venv/bin/python -m
ccworks.cli` (or just `./ccworks`).

Global flags work anywhere in the argument list: `-v/--verbose`,
`--output {json,text}` (default `json`).

## Read stdout, ignore stderr

**stdout is JSON. stderr is logs, spinners, and session warnings.** Parse only
stdout; use `--output text` when the user wants prose rather than data:

```sh
ccworks report list --historical --view "Last 90 Days" 2>/dev/null | jq '.'
```

## Session first — a human signs in, ccworks notices

Run `ccworks session status` before any Concur operation.

`session login` opens a **headed browser for manual SSO** and needs a human to
sign in. On an expired session other commands offer interactive re-login *only
if stdin is a TTY* — under agent Bash it is not, so they print
`[SESSION EXPIRED]` to stderr and exit `1`. Do not retry them.

With no terminal attached (agent Bash, or `!` in Claude Code), `session login`
does not wait for ENTER: it watches the browser and continues by itself once the
Concur home page has loaded with a live session, then verifies it headlessly.
Start it yourself as a **background** command and tell the user:

> A Concur sign-in window is open. Sign in and finish MFA there; ccworks will
> save the session by itself once the Concur home page loads.

Wait for the command to exit rather than polling. It gives up after
`CCWORKS_LOGIN_TIMEOUT_SECONDS` (default 900) or when the window is closed.
While it runs, every other ccworks command, including a second
`session login`, reports `ccworks is busy`: that is the login holding the lock,
not a fault. In a real terminal the old flow is unchanged: sign in, then press
ENTER.

Session state is `$CCWORKS_STATE_DIR/concur_session.json`, defaulting to
`~/Library/Application Support/ccworks` (macOS) or `$XDG_STATE_HOME/ccworks`
(Linux). It holds live auth cookies — never print, copy, or commit it.

Concur's JWT lasts about 60 minutes. Every command writes the refreshed cookies
back on a clean exit, so ordinary use keeps the session alive; a gap longer than
the JWT's life does not. `session status` reports `expires_in_minutes`, so check
it before starting a long run rather than discovering the expiry partway
through — and prefer one `report apply-json` pass over many single-row commands,
which is one cookie lifecycle instead of N.

Budget roughly **113s per transaction** for a full pass (text + receipt + save
is ~10s of that; an allocation's clear-and-add, each verified against a fresh
reload, is ~103s). A 16-row statement is ~30 min with allocations, ~3 min
without. One full pass fits a session; a teardown plus a re-apply does not.
`report apply-json` refuses a payload it estimates cannot finish and stops
cleanly with `remaining_indices` if the session runs short — re-run
`session login` and apply only those rows. `--ignore-session-budget` overrides.

`session login` always starts from an empty cookie jar, so it shows the Concur
login screen even when the saved session is healthy. That is not a symptom of a
broken session; it warns you what it is about to discard and lets you Ctrl-C.
`CCWORKS_SKIP_BROWSER_BOOTSTRAP=1` skips the runtime Chromium bootstrap.

## Confirm before anything outward-facing or destructive

These touch real financial records or notify real people. Say exactly what will
happen and get explicit confirmation **before** running them — never as a side
effect of a broader request. Never run one as a smoke test; use `--help` to
check that a command parses.

| Command | Why |
|---|---|
| `report submit`, `report reconcile --submit` | Sends the report to approvers. Outward-facing, not silently undoable. |
| `report delete NAME` | Deletes one report. |
| `report delete --all-drafts` | Deletes **every** draft report. |
| `receipt delete --all` | Deletes **every** available receipt. |
| `nuke` | Both of the above at once. |

`report reconcile` without `--submit` is review-only and leaves the report in
draft. Prefer it, show the user the result, then ask before submitting.

## Addressing things

- Reports are addressed **by name**, not ID. Always quote:
  `ccworks report show "Reconciliation Report A"`
- Transaction indices are **1-based and dense**, and mean the same row in
  `report show`, `txn update`, `txn allocate`, and `report apply-json`. Several
  at once: `ccworks txn update "Report A" 1 2 5 --justification "Conference travel"`
- Indices are positional, so they are only valid while the report is unchanged.
  Re-run `report show` before acting on numbers from an earlier capture; do not
  reuse indices from a JSON file written by ccworks before 0.3.0.

## Receipts in a capture

Each row of `report show` carries `has_receipt` and `attached_receipt` (the
attached file's name, `""` when none) when Concur's grid shows a receipt
column. Use them to confirm attachments after `apply-json` instead of trusting
its "saved" result alone. They are read-only output: `apply-json` ignores them,
and only `receipt_file_path` / `receipt_file` upload a file.

## Check `extraction` before trusting a capture

`report show` returns an `extraction` block; `"success": true` alone does not
mean the data is complete. Read it and tell the user what it says:

- `identical_line_items` — rows with byte-identical text. They are **kept** (two
  shipments the same day for the same amount are two expenses). Mention them; do
  not treat them as errors or dedupe them yourself.
- `skipped_candidates` — non-expense rows filtered out, with a reason each.
- `deep_scan_failures` (with `--deep`) — rows whose detail pane never opened;
  they carry shallow fields only.
- `complete` — false when anything above means the capture is partial.

Never sum amounts or reconcile from a capture where `complete` is false without
saying so.

An expense whose type is `Undefined` cannot be saved at all: Concur rejects the
save with "you must provide valid information for: Expense Type", so a business
purpose or comment written to that row will not persist until a valid type is
set. Set the type in the same `apply-json` row and both land together.

`report apply-json` verifies that the row at each index carries the expense's
amount and vendor, and **refuses** that row otherwise. If you see
"Row does not match supplied expense", the JSON is stale — re-run `report show`
and rebuild it. Do not try to guess a corrected index.

Two more write rules for `apply-json`:

- **Omit a field to leave it alone; pass `""` to clear it.** When changing one
  field, send only that field. Do not helpfully round-trip every field you read —
  and never fill a blank with `""` to "normalize" the payload, since that clears
  real data in Concur.
- **Rows in `extraction.deep_scan_failures` are withheld** and reported as
  `[SKIP]`. Their captured fields are empty only because the pane never opened.
  Do not reach for `--include-incomplete` to silence that; tell the user the row
  needs setting in the Concur UI.
- If a name is ambiguous or unverified, run `report list` (drafts) or
  `report list --historical` and confirm the exact string first.

## Commands

**report** — `list [--historical] [--view F]`, `show NAME [--deep] [--view F]`,
`create [--name --purpose --comment --headed]`,
`update NAME [--name --purpose --comment --justification]`,
`reconcile NAME [--rules PATH] [--submit]`, `submit NAME`,
`delete NAME | --all-drafts`, `apply-json PATH`

`--deep` opens every transaction for full detail; much slower, so use it only
when row summaries are insufficient. `--view` is valid only with `--historical`
— passing it to a draft listing is a usage error, not a silent no-op.

**Views** are Concur's own labels, matched exactly (case aside): `Active
Reports`, `Sent for Payment (90 Days)`, `Last 90 Days`, `This Year`, `Last
Year`. `Date Range` needs dates ccworks cannot enter. Any other name fails at
once and the error lists the real views; there is no `All Reports`. Every view
but Active Reports is a grid of processed reports, and `report list --historical`
returns each one's `status`, `report_number`, `report_date`, `date_range` and
`amount`. To look back a year on 1 January, use `Last Year`; `This Year` is
empty.

Processed reports are read-only: `report show --deep` cannot open their rows,
so every row lands in `deep_scan_failures`. The row summary still has date,
type, vendor and amount. For business purposes and chartstrings
of a past report, use `txn allocations NAME --view V`; each `raw_section` is the
print view's text for that expense.

**txn** — `update NAME IDX... [--type --purpose --comment --justification]`,
`allocations NAME [--view F]`, `allocate NAME IDX --dept D --fund F [--prog P]`,
`unallocate NAME IDX`, `attach-receipt NAME --merchant M --file PATH`

`--justification` sets business purpose *and* comment to the same text.

`txn allocate` **adds** an allocation; it never replaces one. A second
allocation splits the expense by percentage (two become 50/50), so allocating an
already-allocated expense does not supersede the old chartstring — it divides
the money between them, and both writes report success. To *replace* a
chartstring, `txn unallocate NAME IDX` first, then allocate. Clearing an
expense that has none is a reported no-op, not an error.

`txn allocations` lists chartstrings for the whole report from the print view.
Its `index` is deliberately `null` and its `section_number` is **not** the
shared row index — correlate on date + amount instead. Its `chartstring` is
`dept-fund`, plus `-program` when the expense has one (`25604-A0005-FC121`).
Only the first allocation of a split expense is reported.

Editing any field on an **allocated** expense makes Concur ask "Update Other
Items?" before it will commit. ccworks answers "Do Not Update", saving the
expense-level change and leaving the allocations' own text alone. Allocate
last: doing it before the text edits means every later write pays for that
dialog.

**card** — `list [--view F]`, `show MERCHANT_OR_ID [--view F]` (default view
`"All Corporate and Personal Cards"`)

**receipt** — `delete --all` (the `--all` flag is required; there is no
per-receipt delete)

**delegate** — `add WHO [--can prepare submit approve]` (default `prepare`),
`remove WHO`

**session** — `login`, `status`

**api** — `test` (needs `.env` OAuth creds)

**nuke** — top-level; deletes all drafts and all receipts

## Reconcile rules JSON

`--rules PATH` takes an object keyed by **merchant substring**, matched
case-insensitively; the first key that matches wins, so order most-specific
first:

```json
{
  "United Airlines": {
    "expense_type": "Airfare",
    "business_purpose": "INFORMS 2026 travel",
    "comment": "Economy, booked in advance",
    "allocation_code": "(25605) ORF-Technical Support",
    "receipt_path": "/Users/you/receipts/united.pdf"
  }
}
```

All fields optional; `receipt` is an accepted alias for `receipt_path`.
Unmatched transactions are **skipped with a warning on stderr** — after
reconciling, report which rows were skipped instead of implying full coverage.

## Working style

- Read before write: `report show` first, then update.
- One report at a time; these are browser-driven and slow. Batch indices into a
  single `txn update` rather than looping the command.
- Report failures verbatim, including stderr skip warnings. A command that
  "succeeded" while matching zero transactions did nothing.
