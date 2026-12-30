"""Render secure startup sequencing and monotonic deadline regressions."""
import subprocess
import unittest
from unittest.mock import Mock, patch

import start


class StartupDeadlineTests(unittest.TestCase):
    def child(self):
        return Mock(poll=Mock(return_value=None))

    def test_ready_direct_and_proxy_use_fixed_paths_and_shared_budget(self):
        for proxy in (False, True):
            with patch.object(start.time, "monotonic", side_effect=[58.0, 59.0]), \
                    patch.object(start.subprocess, "run", return_value=Mock(returncode=0)) as run:
                self.assertTrue(start.wait_ready([self.child()], 8000, proxy=proxy,
                                                 deadline=60.0, stopping=lambda: False))
                args, kwargs = run.call_args
                self.assertEqual("--proxy" in args[0], proxy)
                self.assertEqual(kwargs["timeout"], 2.0)

    def test_late_success_rejected(self):
        with patch.object(start.time, "monotonic", side_effect=[59.0, 60.01]), \
                patch.object(start.subprocess, "run", return_value=Mock(returncode=0)):
            with self.assertRaisesRegex(RuntimeError, "deadline exceeded"):
                start.wait_ready([self.child()], 8000, proxy=False,
                                 deadline=60.0, stopping=lambda: False)

    def test_timed_out_probe_rejected_at_deadline(self):
        with patch.object(start.time, "monotonic", side_effect=[59.0, 60.0]), \
                patch.object(start.subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 1)):
            with self.assertRaisesRegex(RuntimeError, "deadline exceeded"):
                start.wait_ready([self.child()], 8000, proxy=False,
                                 deadline=60.0, stopping=lambda: False)

    def test_exited_child_blocks_readiness(self):
        with patch.object(start.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "child exited"):
                start.wait_ready([Mock(poll=Mock(return_value=3))], 8000, proxy=False,
                                 deadline=60.0, stopping=lambda: False)
            run.assert_not_called()

    def test_shutdown_does_not_probe(self):
        with patch.object(start.subprocess, "run") as run:
            self.assertFalse(start.wait_ready([self.child()], 8000, proxy=False,
                                              deadline=60.0, stopping=lambda: True))
            run.assert_not_called()
