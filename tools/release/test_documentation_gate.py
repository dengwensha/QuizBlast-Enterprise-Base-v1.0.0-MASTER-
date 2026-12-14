from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import patch

import documentation_gate as gate


MAIN = "a" * 40
ACTIVE = "b" * 40
TAG = "c" * 40
BRANCH = "feature/release"
RELEASE = "2026.12"
REFS = {
    "refs/heads/main": MAIN,
    f"refs/heads/{BRANCH}": ACTIVE,
    f"refs/tags/{RELEASE}": TAG,
    f"refs/tags/{RELEASE}^{{}}": MAIN,
}


class DocumentationGateTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        timestamp = (self.now - timedelta(minutes=5)).strftime(gate.TIME_FORMAT)
        self.report = "\n".join([
            "# QuizBlast",
            f"Üretim zamanı (UTC): {timestamp}",
            gate.REF_HEADING,
            "",
            *gate.reference_rows(REFS, BRANCH, RELEASE),
            "",
            gate.STATUS_HEADING,
            "- Uzak dal: 2",
            "- Açık PR: 1 (taslak: 0)",
            "- Açık issue: 2",
            "",
            gate.CI_HEADER,
            "| --- | --- | --- |",
            f"| {MAIN} | [#42](https://example.com/actions/runs/42) | success |",
            f"| {ACTIVE} | [#43](https://example.com/actions/runs/43) | success |",
            "",
            gate.MANUAL_HEADING,
            gate.DECISION_HEADER,
            "| --- | --- | --- | --- | --- |",
            *(f"| {topic} | PASS | Reviewer | 2026-12-14 | Test kaydı |"
              for topic in gate.REQUIRED_DECISIONS),
        ])

    @patch.object(gate, "command")
    def test_generates_status_and_counts_all_pages(self, run):
        refs = "".join(f"{sha}\t{ref}\n" for ref, sha in REFS.items())
        ci = json.dumps({"workflow_runs": [{
            "id": 42, "head_sha": ACTIVE, "html_url": "https://github.com/example/run/42",
            "conclusion": "success", "status": "completed",
        }]})
        run.side_effect = [
            refs,
            '[{"draft": false}]\n[{"draft": true}]',
            '[{"number": 1}, {"pull_request": {}}]\n[{"number": 3}]',
            '{"workflow_runs":[]}',
            ci,
            refs,
        ]
        report = gate.generate(BRANCH, RELEASE)
        self.assertIn("- Uzak dal: 2", report)
        self.assertIn("- Açık PR: 2 (taslak: 1)", report)
        self.assertIn("- Açık issue: 2", report)
        self.assertIn(f"{TAG} | {MAIN}", report)
        self.assertIn(f"{ACTIVE} | [#42]", report)
        self.assertIn(gate.UNKNOWN, report)
        with patch.object(gate, "remote_refs", return_value=REFS):
            self.assertEqual(
                gate.verify(report, BRANCH, RELEASE, datetime.now(timezone.utc)), 2,
            )

    @patch.object(gate, "remote_refs", return_value=REFS)
    def test_passes_fresh_and_marks_unknown_evidence_conditional(self, _):
        self.assertEqual(gate.verify(self.report, BRANCH, RELEASE, self.now), 0)
        self.assertEqual(
            gate.verify(self.report.replace("PASS", gate.UNKNOWN), BRANCH, RELEASE, self.now), 2,
        )

    @patch.object(gate, "remote_refs", return_value=REFS)
    def test_blocks_empty_or_incomplete_required_sections(self, _):
        lines = self.report.splitlines()
        for report in (
            "\n".join(lines[:lines.index(gate.STATUS_HEADING) + 1] + [gate.MANUAL_HEADING]),
            "\n".join(lines[:lines.index(gate.MANUAL_HEADING) + 1]),
            self.report.rsplit("\n", 1)[0],
            self.report.replace("- Açık issue: 2", ""),
            self.report.replace(f"| {ACTIVE} |", f"| {MAIN} |"),
            self.report.replace(" | Reviewer |", " | — |"),
        ):
            with self.subTest(report=report), self.assertRaises(ValueError):
                gate.verify(report, BRANCH, RELEASE, self.now)

    @patch.object(gate, "remote_refs", return_value=REFS)
    def test_blocks_stale_and_future_reports(self, _):
        for now in (self.now + timedelta(days=1), self.now - timedelta(hours=1)):
            with self.subTest(now=now), self.assertRaisesRegex(ValueError, "son 24 saat"):
                gate.verify(self.report, BRANCH, RELEASE, now)

    def test_blocks_changes_in_main_active_branch_or_tag(self):
        for ref in REFS:
            with self.subTest(ref=ref), patch.object(
                gate, "remote_refs", return_value={**REFS, ref: "d" * 40},
            ), self.assertRaisesRegex(ValueError, "eşleşmiyor"):
                gate.verify(self.report, BRANCH, RELEASE, self.now)

    @patch.object(gate, "command", return_value=f"{MAIN}\trefs/heads/main\n")
    def test_blocks_missing_remote_ref(self, _):
        with self.assertRaisesRegex(ValueError, "referans bulunamadı"):
            gate.remote_refs(BRANCH, RELEASE)
