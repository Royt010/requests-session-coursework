import contextlib
import csv
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from analyze import main


class AnalyzeIntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.out = self.root / "output"
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.edit("requests/sessions.py", "version = 0\n")
        self.commit("Baseline")
        self.git("tag", "base")

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args],
            check=True, capture_output=True, text=True,
        ).stdout.strip()

    def edit(self, relative, content):
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "-qm", subject)
        return self.git("rev-parse", "HEAD")

    def run_cli(self, start="base", end="HEAD", repo=None):
        with contextlib.redirect_stdout(io.StringIO()):
            main([
                "--repo", str(repo or self.repo), "--start", start, "--end", end,
                "--out", str(self.out),
            ])

    def csv_rows(self, name):
        with (self.out / name).open(encoding="utf-8", newline="") as file:
            return list(csv.DictReader(file))

    def test_counts_moves_tests_and_side_branch_once(self):
        self.git("switch", "-qc", "feature")
        self.edit("requests/sessions.py", "version = 1\n")
        self.edit("tests/test_name with spaces.py", "pass\n")
        self.edit("tests/test_会话.py", "pass\n")
        feature = self.commit("Add behavior | case")
        self.git("switch", "-q", "main")
        self.edit("README.md", "docs\n")
        self.commit("Update docs")
        self.git("merge", "--no-ff", "-qm", "Merge feature", "feature")
        (self.repo / "src/requests").mkdir(parents=True)
        self.git("mv", "requests/sessions.py", "src/requests/sessions.py")
        moved = self.commit("Move source")
        self.edit("src/requests/sessions.py", "version = 2\n")
        edited = self.commit("Modify moved file")

        self.run_cli()
        rows = self.csv_rows("commits.csv")
        self.assertEqual([row["sha"] for row in rows], [feature, moved, edited])
        self.assertEqual([row["session_kind"] for row in rows],
                         ["file_change", "path_move_only", "file_change"])
        self.assertEqual(rows[0]["test_path_count"], "2")
        self.assertIn("tests/test_会话.py", rows[0]["test_paths"])
        self.assertEqual(rows[0]["subject"], "Add behavior | case")
        self.assertEqual(rows[1]["session_paths"],
                         "requests/sessions.py | src/requests/sessions.py")
        summary = json.loads((self.out / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(
            {key: summary[key] for key in (
                "all_non_merge", "session_commits", "file_changes", "path_moves",
                "with_tests", "file_changes_with_tests",
            )},
            {
                "all_non_merge": 4, "session_commits": 3, "file_changes": 2,
                "path_moves": 1, "with_tests": 1, "file_changes_with_tests": 1,
            },
        )
        annual = self.csv_rows("annual.csv")
        self.assertEqual(len(annual), 1)
        self.assertEqual(annual[0]["session_commits"], "3")
        self.assertEqual(annual[0]["with_tests"], "1")

    def test_move_with_changes_counts_as_file_change(self):
        self.edit("src/requests/sessions.py", "version = 1\n")
        (self.repo / "requests/sessions.py").unlink()
        self.edit("test/test_session.py", "pass\n")
        self.commit("Move and edit")
        self.run_cli()
        row, = self.csv_rows("commits.csv")
        self.assertEqual(row["session_kind"], "file_change")
        self.assertEqual(row["test_paths"], "test/test_session.py")

    def test_empty_range_retains_headers(self):
        self.run_cli(end="base")
        self.assertEqual(self.csv_rows("commits.csv"), [])
        self.assertEqual(self.csv_rows("annual.csv"), [])
        self.assertIn("sha,author_date", (self.out / "commits.csv").read_text())

    def test_git_failure_exits_without_results(self):
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as error:
                self.run_cli(end="unknown-tag")
        self.assertEqual(error.exception.code, 1)
        self.assertIn("Git error", stderr.getvalue())
        self.assertFalse(self.out.exists())

    def test_reversed_range_is_rejected(self):
        self.edit("README.md", "docs\n")
        self.commit("Update docs")
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit):
                self.run_cli(start="HEAD", end="base")
        self.assertIn("ancestor", stderr.getvalue())

    def test_shallow_clone_is_rejected(self):
        shallow = self.root / "shallow"
        self.git("clone", "--depth=1", self.repo.as_uri(), str(shallow))
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit):
                self.run_cli(repo=shallow)
        self.assertIn("complete Git history", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
