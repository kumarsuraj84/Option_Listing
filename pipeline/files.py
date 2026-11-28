"""
files.py
--------
Browse / download everything the Allocation modules (1-8) have written to
output/. Option Listing's own folder (output/option_listing) has its own page
and is not listed here.

A "kind" splits each module's folder into:
  export - Excel workbooks (the files people actually open)
  data   - CSV intermediates the next module reads from disk
"""
from __future__ import annotations

import re
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

import config

OUT = config.OUTPUT_DIR

# key -> (label, folder, one-line purpose)
MODULES: dict[str, tuple[str, Path, str]] = {
    "1": ("Module 1 — Fetch raw data", OUT / "module1", "Every raw dataset pulled from Oracle / files."),
    "2": ("Module 2 — BARCODE × STORE grid", OUT / "module2", "Enriched grid, the input of Module 3."),
    "3": ("Module 3 — System filters", OUT / "module3", "Grid annotated with CAT6 / MC / CLR / BLOCKED."),
    "4": ("Module 4 — Manual filters", OUT / "module4", "base.csv plus the base_final workbooks."),
    "5": ("Module 5 — Join requirements", OUT / "module5", "Base rows with the requirement tables joined."),
    "6": ("Module 6 — Eligible qty + final", OUT / "module6", "ELIGIBLE_QTY final workbooks and for_sort.csv."),
    "7": ("Module 7 — Sort + export", OUT / "module7", "Sorted final workbooks."),
    "8": ("Module 8 — Option listing flag", OUT / "module8", "Final grid with OPTION_LIST_TAG / QTY / REMARK."),
    "9": ("Module 9 — Final allocation", OUT / "module9", "ALLOC_QTY per barcode × store, per-round split, what is left."),
    "0": ("Legacy base allocation", OUT, "Early base_allocation_*.xlsx exports (top of output/)."),
}

_EXPORT_EXT = {".xlsx", ".xls"}


def _kind(p: Path) -> str:
    return "export" if p.suffix.lower() in _EXPORT_EXT else "data"


def _iter(module: str):
    label, folder, _ = MODULES[module]
    if not folder.is_dir():
        return
    for f in folder.iterdir():
        if not f.is_file():
            continue
        if module == "0" and not f.name.startswith("base_allocation_"):
            continue
        yield f


def list_files() -> dict:
    rows, days = [], set()
    for key, (label, folder, _) in MODULES.items():
        for f in _iter(key):
            s = f.stat()
            day = datetime.fromtimestamp(s.st_mtime).strftime("%Y%m%d")
            days.add(day)
            rows.append({"module": key, "name": f.name, "size": s.st_size, "mtime": s.st_mtime,
                         "date": day, "kind": _kind(f)})
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return {
        "files": rows,
        "dates": sorted(days, reverse=True),
        "modules": [{"key": k, "label": v[0], "purpose": v[2], "folder": str(v[1])}
                    for k, v in MODULES.items()],
    }


def resolve(module: str, name: str) -> Path | None:
    if module not in MODULES or not name or Path(name).name != name:
        return None
    p = MODULES[module][1] / name
    if module == "0" and not name.startswith("base_allocation_"):
        return None
    return p if p.is_file() else None


def zip_selection(module: str = "", date: str = "", kind: str = "") -> tuple[Path | None, str]:
    """Zip the files matching the filters. Returns (zip path, suggested name)."""
    if module and module not in MODULES:
        return None, ""
    if date and not re.fullmatch(r"\d{8}", date):
        return None, ""
    if kind and kind not in ("export", "data"):
        return None, ""
    mods = [module] if module else list(MODULES)
    picked: list[tuple[str, Path]] = []
    for m in mods:
        for f in _iter(m):
            if date and datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y%m%d") != date:
                continue
            if kind and _kind(f) != kind:
                continue
            picked.append((m, f))
    if not picked:
        return None, ""
    tmp = tempfile.NamedTemporaryFile(prefix="allocation_files_", suffix=".zip", delete=False)
    tmp.close()
    with zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as zf:
        for m, f in picked:
            arc = f.name if module else f"module{m}/{f.name}" if m != "0" else f"legacy/{f.name}"
            zf.write(f, arcname=arc)
    parts = ["allocation"] + ([f"module{module}"] if module else []) + ([date] if date else []) + ([kind] if kind else [])
    return Path(tmp.name), "_".join(parts) + ".zip"
