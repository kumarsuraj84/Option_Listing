"""Append-only JSONL logs for pipeline activity.

Two logs:
  - output/logs/runs.jsonl    — every module run and engine fast re-run,
                                success or failure, with timestamps, params,
                                output file names + row counts, and duration.
  - output/logs/params.jsonl  — every pipeline_config.json save, as a diff
                                against the previous saved config so each
                                entry is small and tells a clear story
                                ("sparky_rules.pbs_multiplier: 45 → 90").

Logs are appended lazily; the UI reads them (newest-first) via the
/api/logs/* routes. Writing is wrapped in try/except so a logging failure
can never break a run or a config save.
"""
from __future__ import annotations
from pathlib import Path
from datetime import datetime
import json
import time

import config as app_config

LOG_DIR = app_config.OUTPUT_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

RUNS_PATH = LOG_DIR / "runs.jsonl"
PARAMS_PATH = LOG_DIR / "params.jsonl"


def _append(path: Path, entry: dict) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, default=str) + "\n")


def _read(path: Path, limit: int) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    entries = []
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            entries.append(json.loads(ln))
        except Exception:
            continue
    # Newest first — JSONL is written append-only (oldest first).
    return list(reversed(entries))[:limit]


# ================================================================= RUN LOG ===
def log_run_start(job_id: str, kind: str, target: str, name: str,
                  params: dict) -> float:
    """Record a run has started. Returns the started_at wall-clock timestamp,
    which the matching log_run_finish/log_run_error call passes back in."""
    ts = time.time()
    try:
        _append(RUNS_PATH, {
            "event": "start", "ts": ts,
            "job_id": job_id, "kind": kind, "target": target, "name": name,
            "params": params or {},
        })
    except Exception:
        pass
    return ts


def log_run_finish(job_id: str, kind: str, target: str, name: str,
                   params: dict, started_at: float,
                   files: list[dict] | None) -> None:
    try:
        now = time.time()
        files = files or []
        _append(RUNS_PATH, {
            "event": "finish", "ts": now, "started_at": started_at,
            "duration_s": round(now - started_at, 2),
            "job_id": job_id, "kind": kind, "target": target, "name": name,
            "params": params or {},
            "status": "ok",
            "files": [{"name": f.get("name"), "rows": f.get("rows")} for f in files],
        })
    except Exception:
        pass


def log_run_error(job_id: str, kind: str, target: str, name: str,
                  params: dict, started_at: float, error: str) -> None:
    try:
        now = time.time()
        _append(RUNS_PATH, {
            "event": "finish", "ts": now, "started_at": started_at,
            "duration_s": round(now - started_at, 2),
            "job_id": job_id, "kind": kind, "target": target, "name": name,
            "params": params or {}, "status": "error",
            "error": (error or "")[:400],
        })
    except Exception:
        pass


def read_runs(limit: int = 200) -> list[dict]:
    """Only 'finish' events — one row per completed run."""
    out = []
    for e in _read(RUNS_PATH, limit=limit * 2):
        if e.get("event") == "finish":
            out.append(e)
        if len(out) >= limit:
            break
    return out


# =============================================================== PARAM LOG ===
def _flatten(d, prefix: str = "") -> dict:
    """Flatten nested dicts to {dotted.path: scalar_or_json_summary}.
    Lists are summarized with len() so a rule add/remove shows up as a change
    without exploding every rule's contents into the diff."""
    out = {}
    for k, v in (d or {}).items():
        key = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            out.update(_flatten(v, key))
        elif isinstance(v, list):
            # Record both the length and a shallow content fingerprint so the
            # diff catches structural changes without dumping every element.
            try:
                content = json.dumps(v, sort_keys=True, default=str)
            except Exception:
                content = f"<{len(v)} items>"
            out[key] = f"list({len(v)}) · {content[:120]}" + ("…" if len(content) > 120 else "")
        elif isinstance(v, (str, int, float, bool)) or v is None:
            out[key] = v
    return out


def diff_config(old: dict, new: dict) -> list[dict]:
    """Scalar + list-shape leaf changes between two configs."""
    old_flat = _flatten(old or {})
    new_flat = _flatten(new or {})
    changes = []
    for k in sorted(set(old_flat) | set(new_flat)):
        o = old_flat.get(k)
        n = new_flat.get(k)
        if o != n:
            changes.append({"path": k, "from": o, "to": n})
    return changes


def log_config_change(old_cfg: dict, new_cfg: dict,
                      source: str = "ui") -> int:
    """Record only the diff. Returns the number of changed leaves (0 if
    nothing actually changed — in which case nothing is written)."""
    try:
        changes = diff_config(old_cfg, new_cfg)
        if not changes:
            return 0
        _append(PARAMS_PATH, {
            "ts": time.time(), "source": source,
            "n_changes": len(changes),
            "changes": changes,
        })
        return len(changes)
    except Exception:
        return 0


def read_param_changes(limit: int = 200) -> list[dict]:
    return _read(PARAMS_PATH, limit=limit)


def param_stats(current_cfg: dict, default_cfg: dict, days: int | None = None) -> dict:
    """Which parameters get changed the most. Aggregates params.jsonl per
    parameter path: how often, how many distinct values, how often a value went
    back to one it already had, when last, plus the live and default value."""
    entries = list(reversed(read_param_changes(limit=100000)))      # oldest first
    cutoff = time.time() - days * 86400 if days else None
    cur, dft = _flatten(current_cfg or {}), _flatten(default_cfg or {})
    stats: dict[str, dict] = {}
    saves = total = 0
    for e in entries:
        ts = e.get("ts", 0)
        if cutoff and ts < cutoff:
            continue
        saves += 1
        src = str(e.get("source", "ui"))
        for ch in e.get("changes", []):
            path = ch.get("path", "?")
            s = stats.setdefault(path, {"path": path, "count": 0, "restores": 0, "reverts": 0,
                                        "first_ts": ts, "seen": [], "history": []})
            if not s["seen"]:
                s["seen"].append(ch.get("from"))
            if ch.get("to") in s["seen"]:
                s["reverts"] += 1
            else:
                s["seen"].append(ch.get("to"))
            s["count"] += 1
            s["restores"] += src.startswith("restore:")
            s["last_ts"] = ts
            s["history"].append({"ts": ts, "from": ch.get("from"), "to": ch.get("to"), "source": src})
            total += 1
    rows = []
    for s in stats.values():
        path = s["path"]
        rows.append({
            "path": path, "section": path.split(".")[0],
            "count": s["count"], "restores": s["restores"], "reverts": s["reverts"],
            "distinct_values": len(s["seen"]), "first_ts": s["first_ts"], "last_ts": s["last_ts"],
            "current": cur.get(path), "default": dft.get(path),
            "is_list": isinstance(cur.get(path), str) and str(cur.get(path)).startswith("list("),
            "history": list(reversed(s["history"]))[:12],
        })
    rows.sort(key=lambda r: (-r["count"], -r["last_ts"]))
    by_section: dict[str, int] = {}
    for r in rows:
        by_section[r["section"]] = by_section.get(r["section"], 0) + r["count"]
    return {
        "days": days, "saves": saves, "total_changes": total, "parameters": rows,
        "sections": [{"section": k, "count": v} for k, v in sorted(by_section.items(), key=lambda kv: -kv[1])],
    }


# =========================================================== combined feed ===
def read_timeline(limit: int = 300) -> list[dict]:
    """Merge runs + param changes into one newest-first timeline. Each entry
    carries an `event` field ('run' | 'config'). Run entries keep their
    original `kind` ('module' | 'engine') so the UI can show the right icon."""
    merged: list[tuple[float, dict]] = []
    for e in read_runs(limit=limit):
        merged.append((e.get("ts", 0), {**e, "event": "run"}))
    for e in read_param_changes(limit=limit):
        merged.append((e.get("ts", 0), {**e, "event": "config"}))
    merged.sort(key=lambda t: t[0], reverse=True)
    return [m[1] for m in merged][:limit]


def format_ts(ts: float) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(ts)
