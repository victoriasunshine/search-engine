ICS SEARCH ENGINE - MILESTONE 3
Part D integration candidate, checked against search-engine-main.zip.
Its 15 source/dependency files match the measured Milestone 2 baseline.

REQUIREMENTS AND INSTALLATION
Python 3.10 or later. This version was checked with Python 3.12.
Create a virtual environment and activate it.
  python3 -m venv .venv
  source .venv/bin/activate
  python -m pip install -r requirements.txt
Windows activation command:
  .venv\Scripts\activate

CORPUS AND INDEX
Use the instructor-provided developer.zip. Pass its path directly, or pass the
extracted DEV folder. The source archive contains code and tiny test fixtures.
  python -m indexer.build_index /path/to/developer.zip index/dev
The builder writes postings.txt, lexicon.tsv, seek.json, docs.tsv and meta.json.
It offloads after 2,000,000 postings and merges the partial files. Check
meta.json for the full-corpus partial count, document count, size and duration.
Use a new output directory for a rebuild. The final index can be much larger
than the source ZIP and needs local disk space.

CONSOLE
  python -m search.search index/dev
Type machine learning and press Enter. Up to five ranked URLs and the measured
retrieval time in milliseconds appear. Type :quit to exit. EOF also exits.
  python -m search.search index/dev --query "machine learning"
  python -m search.search index/dev --required --results-json required-results.json
Repeated --query options run several queries. --results-json saves batch output.
Query timings include analysis, retrieval, ranking and URL resolution. They
exclude reader startup, printing and JSON file output.

RANKING
Queries use the same alphanumeric tokenizer and Porter stemmer as the indexer.
Query words found on more than 40% of pages (the, of, to, and, is) are
skipped when the query has rarer words. Words that no page contains, such
as typos, are skipped too. A rare letters+digits word such as cs121 is also
searched split, as cs 121.
Distinct query words use Boolean AND. If no page has every word, the pages
with at least half of the words are ranked instead, scaled by the share of
words they match.
For each page, the score sums
log10(N / df) * (1 + log10(tf + 2 * important_tf)) across query words and
divides it by 0.7 * average_length + 0.3 * document_length.
The 50 best pages are then re-ranked: the score is multiplied by
1 + 1.0 * (share of query words in the page title)
  + 0.5 * (share of query words in the URL).
Important text comes from titles, headings and bold tags. Ties use the
smaller document ID.

DUPLICATES
While building, a page is skipped if its text exactly matches a page already
indexed (exact duplicate), or if its SimHash fingerprint differs from one in
at most 2 of 64 bits and its word count is within 10% (near duplicate). Each
distinct word votes once in the fingerprint. Only the first page of each
group is indexed. On developer.zip this skips about 2,800 exact and 10,300
near duplicates and keeps 40,552 pages.

TESTS
Build the separate three-page fixture index first.
  python -m indexer.build_index tests/fixtures/milestone2_and index/fixture --max-postings 1
  MILESTONE2_AND_INDEX=index/fixture python -m unittest discover -s tests -v
On Windows, set MILESTONE2_AND_INDEX in the environment before the test command.
The threshold of 1 is for the tiny fixture. Use the default for developer.zip.

EVALUATION
Run the baseline before merging retrieval or ranking changes. Retain three runs.
  python -m eval.run_queries --index index/dev --label baseline --repeats 5
Run the same command after changes with --label final.
Every query runs in a fresh process. Saved JSON includes startup, first-use and
five repeated timings, the top ten URLs, source digest and machine metadata.
OS caches are left intact. First-use timings describe a fresh Python process.
They make no claim about cleared disk caches.

Use actual filenames printed by the evaluation command in the examples below.
  python -m eval.judgment_sheet eval/runs/BASELINE.json eval/runs/FINAL.json --output judgments-to-fill.csv
Each role grades its five queries, using 0 for irrelevant, 1 for useful and 2
for highly relevant. Inspect the indexed title and content to justify grades.
Resolve disagreements before producing the final combined judgments CSV.
  python -m eval.compare eval/runs/BASELINE.json eval/runs/FINAL.json --judgments judgments-to-fill.csv --output comparison.json
The table flags zero results, timing above 300 ms, unstable results, dropped
relevant top-five pages and precision decreases. Unknown relevance stays unknown.
The optional JSON comparison includes rank changes for judged relevant URLs.
P@5 uses five slots, including missing results, and treats grades 1 and 2 as
relevant. A returned page with no judgment keeps P@5 unknown.

FINAL PACKAGING AND CLEAN REBUILD
  python tools/package_submission.py --output submission.zip
The packager includes code, README.txt, TEST.txt, requirements, queries and tiny
test fixtures. It checks required files and ZIP integrity.
Prepare a fresh virtual environment using requirements.txt, then run:
  python tools/verify_submission.py submission.zip --corpus /path/to/developer.zip --destination clean-check --python /absolute/path/to/fresh-venv/bin/python
The destination must be a new folder. This extracts the ZIP, rebuilds the full
index and fixture index, runs the tests and exercises the console. Keep
verification.json and its step logs. A pass on a local clean folder does not
establish that another teammate has checked the README on a second machine.

LIMITS AND FINAL TEAM INPUT
This downloaded snapshot has strict AND, term-based matching and repeated-URL
removal. The duplicate-content helper is unused. Phrase and proximity search
are unavailable. Long or misspelled queries can produce no matches.
TEST.txt currently marks unreviewed relevance and team investigations as pending.
Before submission, collect A-C's findings, finalize the weak/strong selection
and review the latest integrated code. This candidate records the evaluated
snapshot; it cannot establish the contents of a newer GitHub revision.
