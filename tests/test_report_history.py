"""Processed-report views reproduced with synthetic copies of live Concur markup.

Concur shows draft reports as tiles on "Active Reports", but every other view
(Last 90 Days, This Year, Last Year, ...) as a data grid of ``div[role=row]``
rows. ccworks only knew the tile selectors, so against live Concur
``report list --historical`` returned ``[]`` and ``report show --view`` said
"No report cards visible" on a page listing a year of reports. The markup
below mirrors the live grid and View dropdown; names and IDs are synthetic.
"""

import os
import time
import unittest
from contextlib import ExitStack
from unittest.mock import Mock

from playwright.sync_api import sync_playwright

from ccworks.browser_client import ConcurBrowserClient

os.environ.setdefault("CCWORKS_SKIP_BROWSER_BOOTSTRAP", "1")


def _grid_row(key, name, number, status, date, amount):
    cell = (
        '<div class="sapcnqr-data-grid-list__cell" data-row-key="{k}" role="cell">'
        '<div class="sapcnqr-data-grid-list__cell-content">{v}</div></div>'
    )
    return (
        '<div class="sapcnqr-data-grid-list__row reports-grid__row" data-testid="data-row" role="row">'
        + cell.format(
            k=key,
            v=f"<div><div>{name}</div><small>No: {number} / ID: {key}</small></div>",
        )
        + cell.format(k=key, v=status)
        + cell.format(k=key, v=date)
        + cell.format(k=key, v=f"{date} - {date}")
        + cell.format(k=key, v=amount)
        + cell.format(k=key, v=amount)
        + cell.format(k=key, v="$0.00")
        + f'<div class="sapcnqr-data-grid-list__cell" data-row-key="{key}" role="cell">'
        '<div class="sapcnqr-data-grid-list__cell-content">'
        '<button data-nuiexp="exp-btn-reports-list-view-report" aria-label="View" '
        f'onclick="window.opened=\'{key}\'" type="button"></button></div></div></div>'
    )


HEADERS = [
    "Report Name",
    "Status",
    "Report Date",
    "Report Date Range",
    "Amount",
    "Requested",
    "Due Employee",
    "Actions",
]

PROCESSED_GRID = (
    '<div class="sapcnqr-data-grid-list reports-grid" role="table">'
    '<div class="sapcnqr-data-grid-list__row" role="row">'
    + "".join(
        f'<div class="sapcnqr-data-grid-list__cell sapcnqr-data-grid-list__cell--header" role="columnheader">'
        f'<button type="button">{h}</button></div>'
        for h in HEADERS
    )
    + '</div><div class="sapcnqr-data-grid-list__list" role="rowgroup">'
    + _grid_row(
        "KEY0002",
        "Synthetic Report 02/01 - 02/28",
        "NUM002",
        "Extracted for Payment",
        "02/01/2026",
        "$20.00",
    )
    + _grid_row(
        "KEY0001",
        "Synthetic Report 01/01 - 01/31",
        "NUM001",
        "Approved",
        "01/01/2026",
        "$10.00",
    )
    + "</div></div><script>window.opened=null</script>"
)

VIEW_DROPDOWN = """
<span id="reportsFilter-label">View:</span>
<div role="combobox" aria-haspopup="listbox" aria-expanded="false" tabindex="0"
     aria-labelledby="reportsFilter-label" onclick="document.getElementById('lb').hidden=false">
  <span id="current">Active Reports</span>
</div>
<ul id="lb" role="listbox" hidden>
  <li role="option">Active Reports</li>
  <li role="option">Sent for Payment (90 Days)</li>
  <li role="separator" aria-hidden="true"></li>
  <li role="option">Last 90 Days</li>
  <li role="option">This Year</li>
  <li role="option">Last Year</li>
  <li role="option">Date Range</li>
</ul>
<script>
  window.chosen = null;
  for (const o of document.querySelectorAll('[role=option]')) o.onclick = () => {
    window.chosen = o.textContent; document.getElementById('lb').hidden = true;
    document.getElementById('current').textContent = o.textContent;
  };
</script>
"""


class _PageTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.playwright = stack.enter_context(sync_playwright())
        self.browser = stack.enter_context(self.playwright.chromium.launch())
        self.page = self.browser.new_page()
        self.client = ConcurBrowserClient.__new__(ConcurBrowserClient)
        self.client._wait_for_report_view = Mock()


class TestProcessedReportGrid(_PageTest):
    def test_processed_report_rows_are_read_from_the_grid(self):
        """`report list --historical` returned [] while the grid showed reports."""
        self.page.set_content(PROCESSED_GRID)
        reports = self.client._read_report_grid(self.page)
        self.assertEqual(
            [
                {
                    "index": 0,
                    "name": "Synthetic Report 02/01 - 02/28",
                    "purpose": "",
                    "status": "Extracted for Payment",
                    "report_number": "NUM002",
                    "report_id": "KEY0002",
                    "report_date": "02/01/2026",
                    "date_range": "02/01/2026 - 02/01/2026",
                    "amount": "$20.00",
                },
                {
                    "index": 1,
                    "name": "Synthetic Report 01/01 - 01/31",
                    "purpose": "",
                    "status": "Approved",
                    "report_number": "NUM001",
                    "report_id": "KEY0001",
                    "report_date": "01/01/2026",
                    "date_range": "01/01/2026 - 01/01/2026",
                    "amount": "$10.00",
                },
            ],
            reports,
        )

    def test_named_processed_report_is_found_and_opened(self):
        """`report show NAME --view "Last Year"` said "No report cards visible"."""
        self.page.set_content(PROCESSED_GRID)
        entry = self.client._find_report_entry(
            self.page, "Synthetic Report 01/01 - 01/31"
        )
        self.assertIsNotNone(entry)
        self.client._open_report_entry(entry)
        self.assertEqual("KEY0001", self.page.evaluate("window.opened"))

    def test_open_by_name_accepts_a_grid_row(self):
        """The write paths' shared opener also ignored grid rows."""
        self.page.set_content(PROCESSED_GRID)
        self.client._open_report_by_name(
            self.page, "Synthetic Report 02/01 - 02/28", settle=False
        )
        self.assertEqual("KEY0002", self.page.evaluate("window.opened"))

    def test_draft_tiles_still_win_over_grid_rows(self):
        self.page.set_content(
            '<div class="report-tile" onclick="window.tile=true">Synthetic Report 02/01 - 02/28</div>'
            "<script>window.tile=false</script>" + PROCESSED_GRID
        )
        self.client._open_report_entry(
            self.client._find_report_entry(self.page, "Synthetic Report 02/01 - 02/28")
        )
        self.assertTrue(self.page.evaluate("window.tile"))
        self.assertIsNone(self.page.evaluate("window.opened"))


def _expense_row(date, etype, vendor, amount, receipt=None):
    def cell(name, content):
        attr = f' data-nuiexp="{name}"' if name else ""
        return (
            f'<div class="sapcnqr-data-grid-list__cell"{attr} role="cell">'
            f'<div class="sapcnqr-data-grid-list__cell-content">{content}</div></div>'
        )

    thumb = (
        f'<button data-nuiexp="receipt-thumbnail-button-{receipt}" '
        f'aria-label="View receipt {receipt}" type="button"><img alt=""></button>'
        if receipt
        else '<div data-nuiexp="empty-placeholder"></div>'
    )
    return (
        '<div class="sapcnqr-data-grid-list__row" data-testid="data-row" role="row">'
        + cell("alerts-comments-cell", "")
        + cell("date-cell", date)
        + cell("receipts-cell", f"<div>{thumb}</div>")
        + cell("", "")
        + cell("expense-type-cell", etype)
        + cell("vendor-details-cell", vendor)
        + cell("payment-type-cell", "Departmental Purchasing Card")
        + cell("approved-cell", amount)
        + "</div>"
    )


class TestProcessedExpenseRows(_PageTest):
    def test_fields_and_receipt_come_from_labelled_cells(self):
        """Processed reports' rows lack the "Select expense" prefix the text
        parser keys on, so `report show` returned vendor and type "Unknown"."""
        self.page.set_content(
            _expense_row(
                "11/15/2026",
                "Software (OIT use only)",
                "VENDOR A",
                "$210.00",
                "r-1.pdf",
            )
            + _expense_row("11/22/2026", "Software (OIT use only)", "VENDOR B", "$2.99")
        )
        rows = self.page.locator("[role=row]")
        self.assertEqual(
            {
                "date": "11/15/2026",
                "expense_type": "Software (OIT use only)",
                "vendor": "VENDOR A",
                "amount": "$210.00",
                "has_receipt": True,
                "attached_receipt": "r-1.pdf",
            },
            ConcurBrowserClient._read_expense_row_cells(rows.nth(0)),
        )
        second = ConcurBrowserClient._read_expense_row_cells(rows.nth(1))
        self.assertFalse(second["has_receipt"])
        self.assertEqual("", second["attached_receipt"])

    def test_unlabelled_markup_leaves_the_text_parser_in_charge(self):
        self.page.set_content('<div role="row">12/01/2026 Lunch $5.00</div>')
        self.assertEqual(
            {},
            ConcurBrowserClient._read_expense_row_cells(
                self.page.locator("[role=row]")
            ),
        )


class TestReportViewSelection(_PageTest):
    def test_view_is_matched_exactly_not_by_substring(self):
        """A case-insensitive exact label picks "Last Year" and never "This Year"."""
        self.page.set_content(VIEW_DROPDOWN)
        self.client._select_report_view(self.page, "last year")
        self.assertEqual("Last Year", self.page.evaluate("window.chosen"))

    def test_unknown_view_fails_fast_and_names_the_real_views(self):
        """'All Reports' waited 30 s on a locator, then failed without naming any views."""
        self.page.set_content(VIEW_DROPDOWN)
        started = time.monotonic()
        with self.assertRaises(ValueError) as ctx:
            self.client._select_report_view(self.page, "All Reports")
        self.assertLess(time.monotonic() - started, 10)
        message = str(ctx.exception)
        self.assertIn("'All Reports'", message)
        for view in (
            "Active Reports",
            "Sent for Payment (90 Days)",
            "Last 90 Days",
            "This Year",
            "Last Year",
        ):
            self.assertIn(view, message)
        self.assertIsNone(self.page.evaluate("window.chosen"))

    def test_native_select_is_validated_the_same_way(self):
        self.page.set_content(
            '<select id="report-view-select"><option>Active Reports</option><option>Last 90 Days</option></select>'
        )
        self.client._select_report_view(self.page, "Last 90 Days")
        self.assertEqual(
            "Last 90 Days", self.page.locator("#report-view-select").input_value()
        )
        with self.assertRaises(ValueError):
            self.client._select_report_view(self.page, "Last Year")

    def test_missing_view_control_is_an_error_not_the_default_view(self):
        """Without a View control the old code silently read the Active view instead."""
        self.page.set_content("<p>no dropdown here</p>")
        with self.assertRaises(RuntimeError):
            self.client._select_report_view(self.page, "Last Year")


if __name__ == "__main__":
    unittest.main()
