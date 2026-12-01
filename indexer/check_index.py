"""Check that a finished index on disk is correct (Milestone 3, Part A).

Run from the repo root after building:
    python3 -m indexer.check_index index/dev

It reads the files one line at a time (never the whole postings file), and checks:
    1. all five index files exist
    2. meta.json says at least 3 partial indexes were merged
    3. lexicon.tsv is in sorted order with no repeated words
    4. every lexicon line points at the right line in postings.txt
       (right word, right byte offset, right length, right page count)
    5. each postings list has page numbers in increasing order, none too big
    6. seek.json points at the right lexicon lines
    7. docs.tsv has page numbers 0, 1, 2, ... with no repeated URLs or #fragments
    8. IndexReader finds sample words, and a made-up word returns nothing
"""

import json
import os
import sys
import time

from search.query import IndexReader

FILES = ["postings.txt", "lexicon.tsv", "seek.json", "docs.tsv", "meta.json"]


def check(index_dir):
    problems = []          # every problem found gets added here

    def problem(message):
        problems.append(message)
        if len(problems) <= 20:
            print("  PROBLEM:", message)

    #All files exist
    missing = [f for f in FILES if not os.path.exists(os.path.join(index_dir, f))]
    if missing:
        print("Missing files:", ", ".join(missing))
        return False

    with open(os.path.join(index_dir, "meta.json")) as f:
        meta = json.load(f)
    total_docs = meta["documents"]

    if meta.get("partial_indexes", 0) < 3:
        problem("only %s partial indexes (need at least 3)" % meta.get("partial_indexes"))


    print("Checking lexicon.tsv against postings.txt ...")
    terms_checked = 0
    previous_term = None
    sample_terms = []                      # a few words to look up with IndexReader later
    lexicon_positions = []                 # byte position of every 64th lexicon line
    with open(os.path.join(index_dir, "lexicon.tsv"), "rb") as lexicon, \
            open(os.path.join(index_dir, "postings.txt"), "rb") as postings:
        postings_position = 0
        while True:
            lexicon_position = lexicon.tell()
            lex_line = lexicon.readline()
            post_line = postings.readline()
            if not lex_line or not post_line:
                if lex_line or post_line:
                    problem("lexicon.tsv and postings.txt have a different number of lines")
                break

            term, doc_freq, offset, length = lex_line.decode("utf-8").rstrip("\n").split("\t")
            doc_freq, offset, length = int(doc_freq), int(offset), int(length)

            if terms_checked % 64 == 0:
                lexicon_positions.append([term, lexicon_position])
            if terms_checked % 1000 == 0:
                sample_terms.append((term, doc_freq))

            # 3. Sorted, no repeats
            if previous_term is not None and term <= previous_term:
                problem("lexicon not sorted: %r comes after %r" % (term, previous_term))
            previous_term = term

            #Points at the right place in postings.txt
            if offset != postings_position:
                problem("%r: offset %d but its line starts at %d" % (term, offset, postings_position))
            if length != len(post_line):
                problem("%r: length %d but its line is %d bytes" % (term, length, len(post_line)))
            post_term, post_list = post_line.decode("utf-8").rstrip("\n").split("\t", 1)
            if post_term != term:
                problem("lexicon word %r but postings line is for %r" % (term, post_term))

            # 5. Page numbers increase and are in range; page count matches
            doc_ids = [int(p.split(",")[0]) for p in post_list.split(" ")]
            if len(doc_ids) != doc_freq:
                problem("%r: lexicon says %d pages, postings has %d" % (term, doc_freq, len(doc_ids)))
            if any(b <= a for a, b in zip(doc_ids, doc_ids[1:])):
                problem("%r: page numbers not in increasing order" % term)
            if doc_ids[-1] >= total_docs or doc_ids[0] < 0:
                problem("%r: page number out of range" % term)

            postings_position += len(post_line)
            terms_checked += 1
            if terms_checked % 200_000 == 0:
                print("  %d words checked" % terms_checked)

    if terms_checked != meta.get("unique_tokens"):
        problem("meta.json says %s words, lexicon has %d" % (meta.get("unique_tokens"), terms_checked))

    #seek.json matches every 64th lexicon line
    with open(os.path.join(index_dir, "seek.json"), encoding="utf-8") as f:
        seek = json.load(f)
    if seek != lexicon_positions:
        problem("seek.json does not match lexicon.tsv")

    # docs.tsv
    print("Checking docs.tsv ...")
    seen_urls = set()
    expected_id = 0
    with open(os.path.join(index_dir, "docs.tsv"), encoding="utf-8") as f:
        for line in f:
            doc_id, url, length = line.rstrip("\n").split("\t")
            if int(doc_id) != expected_id:
                problem("docs.tsv: expected page %d, found %s" % (expected_id, doc_id))
            if url in seen_urls:
                problem("docs.tsv: repeated URL %s" % url)
            if "#" in url:
                problem("docs.tsv: URL still has a #fragment: %s" % url)
            seen_urls.add(url)
            expected_id += 1
    if expected_id != total_docs:
        problem("meta.json says %d pages, docs.tsv has %d" % (total_docs, expected_id))

    print("Checking IndexReader lookups ...")
    reader = IndexReader(index_dir)
    slowest_ms = 0.0
    for term, doc_freq in sample_terms:
        start = time.perf_counter()
        found = reader.get_postings(term)
        slowest_ms = max(slowest_ms, (time.perf_counter() - start) * 1000)
        if len(found) != doc_freq:
            problem("IndexReader found %d pages for %r, expected %d" % (len(found), term, doc_freq))
    if reader.get_postings("zzqqxxnotaword") != {}:
        problem("a made-up word returned pages")
    reader.close()

    # Summary
    print()
    print("Words checked:      %d" % terms_checked)
    print("Pages checked:      %d" % expected_id)
    print("Partial indexes:    %s" % meta.get("partial_indexes"))
    print("Sample lookups:     %d (slowest %.2f ms)" % (len(sample_terms), slowest_ms))
    if problems:
        print("RESULT: FAILED with %d problem(s)" % len(problems))
        return False
    print("RESULT: PASSED, the index is correct")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python3 -m indexer.check_index <index folder, e.g. index/dev>")
        sys.exit(2)
    sys.exit(0 if check(sys.argv[1]) else 1)
