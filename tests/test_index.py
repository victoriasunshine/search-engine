"""Tests for Part A: building, merging and reading the index from disk.

Run from the repo root:
    python3 -m unittest tests.test_index -v

Each test builds a small fake collection in a temporary folder, so no real
data is needed and nothing in the repo is changed.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest

from indexer.build_index import build
from indexer.check_index import check
from search.query import IndexReader

WORDS = ["machine", "learning", "uci", "graph", "search", "engine", "zebra",
         "acm", "lopes", "café", "robot", "vision"] + ["w%d" % i for i in range(150)]


def make_corpus(folder):
    """Write 120 fake pages, plus one repeated URL and one empty page."""
    for page in range(120):
        words = [WORDS[(page * 7 + i * 13) % len(WORDS)] for i in range(40)]
        html = ("<html><head><title>%s</title></head><body><p>%s</p></body></html>"
                % (words[0], " ".join(words)))
        record = {"url": "https://ics.uci.edu/p%d#top" % page, "content": html,
                  "encoding": "utf-8"}
        with open(os.path.join(folder, "%d.json" % page), "w", encoding="utf-8") as f:
            json.dump(record, f)
    extra = {"repeat.json": ("https://ics.uci.edu/p0", "<html><body>repeat</body></html>"),
             "empty.json": ("https://ics.uci.edu/empty", "<html><body></body></html>")}
    for name, (url, html) in extra.items():
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            json.dump({"url": url, "content": html, "encoding": "utf-8"}, f)


def quiet(function, *args):
    """Run a function without printing its progress messages."""
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args)


def read(path):
    with open(path, "rb") as f:
        return f.read()


class IndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root = cls.temp.name
        cls.corpus = os.path.join(root, "corpus")
        cls.split = os.path.join(root, "split")    # built in many partial indexes
        cls.whole = os.path.join(root, "whole")    # built in one piece
        for folder in (cls.corpus, cls.split, cls.whole):
            os.makedirs(folder)
        make_corpus(cls.corpus)
        cls.stats = quiet(build, cls.corpus, cls.split, 500)
        quiet(build, cls.corpus, cls.whole, 10 ** 9)

    def test_at_least_three_partial_indexes(self):
        self.assertGreaterEqual(self.stats["partial_indexes"], 3)

    def test_merge_gives_same_index_as_one_piece(self):
        for name in ("postings.txt", "lexicon.tsv", "seek.json", "docs.tsv"):
            self.assertEqual(read(os.path.join(self.split, name)),
                             read(os.path.join(self.whole, name)), name)

    def test_repeated_and_empty_pages_skipped(self):
        self.assertEqual(self.stats["documents"], 120)
        self.assertEqual(self.stats["skipped_repeated_url"], 1)
        self.assertEqual(self.stats["skipped_empty"], 1)

    def test_partial_folder_removed(self):
        self.assertFalse(os.path.exists(os.path.join(self.split, "partials")))

    def test_reader_finds_every_word_exactly(self):
        reader = IndexReader(self.split)
        self.addCleanup(reader.close)
        with open(os.path.join(self.split, "postings.txt"), encoding="utf-8") as f:
            for line in f:
                term, postings = line.rstrip("\n").split("\t", 1)
                expected = {}
                for posting in postings.split(" "):
                    doc_id, tf, imp = posting.split(",")
                    expected[int(doc_id)] = (int(tf), int(imp))
                self.assertEqual(reader.get_postings(term), expected, term)

    def test_reader_missing_and_edge_words(self):
        reader = IndexReader(self.split)
        self.addCleanup(reader.close)
        for word in ["", "aaaa", "zzzzzz", "notaword"]:
            self.assertEqual(reader.get_postings(word), {}, repr(word))
        self.assertTrue(reader.get_postings("café"))           # accented word
        self.assertTrue(reader.get_postings("zebra"))
        self.assertEqual(reader.total_docs, 120)
        self.assertNotIn("#", "".join(reader.doc_urls.values()))

    def test_check_index_passes(self):
        self.assertTrue(quiet(check, self.split))


if __name__ == "__main__":
    unittest.main()
