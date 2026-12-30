"""Measure changes to Requests' Session module across a range of Git commits."""

import argparse
import csv
import json
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path

SESSION_PATHS = ("requests/sessions.py", "src/requests/sessions.py")
TEST_PREFIXES = ("tests/", "test/")
TEST_ROOTS = {"test_requests.py", "conftest.py"}


def git(repo, *args, allowed_codes=(0,)):
    """Run Git without a shell and retain byte-delimited output."""
    result = subprocess.run(
        ["git", "-C", str(repo), "--no-pager", *args],
        capture_output=True,
        check=False,
    )
    if result.returncode not in allowed_codes:
        raise subprocess.CalledProcessError(
            result.returncode, result.args, result.stdout, result.stderr
        )
    return result


def nul_records(raw, width):
    fields = raw.removesuffix(b"\0").split(b"\0") if raw else []
    if len(fields) % width:
        raise ValueError("Git output contains an incomplete record")
    return zip(*(iter(fields),) * width)


def changes_for(repo, commit):
    raw = git(
        repo, "diff-tree", "--root", "--no-commit-id", "-r",
        "--no-renames", "--raw", "--no-abbrev", "-z", commit,
    ).stdout
    return {
        path.decode("utf-8", errors="surrogateescape"):
            tuple(meta.removeprefix(b":").split())
        for meta, path in nul_records(raw, 2)
    }


def classify_session(changes):
    if not any(path in changes for path in SESSION_PATHS):
        return ""
    old_path, new_path = SESSION_PATHS
    old = changes.get(old_path)
    new = changes.get(new_path)
    if old and new and old[-1] == b"D" and new[-1] == b"A":
        if (old[0], old[2]) == (new[1], new[3]):
            return "path_move_only"
    return "file_change"


def is_test_path(path):
    return path.startswith(TEST_PREFIXES) or path in TEST_ROOTS


def analyze(repo, start, end):
    if git(repo, "rev-parse", "--is-shallow-repository").stdout.strip() == b"true":
        raise ValueError("A complete Git history is required. Fetch the missing history first.")
    start_sha, end_sha = [
        git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
        .stdout.decode("ascii").strip()
        for ref in (start, end)
    ]
    ancestor = git(repo, "merge-base", "--is-ancestor", start_sha, end_sha, allowed_codes=(0, 1))
    if ancestor.returncode:
        raise ValueError("The start ref must be an ancestor of the end ref.")

    raw_log = git(
        repo, "log", "--no-merges", "--topo-order", "--reverse", "-z",
        "--encoding=UTF-8", "--format=%H%x00%aI%x00%s", f"{start_sha}..{end_sha}", "--",
    ).stdout
    rows = []
    counts = Counter()
    for commit, author_date, subject in nul_records(raw_log, 3):
        sha = commit.decode("ascii")
        date = datetime.fromisoformat(author_date.decode("ascii"))
        changes = changes_for(repo, sha)
        kind = classify_session(changes)
        counts["all_non_merge"] += 1
        if not kind:
            continue
        test_paths = sorted(path for path in changes if is_test_path(path))
        counts[kind] += 1
        counts["with_tests"] += bool(test_paths)
        counts["file_changes_with_tests"] += kind == "file_change" and bool(test_paths)
        rows.append({
            "sha": sha,
            "author_date": date.isoformat(),
            "year": date.year,
            "subject": subject.decode("utf-8", errors="replace"),
            "session_kind": kind,
            "session_paths": " | ".join(path for path in SESSION_PATHS if path in changes),
            "test_path_count": len(test_paths),
            "test_paths": " | ".join(test_paths),
        })
    return rows, {
        "start_ref": start, "end_ref": end, "start_sha": start_sha, "end_sha": end_sha,
        "all_non_merge": counts["all_non_merge"], "session_commits": len(rows),
        "file_changes": counts["file_change"], "path_moves": counts["path_move_only"],
        "with_tests": counts["with_tests"],
        "file_changes_with_tests": counts["file_changes_with_tests"],
    }


def write_results(output, rows, summary):
    output.mkdir(parents=True, exist_ok=True)
    years = sorted({row["year"] for row in rows})
    annual = []
    if years:
        for year in range(years[0], years[-1] + 1):
            current = [row for row in rows if row["year"] == year]
            annual.append({
                "year": year,
                "session_commits": len(current),
                "with_tests": sum(row["test_path_count"] > 0 for row in current),
                "path_moves": sum(row["session_kind"] == "path_move_only" for row in current),
            })
    for filename, fields, records in (
        ("commits.csv", (
            "sha", "author_date", "year", "subject", "session_kind",
            "session_paths", "test_path_count", "test_paths",
        ), rows),
        ("annual.csv", ("year", "session_commits", "with_tests", "path_moves"), annual),
    ):
        with (output / filename).open("w", encoding="utf-8", errors="backslashreplace", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(records)
    (output / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path, help="path to a local Git repository")
    parser.add_argument("--start", required=True, help="excluded starting tag or commit")
    parser.add_argument("--end", required=True, help="included ending tag or commit")
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args(argv)
    try:
        rows, summary = analyze(args.repo, args.start, args.end)
        write_results(args.out, rows, summary)
    except subprocess.CalledProcessError as error:
        message = error.stderr.decode("utf-8", errors="replace").strip()
        parser.exit(1, f"Git error: {message or error}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Analysis error: {error}\n")
    print(f"{summary['session_commits']} Session commits written to {args.out}")


if __name__ == "__main__":
    main()
