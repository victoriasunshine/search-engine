"""Assemble TEST.txt from measured runs and each teammate's findings CSV."""

import argparse
import csv
import json
from pathlib import Path

from eval.compare import compare_runs, load_judgments


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--findings", type=Path, default=Path("eval/findings.csv"))
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--output", type=Path, default=Path("TEST.txt"))
    args = parser.parse_args()
    baseline = json.loads(args.before.read_text(encoding="utf-8"))
    final = json.loads(args.after.read_text(encoding="utf-8")) if args.after else None
    with args.findings.open(encoding="utf-8", newline="") as stream:
        findings = {row["query_id"]: row for row in csv.DictReader(stream)}
    comparisons = {}
    if final:
        comparisons = {row["id"]: row for row in compare_runs(
            baseline, final, load_judgments(args.judgments))["queries"]}
    weak = sum(row.get("started_as") == "weak" for row in findings.values())
    strong = sum(row.get("started_as") == "strong" for row in findings.values())
    complete = final is not None and len(baseline["queries"]) >= 20
    complete = complete and weak * 2 >= len(baseline["queries"])
    for row in baseline["queries"]:
        finding = findings.get(row["id"], {})
        complete = complete and finding.get("started_as") in {"weak", "strong"}
        complete = complete and all(finding.get(key, "").strip() for key in (
            "cause", "change", "result", "still_open", "investigated_by"))
    lines = [
        "MILESTONE 3 QUERY INVESTIGATIONS",
        "Team investigation entries assembled for review." if complete else
        "DRAFT - team relevance judgments and investigations remain pending.",
        f"Baseline file: {args.before.name}",
        f"After file: {args.after.name if args.after else 'pending'}",
        f"Recorded labels: {weak} weak, {strong} strong.",
        "Choose at least 20 queries with at least half observed weak at baseline.",
        "Current starter queries are candidates. Pending labels need evidence.",
        "P@5 uses five slots. Grades 1 and 2 are relevant. Unknown grades stay unknown.",
        "Timing uses a fresh Python process for each query. OS caches stay intact.",
        "Reader startup is recorded separately. Repeated samples use the same reader.",
        "",
    ]
    for row in baseline["queries"]:
        finding = findings.get(row["id"], {})
        comparison = comparisons.get(row["id"])
        lines.extend([
            f"Query: {row['text']} ({row['id']}, set {row['set']})",
            f"Intent: {row.get('note', '')}",
            f"Started as: {finding.get('started_as') or 'pending'}",
            f"Baseline evidence: {len(row['first']['urls'])} returned URLs in top "
            f"{baseline['top_k']}; first use {row['first']['elapsed_ms']:.2f} ms; "
            f"repeat median {row['repeated_median_ms']:.2f} ms; "
            f"repeat maximum {row['repeated_max_ms']:.2f} ms.",
            f"Cause found: {finding.get('cause') or 'pending teammate investigation'}",
            f"Change made: {finding.get('change') or 'pending teammate findings'}",
            f"Result: {finding.get('result') or 'pending relevance review'}",
        ])
        if comparison:
            lines.append(f"Measured after: first use {comparison['first_after_ms']:.2f} ms; "
                         f"top-five overlap {comparison['top5_overlap']}/5; flags "
                         f"{', '.join(comparison['flags']) or 'none'}.")
        lines.extend([
            f"Still open: {finding.get('still_open') or 'baseline classification and human judgment'}",
            f"Investigated by: {finding.get('investigated_by') or row['set'] + ' - pending'}",
            "",
        ])
    args.output.write_text("\n".join(lines), encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
