"""Part D regression tests use synthetic data explicitly."""

import contextlib
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from eval.compare import compare_runs, load_judgments
from eval.run_queries import load_queries
from search.search import connect_backend, main, run_console
from tools.package_submission import build_archive


def query_row(urls, time=10):
    return {
        "id": "Q01", "text": "test query",
        "first": {"urls": urls, "elapsed_ms": time},
        "repeated_median_ms": time, "repeated_max_ms": time,
        "stable_urls": True,
    }


class ComparisonTests(unittest.TestCase):
    def test_detects_planted_relevance_and_latency_regressions(self):
        before = {"queries": [query_row(["https://a", "https://b"])]}
        after = {"queries": [query_row(["https://b"], time=350)]}
        report = compare_runs(before, after, {("Q01", "https://a"): 2, ("Q01", "https://b"): 0})
        row = report["queries"][0]
        self.assertTrue({"over_time_limit", "relevant_top5_dropped", "precision_decrease",
                         "top1_relevance_decrease"}.issubset(row["flags"]))
        self.assertEqual(row["relevant_rank_changes"]["https://a"]["after"], None)

    def test_unjudged_results_are_unknown(self):
        before = {"queries": [query_row(["https://a"])]}
        row = compare_runs(before, copy.deepcopy(before), {})["queries"][0]
        self.assertIsNone(row["precision5_before"])
        self.assertIn("relevance_unjudged", row["flags"])

    def test_new_zero_results_and_changed_query_are_detected(self):
        before = {"queries": [query_row(["https://a"])]}
        after = {"queries": [query_row([])]}
        self.assertIn("new_zero_results", compare_runs(before, after, {})["queries"][0]["flags"])
        after["queries"][0]["text"] = "different query"
        with self.assertRaises(ValueError):
            compare_runs(before, after, {})

    def test_conflicting_judgments_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "judgments.csv"
            path.write_text("query_id,url,grade\nQ01,https://a,0\nQ01,https://a,2\n")
            with self.assertRaises(ValueError):
                load_judgments(path)


class HarnessTests(unittest.TestCase):
    def test_worker_runs_real_subprocesses_and_preserves_run_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            (project / "search").mkdir(parents=True)
            (project / "search/__init__.py").write_text("")
            (project / "search/search.py").write_text(
                "def connect_backend(index):\n"
                "    count = 0\n"
                "    def find_urls(query, limit):\n"
                "        nonlocal count\n"
                "        count += 1\n"
                "        return ['https://example.org/' + str(count)]\n"
                "    return find_urls, lambda: None\n"
            )
            index = root / "index"
            index.mkdir()
            (index / "meta.json").write_text('{"documents": 1}')
            queries = root / "queries.tsv"
            queries.write_text("id\tset\ttext\ttype\tnote\nQ01\tD\tfirst\tpending\ttoy\n"
                               "Q02\tD\tsecond\tpending\ttoy\n")
            script = Path(__file__).resolve().parents[1] / "eval/run_queries.py"
            command = [sys.executable, str(script), "--project", str(project),
                       "--index", str(index), "--queries", str(queries),
                       "--output-dir", str(root / "runs"), "--repeats", "2"]
            for _ in range(2):
                subprocess.run(command, check=True, capture_output=True, text=True)
            runs = list((root / "runs").glob("*.json"))
            self.assertEqual(len(runs), 2)
            run = json.loads(runs[0].read_text())
            for row in run["queries"]:
                self.assertEqual(row["first"]["urls"], ["https://example.org/1"])
                self.assertEqual(len(row["repeated"]), 2)
                self.assertFalse(row["stable_urls"])
                self.assertGreaterEqual(row["startup_ms"], 0)

    def test_duplicate_query_ids_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queries.tsv"
            path.write_text("id\ttext\nQ01\tone\nQ01\ttwo\n")
            with self.assertRaises(ValueError):
                load_queries(path)


class ConsoleReliabilityTests(unittest.TestCase):
    def test_missing_index_has_a_rebuild_message(self):
        backend = SimpleNamespace(IndexReader=lambda path: None, search=lambda *args: [])
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(sys.modules, {"search.query": backend}):
                with self.assertRaisesRegex(FileNotFoundError, "Build the index"):
                    connect_backend(Path(directory) / "missing")

    def test_old_two_column_docs_file_has_a_rebuild_message(self):
        backend = SimpleNamespace(IndexReader=lambda path: None, search=lambda *args: [])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "docs.tsv").write_text("0\thttps://example.org\n")
            with patch.dict(sys.modules, {"search.query": backend}):
                with self.assertRaisesRegex(ValueError, "rebuild"):
                    connect_backend(path)

    def test_unicode_symbols_long_query_and_mixed_case_quit(self):
        calls = []
        source = io.StringIO("   \n!!!\n日本語\n" + "word " * 5000 + "\n:QuIt\n")
        def find_urls(query, limit):
            calls.append(query)
            return []
        run_console(find_urls, source, io.StringIO())
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[:2], ["!!!", "日本語"])

    def test_eof_closes_reader(self):
        closed = []
        with patch("search.search.connect_backend", return_value=(lambda q, k: [], lambda: closed.append(True))):
            with patch("sys.stdin", io.StringIO("")), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["index/dev"]), 0)
        self.assertEqual(closed, [True])

    def test_ctrl_c_closes_reader(self):
        closed = []
        def interrupt(query, limit):
            raise KeyboardInterrupt
        with patch("search.search.connect_backend", return_value=(interrupt, lambda: closed.append(True))):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["index/dev", "--query", "test"]), 130)
        self.assertEqual(closed, [True])

    def test_output_failure_closes_reader(self):
        closed = []
        with tempfile.TemporaryDirectory() as directory:
            with patch("search.search.connect_backend", return_value=(lambda q, k: [], lambda: closed.append(True))):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    code = main(["index/dev", "--query", "test", "--results-json", directory])
        self.assertEqual(code, 1)
        self.assertEqual(closed, [True])


class PackageTests(unittest.TestCase):
    def test_package_contains_code_and_fixtures_and_excludes_generated_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            from tools.package_submission import REQUIRED
            for name in REQUIRED:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("")
            for name in ("index/dev/postings.txt", "search/__pycache__/search.pyc",
                         "eval/runs/baseline.json", ".git/config",
                         "tests/fixtures/toy/a.json", "tools/helper.py"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}")
            target = root / "submission.zip"
            names = build_archive(root, target)
            self.assertIn("tests/fixtures/toy/a.json", names)
            self.assertIn("tools/helper.py", names)
            self.assertFalse(any("postings" in name or "__pycache__" in name or ".git" in name
                                 or "/runs/" in name for name in names))
            with ZipFile(target) as archive:
                self.assertIsNone(archive.testzip())


if __name__ == "__main__":
    unittest.main()
