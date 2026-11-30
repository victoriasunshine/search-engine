"""Build a source ZIP from an integrated team repository."""

from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED


REQUIRED = (
    "README.txt", "TEST.txt", "requirements.txt", "indexer/build_index.py",
    "search/query.py", "search/search.py",
)


def source_files(source: Path):
    for name in ("README.txt", "TEST.txt", "requirements.txt"):
        yield source / name
    # Root-level Python helpers can be imported by the indexer or search code.
    yield from sorted(source.glob("*.py"))
    for folder in ("indexer", "search", "eval", "tools", "tests"):
        for path in sorted((source / folder).rglob("*")):
            relative = path.relative_to(source)
            if any(part in {"__pycache__", ".git", ".venv", "runs"} for part in relative.parts):
                continue
            is_code = path.suffix == ".py"
            is_query_input = relative.as_posix() in {
                "eval/queries.tsv", "eval/judgments.csv", "eval/findings.csv"
            }
            is_fixture = "fixtures" in relative.parts and path.suffix in {".json", ".txt", ".tsv"}
            if path.is_file() and (is_code or is_query_input or is_fixture):
                yield path


def build_archive(source: Path, output: Path) -> list[str]:
    for name in REQUIRED:
        if not (source / name).is_file():
            raise ValueError(f"Missing required submission file: {name}")
    # Exclusive creation prevents replacing an existing submission by mistake.
    files = list(source_files(source))
    with ZipFile(output, "x", ZIP_DEFLATED) as archive:
        for path in files:
            if path.is_symlink():
                raise ValueError(f"Resolve source symlink before packaging: {path}")
            archive.write(path, path.relative_to(source).as_posix())
    with ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError("ZIP integrity check failed")
        return archive.namelist()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    names = build_archive(args.source.resolve(), args.output)
    print(f"Wrote {args.output} with {len(names)} source and fixture files.")
    print("Run tools/verify_submission.py on this archive to check a clean rebuild.")


if __name__ == "__main__":
    main()
