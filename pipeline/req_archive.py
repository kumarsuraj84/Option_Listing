"""Per-run archive of the requirement tables (mc_req.csv, barcode_req.csv, …).

output/module1/*_req.csv are overwritten by every run, so without an archive
only the latest version exists and two runs can't be compared at the engine
level. After each run that produces a final_* / sorted_* file, the current
requirement tables are stored here:

    output/logs/req_archive/<table>/<hash>.csv.gz     content-addressed, gzip
    output/logs/req_archive/manifests/<result>.json   {table: hash} per result file
    output/logs/req_archive/index.json                (size:mtime) -> hash, so an
                                                      unchanged table costs a stat()

A table that did not change between runs is stored once (same hash). Only the
newest KEEP versions of each table are retained.
"""
from __future__ import annotations
from pathlib import Path
import gzip
import hashlib
import json
import os
import time

import config as app_config
from . import logging_util

ARCH = logging_util.LOG_DIR / "req_archive"
MANIFESTS = ARCH / "manifests"
INDEX = ARCH / "index.json"
M1_DIR = app_config.OUTPUT_DIR / "module1"
KEEP = 10

TABLE_FILES = {
    "mc_req": "mc_req.csv", "article_req": "article_req.csv", "mrp_req": "mrp_req.csv",
    "barcode_req": "barcode_req.csv", "option_req": "option_req.csv",
    "sparky_req": "sparky_req.csv", "size_req": "size_req.csv",
}
MANIFESTS.mkdir(parents=True, exist_ok=True)


def _load_index() -> dict:
    try:
        return json.loads(INDEX.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _archive_one(key: str, path: Path, index: dict) -> str | None:
    if not path.exists():
        return None
    st = path.stat()
    fp = f"{st.st_size}:{st.st_mtime_ns}"
    sha = index.get(key, {}).get(fp)
    d = ARCH / key
    if sha and (d / f"{sha}.csv.gz").exists():
        os.utime(d / f"{sha}.csv.gz")          # recently used -> survives pruning
        return sha
    d.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1()
    tmp = d / f"tmp_{os.getpid()}_{time.time_ns()}.gz"
    with path.open("rb") as src, gzip.open(tmp, "wb", compresslevel=1) as dst:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            dst.write(chunk)
    sha = h.hexdigest()[:16]
    final = d / f"{sha}.csv.gz"
    if final.exists():
        tmp.unlink()
        os.utime(final)
    else:
        tmp.replace(final)
    index.setdefault(key, {})[fp] = sha
    return sha


def _prune() -> None:
    for key in TABLE_FILES:
        d = ARCH / key
        if not d.exists():
            continue
        files = sorted(d.glob("*.csv.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[KEEP:]:
            p.unlink(missing_ok=True)
        for p in d.glob("tmp_*.gz"):
            if time.time() - p.stat().st_mtime > 86400:
                p.unlink(missing_ok=True)


def archive_for(result_names: list[str]) -> dict:
    """Archive the tables as they are right now and point every given result
    file at them. Never raises (a failed archive must not fail a run)."""
    try:
        index = _load_index()
        tables = {}
        for key, fname in TABLE_FILES.items():
            sha = _archive_one(key, M1_DIR / fname, index)
            if sha:
                tables[key] = sha
        INDEX.write_text(json.dumps(index), encoding="utf-8")
        for name in result_names:
            write_manifest(name, tables)
        _prune()
        return tables
    except Exception:
        return {}


def write_manifest(result_name: str, tables: dict) -> None:
    (MANIFESTS / f"{Path(result_name).name}.json").write_text(
        json.dumps({"created": time.time(), "tables": tables}), encoding="utf-8")


def manifest_for(result_name: str) -> dict | None:
    p = MANIFESTS / f"{Path(result_name).name}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def has_manifest(result_name: str) -> bool:
    return (MANIFESTS / f"{Path(result_name).name}.json").exists()


def inherit_latest_final(result_name: str) -> None:
    """A sorted file produced by a Module-7-only run sorts an existing final
    file, so it shares that file's requirement tables."""
    finals = sorted(MANIFESTS.glob("final_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in finals:
        try:
            write_manifest(result_name, json.loads(p.read_text(encoding="utf-8"))["tables"])
            return
        except Exception:
            continue


def table_path(key: str, sha: str) -> Path | None:
    p = ARCH / key / f"{sha}.csv.gz"
    return p if p.exists() else None


def backfill_latest() -> list[str]:
    """One-time: attach the tables currently on disk to the newest final/sorted
    result — only if no table was rewritten after that result was written
    (i.e. no Module 1 run since), so the pairing is trustworthy."""
    from . import journey
    files = journey.list_result_files()
    finals = [f for f in files if f["name"].startswith("final_")]
    if not finals:
        return []
    newest = finals[0]
    newest_t = newest["mtime"]
    if any(p.exists() and p.stat().st_mtime > newest_t + 5
           for p in (M1_DIR / f for f in TABLE_FILES.values())):
        return []
    names = [newest["name"]] + [f["name"] for f in files
                                if f["name"].startswith("sorted_") and abs(f["mtime"] - newest_t) < 600][:1]
    names = [n for n in names if not has_manifest(n)]
    if names:
        archive_for(names)
    return names
