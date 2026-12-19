"""IM-112 (#18). Require a complete, successful rehearsal without forwarding guest logs."""
from contextlib import redirect_stdout
from io import StringIO
import unittest

from check_relay_report import EXPECTED, report


class RelayReportTests(unittest.TestCase):
    def test_only_known_lines_are_printed(self):
        with redirect_stdout(StringIO()) as output:
            report("0", b"container progress\r\n" + b"\r\n".join(EXPECTED) + b"\nother noise\xff")
        self.assertEqual(output.getvalue().encode(), b"\n".join(EXPECTED) + b"\n")

    def test_rejects_incomplete_reordered_or_untrusted_output(self):
        for status, lines in (
            ("1", EXPECTED), ("0", EXPECTED[:-1]), ("0", EXPECTED[1:]), ("0", EXPECTED[::-1]),
            ("0", (EXPECTED[-1],) * len(EXPECTED)), ("0", EXPECTED + (b"PASS private-123!",)),
            ("0", EXPECTED + (b"FAIL private",)),
        ):
            with self.subTest(status=status, lines=lines), redirect_stdout(StringIO()) as output:
                with self.assertRaisesRegex(SystemExit, "^Incomplete or unexpected relay result[.]$"):
                    report(status, b"\n".join(lines))
                self.assertEqual(output.getvalue(), "")

    def test_one_cycle_cannot_stand_in_for_two(self):
        # The old runner ended with a clean queue after just eight simulated calls.
        single = EXPECTED[:6] + EXPECTED[-1:]
        with self.assertRaisesRegex(SystemExit, "^Incomplete or unexpected relay result[.]$"):
            report("0", b"\n".join(single))
        for stage in ("Edge storage", "sender shutdown", "Pages restart"):
            with self.assertRaisesRegex(SystemExit, "^Relay failed at " + stage + "[.]$"):
                report("1", ("FAIL " + stage + "\nprivate details").encode("ascii"))

    def test_known_failure_stage_without_raw_details(self):
        with self.assertRaisesRegex(SystemExit, "^Relay failed at Reader[.]$"):
            report("1", b"FAIL Reader\nprivate details")
