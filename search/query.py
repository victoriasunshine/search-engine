# stems query, looks  up postings
# stems query, looks  up postings
import bisect
import json
import math
import os
import re
from indexer.tokenizer import tokenize, stem
from search.ranking import rank

# Query words found on more than this share of all pages ("the", "of", "to",
# "and", "is") are skipped when the query has rarer words. They barely change
# the ranking (idf near 0) but have the longest postings lists, so skipping
# them makes long questions faster and stops them from blocking AND matches.
COMMON_TERM_RATIO = 0.4

# Score multipliers for pages whose title / URL contains the query words:
# score * (1 + TITLE_BOOST * share of query words in the title
#            + URL_BOOST * share of query words in the URL)
TITLE_BOOST = 1.0
URL_BOOST = 0.5


def query_terms(query):
    terms = []
    tokens = tokenize(query)

    for token in tokens:
        term = stem(token)

        if term not in terms:
            terms.append(term)

    return terms

def boolean_and(postings_lists):
    if not postings_lists:
        return []

    shortest = postings_lists[0]

    for postings in postings_lists:
        if len(postings) < len(shortest):
            shortest = postings

    results = []

    for doc_id in shortest:
        found_in_all = True

        for postings in postings_lists:
            if doc_id not in postings:
                found_in_all = False
                break

        if found_in_all:
            results.append(doc_id)

    return results


# Always find index/dev in the project folder, no matter where the code is run from
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_DIR = os.path.join(PROJECT_DIR, "index", "dev")
SEEK_EVERY = 64

class IndexReader:
    "reads postings from index on disk w/o loading postings.txt into memory"
    def __init__(self, index_dir = INDEX_DIR):
        # Build path, read the file into a list of pairs
        with open(os.path.join(index_dir, "seek.json"), encoding = "utf-8") as f:
            seek = json.load(f)

        #split the pairs into two lists that line up by postion
        self.seek_terms = [term for term, offset in seek]
        self.seek_offsets = [offset for term, offset in seek]

        # open files, do not read
        self.lexicon_file = open(os.path.join(index_dir, "lexicon.tsv"), "rb")
        self.postings_file = open(os.path.join(index_dir, "postings.txt"), "rb")

        # load the urls
        self.doc_urls = {} # empty dic
        self.doc_lengths = {} # doc_id -> vector length, for cosine
        with open(os.path.join(index_dir, "docs.tsv"), encoding = "utf-8") as f:
            for line in f: #read line at a time
                doc_id, url, length = line.rstrip("\n").split("\t") #remove newline and split into ID/URL/length
                self.doc_urls[int(doc_id)] = url
                self.doc_lengths[int(doc_id)] = float(length)
        self.average_length = sum(self.doc_lengths.values()) / max(len(self.doc_lengths), 1)
                # page titles for the title boost (older indexes have no titles.tsv)
        self.doc_titles = {}
        titles_path = os.path.join(index_dir, "titles.tsv")
        if os.path.exists(titles_path):
            with open(titles_path, encoding = "utf-8") as f:
                for line in f:
                    doc_id, title = line.rstrip("\n").split("\t", 1)
                    self.doc_titles[int(doc_id)] = title
        #meta.json holds m1 numbers, grab page count
        with open(os.path.join(index_dir,"meta.json")) as f:
            self.total_docs = json.load(f)["documents"]

    def find_term(self,term):
        "Find word in the lexicon, returns doc_freq/offset/length or none"

        # find last shortcut word that comes at or before our word
        i = bisect.bisect_right(self.seek_terms,term) - 1
        if i < 0:
            return None

        #jump to where shortcut word line starts in lexicon.tsv
        self.lexicon_file.seek(self.seek_offsets[i])

        #Flip through at most 64 cards
        for _ in range(SEEK_EVERY):
            line = self.lexicon_file.readline()
            if not line:
                break #end reached

            word, doc_freq, offset, length = line.decode("utf-8").rstrip("\n").split("\t")
            if word == term:
                return int(doc_freq), int(offset), int(length) #found card
            if word > term:
                break #passed it

        return None

    def get_postings(self,term):
        "return a words posting as {doc_id: (tf, important_tf)}, or {}"

        # find words card, if not found return empty dict
        entry = self.find_term(term)
        if entry is None:
            return {}

        #unpack 3 numbers
        doc_freq, offset, length = entry

        #go to words line in postings.txt and read
        self.postings_file.seek(offset)
        line=self.postings_file.read(length).decode("utf-8")

        # line appears as word<TAB> 12, 3, 1,
        word,postings_text = line.rstrip("\n").split("\t", 1)

        postings = {}
        for posting in postings_text.split(" "):
            doc_id, tf, imp = posting.split(",")
            postings[int(doc_id)] = (int(tf), int(imp))
        return postings
    def close(self):
        "close the two index files left open for seeking"
        self.lexicon_file.close()
        self.postings_file.close()
        
def split_rare_codes(reader, terms, top_k):
    """A letters+digits word that is rare ("cs121") is also searched as two
    words ("cs 121"), because pages usually write course codes with a space."""
    result = []
    for term in terms:
        entry = reader.find_term(term)
        parts = re.findall(r"[a-z]+|[0-9]+", term)
        if len(parts) > 1 and (entry is None or entry[0] < top_k):
            result.extend(part for part in parts if part not in result)
        elif term not in result:
            result.append(term)
    return result


def drop_common_terms(reader, terms):
    """Skip words found on most pages (see COMMON_TERM_RATIO), unless every
    known word is that common ("to be or not to be"). Words no page contains,
    such as typos, are dropped too, so they can't empty the results."""
    known = [term for term in terms if reader.find_term(term) is not None]
    rare = [term for term in known
            if reader.find_term(term)[0] <= COMMON_TERM_RATIO * reader.total_docs]
    return rare or known


def partial_matches(postings_lists):
    "pages that contain at least half of the query words"
    need = max(1, math.ceil(len(postings_lists) / 2))
    counts = {}
    for postings in postings_lists:
        for doc_id in postings:
            counts[doc_id] = counts.get(doc_id, 0) + 1
    return [doc_id for doc_id, count in counts.items() if count >= need]


def field_boost(reader, terms):
    "returns doc_id -> multiplier for query words in the page's title and URL"
    wanted = set(terms)

    def boost(doc_id):
        title_terms = {stem(t) for t in tokenize(reader.doc_titles.get(doc_id, ""))}
        url_terms = {stem(t) for t in tokenize(reader.doc_urls[doc_id])}
        in_title = len(wanted & title_terms) / len(wanted)
        in_url = len(wanted & url_terms) / len(wanted)
        return 1 + TITLE_BOOST * in_title + URL_BOOST * in_url

    return boost


def search(reader, query, top_k=5):
    "AND-match the query, rank the matches with tf-idf, return the top_k URLs"
    terms = query_terms(query)
    terms = split_rare_codes(reader, terms, top_k)
    terms = drop_common_terms(reader, terms)
    postings_lists = []

    for term in terms:
        postings = reader.get_postings(term)

        postings_lists.append(postings)

    if not postings_lists:
        return []

    results = boolean_and(postings_lists)
    # No page has every word: rank the pages that have most of them instead.
    if not results:
        results = partial_matches(postings_lists)
    ranked = rank(results, postings_lists, reader.total_docs,
                  reader.doc_lengths, reader.average_length, top_k,
                  total_terms=len(terms), field_boost=field_boost(reader, terms))

    return [reader.doc_urls[doc_id] for doc_id in ranked]
# This test only runs when you run query.py directly
if __name__ == "__main__":
    import time  # used as a stopwatch to time each lookup

    # Create the reader: loads seek.json, docs.tsv, meta.json, and opens the big files
    reader = IndexReader()

    # Look up some words and time each one
    # Words are stemmed in the index ("machine" -> "machin", "lopes" -> "lope").
    # "zzznotaword" checks that a missing word returns 0 pages instead of crashing.
    for word in ["machin", "learn", "acm", "cristina", "lope", "zzznotaword"]:
        start = time.perf_counter()                    # start the stopwatch
        postings = reader.get_postings(word)
        ms = (time.perf_counter() - start) * 1000      # seconds -> milliseconds
        print(f"{word}: found on {len(postings)} pages ({ms:.2f} ms)")

    # Check a few results by hand: the first 3 pages that contain "acm",
    # with how often the word appears and the page's URL
    print()
    postings = reader.get_postings("acm")
    for doc_id in sorted(postings)[:3]:
        tf, imp = postings[doc_id]
        print(doc_id, "| tf:", tf, "| important:", imp, "|", reader.doc_urls[doc_id])