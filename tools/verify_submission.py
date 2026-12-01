"""Unpack a ZIP, rebuild its index, run its tests, and exercise its console.

Pass --python pointing to a fresh virtual environment populated solely from
the archive's requirements.txt. This command records dependency versions.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import time
from zipfile import ZipFile


def verify(archive_path: Path, corpus: Path, destination: Path, python: Path) -> dict:
    destination.mkdir(parents=True, exist_ok=False)
    root = destination.resolve()
    with ZipFile(archive_path) as archive:
        for name in archive.namelist():
            target = (root / name).resolve()
            if not target.is_relative_to(root):
                raise ValueError(f"Unsafe ZIP member: {name}")
        archive.extractall(root)
    required = ("README.txt", "TEST.txt", "requirements.txt", "indexer/build_index.py",
                "search/query.py", "search/search.py")
    for name in required:
        if not (root / name).is_file():
            raise ValueError(f"Missing {name}")
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    environment["PYTHONNOUSERSITE"] = "1"
    environment["MILESTONE2_AND_INDEX"] = str(root / "index/fixture")
    commands = [
        ["-m", "pip", "freeze"],
        ["-m", "indexer.build_index", str(corpus.resolve()), "index/dev"],
        ["-m", "indexer.build_index", "tests/fixtures/milestone2_and", "index/fixture",
         "--max-postings", "1"],
        ["-m", "unittest", "discover", "-s", "tests", "-v"],
        ["-m", "search.search", "index/dev", "--query", "machine learning",
         "--results-json", "smoke-results.json"],
    ]
    steps = []
    for number, arguments in enumerate(commands, 1):
        start = time.monotonic()
        result = subprocess.run([str(python), *arguments], cwd=root, env=environment,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        (root / f"verification-{number}.log").write_text(result.stdout, encoding="utf-8")
        steps.append({"arguments": arguments, "returncode": result.returncode,
                      "elapsed_seconds": time.monotonic() - start})
        if result.returncode:
            break
    report = {"archive": str(archive_path.resolve()), "corpus": str(corpus.resolve()),
              "python": str(python), "steps": steps,
              "passed": len(steps) == len(commands) and all(s["returncode"] == 0 for s in steps)}
    if report["passed"]:
        meta = json.loads((root / "index/dev/meta.json").read_text())
        report["index_meta"] = meta
        report["three_or_more_partials"] = meta.get("partial_indexes", 0) >= 3
        report["query_results"] = json.loads((root / "smoke-results.json").read_text())
    (root / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True, help="new empty folder")
    parser.add_argument("--python", type=Path, default=Path(os.sys.executable))
    args = parser.parse_args()
    report = verify(args.archive, args.corpus, args.destination, args.python.absolute())
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
