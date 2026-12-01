"""Run from the repository root.

python3 -m eval.run_queries --index index/dev --label baseline --repeats 5
Each query runs in its own fresh process. OS file caches are left untouched.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import importlib
from itertools import islice
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
from time import perf_counter_ns
import uuid


def load_queries(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    ids = set()
    for row in rows:
        if not row.get("id") or not row.get("text", "").strip():
            raise ValueError("Each query needs an ID and text")
        if row["id"] in ids:
            raise ValueError(f"Repeated query ID {row['id']}")
        ids.add(row["id"])
    if not rows:
        raise ValueError("The query file is empty")
    return rows


def source_digest(project: Path) -> str:
    """Identify the executed Python sources even in an uncommitted ZIP download."""
    digest = hashlib.sha256()
    for folder in ("indexer", "search"):
        for path in sorted((project / folder).rglob("*.py")):
            digest.update(path.relative_to(project).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def machine_info() -> dict:
    info = {
        "os": platform.platform(), "machine": platform.machine(),
        "hostname": platform.node(), "cpu": platform.processor() or platform.machine(),
        "logical_cpus": os.cpu_count(), "python": sys.version,
        "executable": sys.executable, "ram_bytes": None,
    }
    if sys.platform == "darwin":
        for name, key in (("hw.memsize", "ram_bytes"), ("machdep.cpu.brand_string", "cpu")):
            try:
                value = subprocess.check_output(["sysctl", "-n", name], text=True,
                                                stderr=subprocess.DEVNULL).strip()
                info[key] = int(value) if key == "ram_bytes" else value
            except (OSError, subprocess.CalledProcessError, ValueError):
                pass
    elif hasattr(os, "sysconf"):
        try:
            info["ram_bytes"] = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        except (ValueError, OSError):
            pass
    return info


def measure(find_urls, text: str, top_k: int) -> dict:
    start = perf_counter_ns()
    urls = list(islice(find_urls(text, top_k), top_k))
    elapsed = (perf_counter_ns() - start) / 1_000_000
    if any(not isinstance(url, str) for url in urls):
        raise ValueError("The backend must return URL strings in ranked order")
    return {"urls": urls, "elapsed_ms": elapsed}


def worker(project: Path, index: Path, text: str, repeats: int, top_k: int) -> dict:
    sys.path.insert(0, str(project))
    start = perf_counter_ns()
    console = importlib.import_module("search.search")
    find_urls, close = console.connect_backend(index)
    startup_ms = (perf_counter_ns() - start) / 1_000_000
    try:
        first = measure(find_urls, text, top_k)
        repeated = [measure(find_urls, text, top_k) for _ in range(repeats)]
    finally:
        close()
    times = [entry["elapsed_ms"] for entry in repeated]
    return {
        "startup_ms": startup_ms, "first": first, "repeated": repeated,
        "repeated_median_ms": statistics.median(times),
        "repeated_max_ms": max(times),
        "stable_urls": all(entry["urls"] == first["urls"] for entry in repeated),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True, type=Path)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--queries", type=Path, default=Path("eval/queries.tsv"))
    parser.add_argument("--label", default="baseline")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--output-dir", type=Path, default=Path("eval/runs"))
    parser.add_argument("--notes", default="")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--worker-text", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.repeats < 1 or args.top_k < 1 or args.timeout <= 0:
        parser.error("repeats, top-k and timeout must be positive")
    project, index = args.project.resolve(), args.index.resolve()
    if args.worker_text is not None:
        print(json.dumps(worker(project, index, args.worker_text, args.repeats, args.top_k)))
        return 0
    if not index.is_dir():
        parser.error(f"Index directory does not exist: {index}")
    queries = load_queries(args.queries)
    try:
        commit = subprocess.check_output(["git", "-C", str(project), "rev-parse", "HEAD"],
                                         stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run = {
        "schema_version": 1, "label": args.label, "created_utc": stamp,
        "machine": machine_info(), "project": str(project), "commit": commit,
        "source_sha256": source_digest(project), "index": str(index),
        "index_meta": json.loads((index / "meta.json").read_text(encoding="utf-8")),
        "queries_sha256": hashlib.sha256(args.queries.read_bytes()).hexdigest(),
        "top_k": args.top_k, "repeats": args.repeats,
        "conditions": "One fresh process per query; startup includes imports and reader setup; "
                      "query time includes URL resolution; OS cache not cleared; "
                      "reader startup and output excluded from query time.",
        "notes": args.notes, "queries": [],
    }
    for row in queries:
        command = [sys.executable, str(Path(__file__).resolve()),
                   "--project", str(project), "--index", str(index),
                   "--worker-text", row["text"], "--repeats", str(args.repeats),
                   "--top-k", str(args.top_k)]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   encoding="utf-8", timeout=args.timeout, cwd=project)
        if completed.returncode:
            raise RuntimeError(f"Query {row['id']} failed:\n{completed.stderr}")
        run["queries"].append({**row, **json.loads(completed.stdout)})
        print(f"{row['id']}: {run['queries'][-1]['first']['elapsed_ms']:.2f} ms", flush=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    # A unique name and exclusive creation preserve previous baseline evidence.
    label = "".join(c if c.isalnum() or c in "-_" else "_" for c in args.label)
    target = args.output_dir / f"{label}_{stamp}_{uuid.uuid4().hex[:8]}.json"
    with target.open("x", encoding="utf-8") as stream:
        json.dump(run, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
