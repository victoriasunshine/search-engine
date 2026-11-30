"""Compare two saved evaluation runs and optional human relevance judgments."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


def load_judgments(path: Path | None) -> dict:
    judgments = {}
    if path is None:
        return judgments
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if not row["grade"].strip():
                continue
            grade = int(row["grade"])
            if grade not in (0, 1, 2):
                raise ValueError("Relevance grades must be 0, 1 or 2")
            key = (row["query_id"], row["url"])
            if key in judgments and judgments[key] != grade:
                raise ValueError(f"Conflicting judgments for {key}; resolve them first")
            judgments[key] = grade
    return judgments


def precision(query_id, urls, judgments):
    """Use five slots as the denominator; unjudged returned URLs stay unknown."""
    if any((query_id, url) not in judgments for url in urls[:5]):
        return None
    return sum(judgments[(query_id, url)] > 0 for url in urls[:5]) / 5


def compare_runs(before: dict, after: dict, judgments: dict, limit_ms=300) -> dict:
    old = {row["id"]: row for row in before["queries"]}
    new = {row["id"]: row for row in after["queries"]}
    if old.keys() != new.keys():
        raise ValueError("Runs have different query IDs")
    warnings = []
    identity_keys = ("os", "machine", "hostname", "python")
    if any(before.get("machine", {}).get(key) != after.get("machine", {}).get(key)
           for key in identity_keys):
        warnings.append("Different machine or Python; document the comparison conditions")
    for key in ("index", "index_meta", "queries_sha256", "top_k", "repeats"):
        if before.get(key) != after.get(key):
            warnings.append(f"Different {key}; document the comparison conditions")
    rows = []
    for query_id, baseline in old.items():
        final = new[query_id]
        if baseline["text"] != final["text"]:
            raise ValueError(f"Query text changed for {query_id}")
        left, right = baseline["first"]["urls"][:5], final["first"]["urls"][:5]
        flags = []
        if not right:
            flags.append("zero_results")
        if left and not right:
            flags.append("new_zero_results")
        if max(final["first"]["elapsed_ms"], final["repeated_max_ms"]) > limit_ms:
            flags.append("over_time_limit")
        if not final["stable_urls"]:
            flags.append("unstable_urls")
        relevant = [url for url in left if judgments.get((query_id, url), 0) > 0]
        dropped = [url for url in relevant if url not in right]
        if dropped:
            flags.append("relevant_top5_dropped")
        previous_p, current_p = precision(query_id, left, judgments), precision(query_id, right, judgments)
        if previous_p is not None and current_p is not None and current_p < previous_p:
            flags.append("precision_decrease")
        if left and right and judgments.get((query_id, left[0]), 0) > 0:
            grade = judgments.get((query_id, right[0]))
            if grade == 0:
                flags.append("top1_relevance_decrease")
        if previous_p is None or current_p is None:
            flags.append("relevance_unjudged")
        ranks = {url: {"before": left.index(url) + 1,
                       "after": right.index(url) + 1 if url in right else None}
                 for url in relevant}
        rows.append({
            "id": query_id, "query": baseline["text"],
            "top5_overlap": len(set(left) & set(right)),
            "first_before_ms": baseline["first"]["elapsed_ms"],
            "first_after_ms": final["first"]["elapsed_ms"],
            "first_delta_ms": final["first"]["elapsed_ms"] - baseline["first"]["elapsed_ms"],
            "repeated_median_before_ms": baseline["repeated_median_ms"],
            "repeated_median_after_ms": final["repeated_median_ms"],
            "precision5_before": previous_p, "precision5_after": current_p,
            "relevant_rank_changes": ranks, "flags": flags,
        })
    return {"warnings": warnings, "queries": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--output", type=Path, help="optional full JSON comparison")
    args = parser.parse_args(argv)
    report = compare_runs(json.loads(args.before.read_text()), json.loads(args.after.read_text()),
                          load_judgments(args.judgments))
    for warning in report["warnings"]:
        print(f"WARNING: {warning}")
    print("ID   overlap/5    first before/after ms   repeat median before/after ms   flags")
    for row in report["queries"]:
        print(f"{row['id']:<4} {row['top5_overlap']:<12} "
              f"{row['first_before_ms']:7.2f}/{row['first_after_ms']:<7.2f} "
              f"{row['repeated_median_before_ms']:7.2f}/{row['repeated_median_after_ms']:<7.2f} "
              f"{','.join(row['flags']) or '-'}")
    if args.output:
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                               encoding="utf-8")


if __name__ == "__main__":
    main()
