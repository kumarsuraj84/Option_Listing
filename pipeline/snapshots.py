"""Per-result-file parameter snapshots.

Exact: when Module 6 / 7 (or an engine fast re-run) produces a final_* /
sorted_* file, the full pipeline_config at job start is saved as
output/logs/snapshots/<file>.json.

Reconstructed: for older files without a snapshot, the current config is
rolled back through output/logs/params.jsonl (every change newer than the
file's mtime is reverted). List-valued changes are logged only as a short
fingerprint, so those can't be reverted and are reported as `unreversible`.
"""
from __future__ import annotations
from pathlib import Path
import copy
import json
import time

import config as app_config
from . import logging_util

SNAP_DIR = logging_util.LOG_DIR / "snapshots"
SNAP_DIR.mkdir(parents=True, exist_ok=True)

# Sections that are big or not "parameters" — kept in the snapshot, hidden in the UI.
HIDDEN_SECTIONS = {"queries"}


def _snap_path(file_name: str) -> Path:
    return SNAP_DIR / (Path(file_name).name + ".json")


def save_snapshot(file_name: str, cfg: dict, source: str = "run") -> None:
    try:
        _snap_path(file_name).write_text(json.dumps({
            "file": Path(file_name).name, "saved_at": time.time(),
            "source": source, "cfg": cfg,
        }), encoding="utf-8")
    except Exception:
        pass


def snapshot_outputs(files: list[dict] | None, cfg: dict, started_at: float | None = None,
                     ran_module6: bool = False) -> None:
    """Snapshot every final_*/sorted_* file a job produced, using the config
    captured at job start.

    A job that ran Module 6 itself (engine re-runs, Create Allocation) owns its
    sorted file's parameters outright, and its final_* file is found on disk by
    timestamp (chained jobs only report the last module's files). A job that
    ran ONLY Module 7 sorts an existing final file, so it inherits that file's
    snapshot."""
    produced: list[str] = []
    if ran_module6 and started_at is not None:
        try:
            for p in (app_config.OUTPUT_DIR / "module6").glob("final_*"):
                if p.stat().st_mtime >= started_at - 1:
                    save_snapshot(p.name, cfg)
                    produced.append(p.name)
        except Exception:
            pass
    for f in files or []:
        name = Path(f.get("path") or f.get("name") or "").name
        if name.startswith("final_"):
            save_snapshot(name, cfg)
            produced.append(name)
        elif name.startswith("sorted_"):
            base = None if ran_module6 else _latest_final_snapshot()
            save_snapshot(name, base if base is not None else cfg,
                          source="inherited-from-final" if base is not None else "run")
            produced.append(name)
    # Requirement tables as they were for this run (see req_archive.py).
    try:
        from . import req_archive
        if ran_module6:
            req_archive.archive_for(list(dict.fromkeys(produced)))
        else:
            for name in produced:
                req_archive.inherit_latest_final(name)
    except Exception:
        pass


def _latest_final_snapshot() -> dict | None:
    snaps = sorted(SNAP_DIR.glob("final_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in snaps:
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("cfg")
        except Exception:
            continue
    return None


# ------------------------------------------------------------ reconstruction
def _set_path(d: dict, path: str, value) -> bool:
    parts = path.split(".")
    cur = d
    for p in parts[:-1]:
        if not isinstance(cur, dict):
            return False
        cur = cur.setdefault(p, {})
    if not isinstance(cur, dict):
        return False
    if value is None:
        cur.pop(parts[-1], None)
    else:
        cur[parts[-1]] = value
    return True


def _is_list_summary(v) -> bool:
    return isinstance(v, str) and v.startswith("list(")


def reconstruct(current_cfg: dict, as_of: float) -> tuple[dict, int, list[str]]:
    cfg = copy.deepcopy(current_cfg)
    reverted, unreversible = 0, []
    for entry in logging_util.read_param_changes(limit=5000):   # newest first
        if entry.get("ts", 0) <= as_of:
            break
        for ch in entry.get("changes", []):
            if _is_list_summary(ch.get("from")) or _is_list_summary(ch.get("to")):
                unreversible.append(ch["path"])
                continue
            if _set_path(cfg, ch["path"], ch.get("from")):
                reverted += 1
    return cfg, reverted, sorted(set(unreversible))


def apply_to_current(file_name: str, file_mtime: float, current_cfg: dict) -> tuple[dict, list[dict], dict]:
    """Build the config that makes today's parameters match this result's.
    Only the sections the Parameters panel shows are replaced; hidden ones
    (the SQL `queries`) and sections newer than the snapshot are kept as-is.
    Returns (new_cfg, changes, info)."""
    r = config_for_file(file_name, file_mtime, current_cfg)
    new_cfg = copy.deepcopy(current_cfg)
    for k, v in r["cfg"].items():
        if k not in HIDDEN_SECTIONS:
            new_cfg[k] = copy.deepcopy(v)
    strip = lambda c: {k: v for k, v in c.items() if k not in HIDDEN_SECTIONS}
    changes = logging_util.diff_config(strip(current_cfg), strip(new_cfg))
    return new_cfg, changes, r


# ------------------------------------------------------------------ for the UI
def _compact(v) -> str:
    s = json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= 400 else s[:400] + "…"


def _rows(d, prefix: str = "") -> list[dict]:
    out = []
    for k, v in (d or {}).items():
        path = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            out.extend(_rows(v, path))
        elif isinstance(v, list):
            if all(isinstance(x, (str, int, float, bool)) or x is None for x in v):
                out.append({"path": path, "value": ", ".join(str(x) for x in v) or "(empty)"})
            else:
                for i, x in enumerate(v, start=1):
                    out.append({"path": f"{path}[{i}]", "value": _compact(x)})
        else:
            out.append({"path": path, "value": "" if v is None else str(v)})
    return out


def config_for_file(file_name: str, file_mtime: float, current_cfg: dict) -> dict:
    """{cfg, exact, snapshot_at, reverted, unreversible} for one result file."""
    p = _snap_path(file_name)
    if p.exists():
        try:
            blob = json.loads(p.read_text(encoding="utf-8"))
            return {"cfg": blob["cfg"], "exact": True, "snapshot_at": blob.get("saved_at"),
                    "reverted": 0, "unreversible": []}
        except Exception:
            pass
    cfg, reverted, unrev = reconstruct(current_cfg, file_mtime)
    return {"cfg": cfg, "exact": False, "snapshot_at": None,
            "reverted": reverted, "unreversible": unrev}


def params_for_file(file_name: str, file_mtime: float, current_cfg: dict) -> dict:
    r = config_for_file(file_name, file_mtime, current_cfg)
    cfg, exact, saved_at = r["cfg"], r["exact"], r["snapshot_at"]
    reverted, unrev = r["reverted"], r["unreversible"]

    sections = []
    for key in sorted(cfg):
        if key in HIDDEN_SECTIONS:
            continue
        v = cfg[key]
        sec = {"key": key,
               "enabled": v.get("enabled") if isinstance(v, dict) else None,
               "label": v.get("label") if isinstance(v, dict) else None,
               "rows": _rows(v if isinstance(v, dict) else {key: v})}
        sections.append(sec)

    changed = logging_util.diff_config(
        {k: v for k, v in cfg.items() if k not in HIDDEN_SECTIONS},
        {k: v for k, v in current_cfg.items() if k not in HIDDEN_SECTIONS})
    return {
        "file": file_name, "exact": exact, "file_mtime": file_mtime,
        "snapshot_at": saved_at, "reverted_changes": reverted,
        "unreversible": unrev, "sections": sections,
        "changed_since": [{"path": c["path"], "then": c["from"], "now": c["to"]} for c in changed],
    }
