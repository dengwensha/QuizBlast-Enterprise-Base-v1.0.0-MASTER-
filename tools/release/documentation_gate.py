"""Generate and verify the weekly QuizBlast release status."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys


VERSION = "1.1"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
UNKNOWN = "Doğrulanamadı"
REF_HEADING = "## Git referansları"
STATUS_HEADING = "## GitHub durumu"
MANUAL_HEADING = "## Kararlar ve saha kanıtları"
TEMPLATE = Path(__file__).resolve().parents[2] / "docs/releases/weekly-report-template.md"
CI_HEADER = "| Commit SHA | GitHub Actions koşusu | Sonuç |"
DECISION_HEADER = "| Konu | Karar veya durum | Onaylayan | Tarih | Kanıt |"
REQUIRED_DECISIONS = (
    "Sürüm kararı, risk, kapsam ve öncelik",
    "Fiziksel test",
    "Arşiv ve dal silme onayı",
    "Render deployment SHA ve imaj digest’i",
)


def command(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True).stdout


def remote_refs(branch, tag):
    refs = dict(
        (ref, sha)
        for sha, ref in (
            line.split("\t", 1)
            for line in command("git", "ls-remote", "--heads", "--tags", "origin").splitlines()
        )
    )
    for ref in ("refs/heads/main", f"refs/heads/{branch}", f"refs/tags/{tag}"):
        if ref not in refs:
            raise ValueError(f"origin üzerinde referans bulunamadı — {ref}")
    return refs


def reference_rows(refs, branch, tag):
    main = "refs/heads/main"
    active = f"refs/heads/{branch}"
    release = f"refs/tags/{tag}"
    return [
        "| Rol | Git referansı | Referans SHA | Commit SHA |",
        "| --- | --- | --- | --- |",
        f"| Ana dal | {main} | {refs[main]} | {refs[main]} |",
        f"| Aktif dal | {active} | {refs[active]} | {refs[active]} |",
        f"| Sürüm etiketi | {release} | {refs[release]} | {refs.get(release + '^{}', refs[release])} |",
    ]


def github_records(path):
    response = command("gh", "api", "--paginate", "repos/{owner}/{repo}/" + path)
    # gh prints one JSON document per page. Decode each without relying on
    # line breaks, which may differ between CLI versions.
    decoder = json.JSONDecoder()
    while response.strip():
        page, end = decoder.raw_decode(response.lstrip())
        response = response.lstrip()[end:]
        yield from page


def ci_rows(commits):
    rows = [
        CI_HEADER,
        "| --- | --- | --- |",
    ]
    for sha in dict.fromkeys(commits):
        payload = json.loads(command(
            "gh", "api", "repos/{owner}/{repo}/actions/runs",
            "--method", "GET", "-f", f"head_sha={sha}", "-f", "per_page=20",
        ))
        runs = payload["workflow_runs"]
        if not runs:
            rows.append(f"| {sha} | — | {UNKNOWN} |")
        for run in runs:
            if run["head_sha"] != sha:
                raise ValueError(f"GitHub Actions beklenmeyen bir SHA döndürdü — {sha}")
            result = run["conclusion"] or run["status"]
            rows.append(f"| {sha} | [#{run['id']}]({run['html_url']}) | {result} |")
    return rows


def generate(branch, tag):
    refs = remote_refs(branch, tag)
    release = f"refs/tags/{tag}"
    commits = (refs["refs/heads/main"], refs[f"refs/heads/{branch}"],
               refs.get(release + "^{}", refs[release]))
    pulls = list(github_records("pulls?state=open&per_page=100"))
    issue_count = sum("pull_request" not in item for item in
                      github_records("issues?state=open&per_page=100"))
    branch_count = sum(ref.startswith("refs/heads/") for ref in refs)
    draft_count = sum(pr["draft"] for pr in pulls)
    ci = ci_rows(commits)

    if reference_rows(remote_refs(branch, tag), branch, tag) != reference_rows(refs, branch, tag):
        raise ValueError("Rapor hazırlanırken origin referansları değişti. Raporu yeniden üretin.")
    timestamp = datetime.now(timezone.utc).strftime(TIME_FORMAT)
    return "\n".join([
        "# QuizBlast haftalık sürüm raporu",
        "",
        f"Üretim zamanı (UTC): {timestamp}",
        f"Betik sürümü: {VERSION}",
        "",
        REF_HEADING,
        "",
        *reference_rows(refs, branch, tag),
        "",
        STATUS_HEADING,
        "",
        f"- Uzak dal: {branch_count}",
        f"- Açık PR: {len(pulls)} (taslak: {draft_count})",
        f"- Açık issue: {issue_count}",
        "",
        *ci,
        "",
        TEMPLATE.read_text(encoding="utf-8").strip(),
        "",
    ])


def table_rows(lines, header, width):
    if lines.count(header) != 1:
        raise ValueError(f"Zorunlu rapor tablosu eksik veya yinelenmiş — {header}")
    rows = []
    start = lines.index(header) + 2
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]]
        if not line.endswith("|") or len(cells) != width or not all(cells):
            raise ValueError(f"Eksik veya hatalı rapor satırı — {header}")
        rows.append(cells)
    return rows


def verify_status(lines, commits):
    for label, value in (
        ("Uzak dal", r"\d+"),
        ("Açık PR", r"\d+ \(taslak: \d+\)"),
        ("Açık issue", r"\d+"),
    ):
        matching = [line for line in lines if line.startswith(f"- {label}:")]
        if len(matching) != 1 or not re.fullmatch(f"- {label}: {value}", matching[0]):
            raise ValueError(f"GitHub durum kaydı eksik veya hatalı — {label}")
    rows = table_rows(lines, CI_HEADER, 3)
    if {sha for sha, _, _ in rows} != commits:
        raise ValueError("GitHub Actions kayıtları raporlanan commit SHA’larını kapsamıyor.")
    for _, run, result in rows:
        if result.casefold() == UNKNOWN.casefold():
            continue
        if run == "—" or result == "—":
            raise ValueError("GitHub Actions koşusu veya sonucu eksik.")


def verify_decisions(lines):
    rows = table_rows(lines, DECISION_HEADER, 5)
    for topic in REQUIRED_DECISIONS:
        matching = [row[1:] for row in rows if row[0] == topic]
        if len(matching) != 1:
            raise ValueError(f"Karar kaydı eksik veya yinelenmiş — {topic}")
        decision, approver, date, evidence = matching[0]
        if decision.casefold() == UNKNOWN.casefold():
            continue
        if any(value == "—" for value in (decision, approver, date, evidence)):
            raise ValueError(f"Karar kaydının zorunlu alanları eksik — {topic}")


def verify(report, branch, tag, now):
    lines = report.splitlines()
    timestamps = [line.removeprefix("Üretim zamanı (UTC): ") for line in lines
                  if line.startswith("Üretim zamanı (UTC): ")]
    if len(timestamps) != 1:
        raise ValueError("Raporda tek bir UTC üretim zamanı bulunmalı.")
    generated = datetime.strptime(timestamps[0], TIME_FORMAT).replace(tzinfo=timezone.utc)
    if not timedelta(0) <= now - generated <= timedelta(hours=24):
        raise ValueError("Raporun üretim zamanı son 24 saat içinde olmalı.")

    if any(lines.count(heading) != 1 for heading in (REF_HEADING, STATUS_HEADING, MANUAL_HEADING)):
        raise ValueError("Raporda Git referansları, GitHub durumu ve karar bölümü bulunmalı.")
    begin, status, manual = (lines.index(heading)
                             for heading in (REF_HEADING, STATUS_HEADING, MANUAL_HEADING))
    refs = remote_refs(branch, tag)
    expected = reference_rows(refs, branch, tag)
    if not begin < status < manual or lines[begin + 1:status] != ["", *expected, ""]:
        raise ValueError("Rapordaki Git referansları güncel origin SHA’larıyla eşleşmiyor.")
    release = f"refs/tags/{tag}"
    verify_status(lines[status + 1:manual], {
        refs["refs/heads/main"], refs[f"refs/heads/{branch}"], refs.get(release + "^{}", refs[release]),
    })
    verify_decisions(lines[manual + 1:])
    return 2 if re.search(UNKNOWN, report, re.IGNORECASE) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="action", required=True)
    for name in ("generate", "verify"):
        subcommand = subcommands.add_parser(name)
        subcommand.add_argument("--branch", required=True, help="Active branch on origin")
        subcommand.add_argument("--tag", required=True, help="Release tag on origin")
        if name == "verify":
            subcommand.add_argument("report", type=Path)
    args = parser.parse_args()

    try:
        if args.action == "generate":
            print(generate(args.branch, args.tag), end="")
            return 0
        result = verify(args.report.read_text(encoding="utf-8"), args.branch, args.tag,
                        datetime.now(timezone.utc))
        print("CONDITIONAL — doğrulanamayan kayıt var." if result else "PASS — Documentation Gate")
        return result
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as error:
        detail = (error.stderr or "").strip() if isinstance(error, subprocess.CalledProcessError) else ""
        print(f"BLOCKED — {detail or error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
