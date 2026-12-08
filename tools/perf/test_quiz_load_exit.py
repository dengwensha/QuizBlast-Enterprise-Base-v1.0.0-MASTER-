"""CLI exit contract regression; no network or credentials required."""
import contextlib
import io
import unittest
from unittest.mock import patch
import quiz_load


class ExitContractTests(unittest.TestCase):
    def test_answer_delay_respects_server_preparation(self):
        for remaining in (0, 0.25, 1.8, 3.0):
            with self.subTest(remaining=remaining):
                self.assertAlmostEqual(quiz_load.answer_delay(
                    {"preparation_remaining": remaining}), remaining + 0.3)
        for invalid in (None, -1, True, "3", float("nan"), float("inf")):
            with self.subTest(invalid=invalid):
                with self.assertRaises(RuntimeError):
                    quiz_load.answer_delay({"preparation_remaining": invalid})
        with self.assertRaises(RuntimeError):
            quiz_load.answer_delay({})

    def test_exit_contract(self):
        args = ["quiz_load.py", "--origin", "http://localhost:5173",
                "--players", "1", "--questions", "1", "--isolated-test-confirmed",
                "--clocks-synchronized", "--clock-error-ms", "0"]
        for mode, failed, expected in [
            ("abort", False, 0), ("graceful", False, 2),
            ("abort", True, 1), ("graceful", True, 1),
        ]:
            async def fake_run(parsed):
                self.assertEqual(parsed.reconnect_mode, mode)
                if failed:
                    raise RuntimeError("injected failure")
            with self.subTest(mode=mode, failed=failed):
                with patch("sys.argv", args + ["--reconnect-mode", mode]), \
                     patch.object(quiz_load, "run", fake_run), \
                     contextlib.redirect_stdout(io.StringIO()), \
                     self.assertRaises(SystemExit) as result:
                    quiz_load.main()
                self.assertEqual(result.exception.code, expected)


if __name__ == "__main__":
    unittest.main()
