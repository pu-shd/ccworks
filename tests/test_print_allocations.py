"""Parsing of the Print/Share report text that `txn allocations` reads."""

import unittest

from ccworks.browser_client import ConcurBrowserClient


class TestPrintViewAllocations(unittest.TestCase):
    def test_program_segment_is_kept(self):
        """The print view shows dept-fund-program, but the parser kept only dept-fund.

        `txn allocations` then reported 12345-A0005 for an expense allocated to
        12345-A0005-FC121, and the docs blamed Concur for not displaying it.
        """
        text = (
            "Transaction Date Expense Type ... "
            "11/15/2026 Software (OIT use only)  Departmental Purchasing Card VENDOR A $210.00 "
            "Required by someone. Software used for research.     Allocations : 100% ($210.00) "
            "12345-A0005-FC121  Comment : Someone (12/01/2026): Required.  "
            "11/14/2026 Software (OIT use only)  Departmental Purchasing Card VENDOR B $5.32 "
            "Required by someone.     Allocations : 100% ($5.32) 12346-A0001  Comment : none"
        )
        allocations, _ = ConcurBrowserClient._parse_print_allocations(text)
        self.assertEqual(
            [
                ("11/15/2026", "$210.00", "12345-A0005-FC121"),
                ("11/14/2026", "$5.32", "12346-A0001"),
            ],
            [(a["date"], a["amount"], a["chartstring"]) for a in allocations],
        )


if __name__ == "__main__":
    unittest.main()
