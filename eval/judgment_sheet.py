"""Create a human judgment CSV for the union of URLs in one or more runs."""

import argparse
import csv
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    entries = {}
    for path in args.runs:
        for row in json.loads(path.read_text(encoding="utf-8"))["queries"]:
            for url in row["first"]["urls"]:
                entries[(row["id"], url)] = row["text"]
    with args.output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["query_id", "url", "grade", "judge", "note", "query"])
        for (query_id, url), query in entries.items():
            writer.writerow([query_id, url, "", "", "", query])
    print(f"Wrote {len(entries)} ungraded rows. Grade 0=irrelevant, 1=useful, 2=highly relevant.")


if __name__ == "__main__":
    main()
