"""Option Listing — the AW26 Pre-Winter colour-distribution pipeline, hosted
inside Allocation.

The step scripts (00 download -> 02 GRC -> 03 REQ -> 07 sell-through -> 08
eligibility -> 04 engine -> 05 summary -> 06 audit) live unchanged in
<project>/option_listing/ and are run as subprocesses, so their results are the
same as when they were run by hand. This module is the Flask side:

  * a single-job runner (start / poll / cancel) with a live log
  * the tunable parameters (option_listing/ol_params.json + params_schema.py)
  * the colour-grid xlsx editor
  * output file listing / download / per-day ZIP
  * the KPI dashboard computed from ColourDist_Final_<date>.csv

Everything it writes goes to output/option_listing/.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd

import config
from . import logging_util

OL_DIR = config.BASE_DIR / "option_listing"
OUT_DIR = config.OUTPUT_DIR / "option_listing"
LOG_DIR = OUT_DIR / "logs"
GRID_PATH = OL_DIR / "TABLE_COLOUR_DISTRIBUTION_GRID.xlsx"
for _d in (OUT_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# params_schema.py is shared with the step scripts. It's loaded by path under a
# private name because the option_listing folder also holds a pipeline_config.py
# that must not shadow anything in this app.
_spec = importlib.util.spec_from_file_location("ol_params_schema", OL_DIR / "params_schema.py")
params_schema = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(params_schema)

_qspec = importlib.util.spec_from_file_location("ol_queries_mod", OL_DIR / "ol_queries.py")
ol_queries = importlib.util.module_from_spec(_qspec)
_qspec.loader.exec_module(ol_queries)

# ------------------------------------------------------------------ steps ----
STEPS: dict[str, dict] = {
    "00": {"file": "00_DOWNLOAD_ALL.py", "label": "Download from Oracle", "oracle": True,
           "desc": "GRC / REQ / SALE / ART_GRID / PREPACK / STORE_MASTER / MC_REQ / COLOR_FAMILY / previous allocation"},
    "02": {"file": "02_PROCESS_GRC.py", "label": "Process GRC", "oracle": False,
           "desc": "Dispatch / hold split per supply phase (report files only; step 04 reads GRC_RAW)"},
    "03": {"file": "03_PROCESS_REQ.py", "label": "Process REQ", "oracle": False,
           "desc": "Clean store REQ, sale-floor adjustment, size-group gap reconstruction"},
    "07": {"file": "07_SELLTHROUGH_ANALYSIS.py", "label": "Last-year sell-through", "oracle": True,
           "desc": "Store x department x colour sell-through for the trailing 12 months"},
    "08": {"file": "08_LISTING_ELIGIBILITY.py", "label": "Listing eligibility", "oracle": False,
           "desc": "Sell-through -> Y / CONDITIONAL / N per colour (feeds colour ranking in step 04)"},
    "04": {"file": "04_COLOUR_DISTRIBUTION.py", "label": "Colour distribution engine", "oracle": False,
           "desc": "The allocation engine: store x colour quantities, LIST_Tag, round-robin reclaim"},
    "05": {"file": "05_SUMMARY_EXCEL.py", "label": "Summary workbook", "oracle": False,
           "desc": "Management summary Excel (6 sheets)"},
    "06": {"file": "06_AUDIT.py", "label": "Audit", "oracle": False,
           "desc": "Self-audit of the result against every rule (checks A1-A9)"},
}
ORDER = ["00", "02", "03", "07", "08", "04", "05", "06"]

# File-name prefix -> producing step (for the Files page).
_PREFIX_STEP = [
    ("GRC_RAW", "00"), ("REQ_RAW", "00"), ("SALE_RAW", "00"), ("LY_SALE_RAW", "00"),
    ("ART_GRID", "00"), ("PREPACK_AVG", "00"), ("STORE_MASTER", "00"), ("COLOR_FAMILY", "00"),
    ("MC_REQ_APPS", "00"), ("PREV_ALLOCATION", "00"), ("PPO_RAW", "00"),
    ("GRC_Detail_WithStore", "02"), ("GRC_Detail", "02"), ("GRC_Summary", "02"), ("GRC_ConceptColor", "02"),
    ("REQ_Detail", "03"), ("REQ_Summary", "03"), ("SZ_GAP_Recon", "03"),
    ("SellThrough", "07"), ("Listing_Eligibility", "08"),
    ("ColourDist_Final", "04"), ("RoundRobin_Log", "04"),
    ("AW26_Allocation_Summary", "05"), ("AW26_Audit", "06"),
]
_DATE_RE = re.compile(r"_(\d{8})\.[A-Za-z0-9]+$")


def _step_of(name: str) -> str | None:
    for prefix, step in _PREFIX_STEP:
        if name.startswith(prefix + "_"):
            return step
    return None


# ----------------------------------------------------------------- params ----
def get_params() -> dict:
    return {
        "values": params_schema.load_params(),
        "defaults": params_schema.defaults(),
        "schema": params_schema.schema_for_ui(),
        "group_help": params_schema.group_help(),
    }


def save_params(new: dict, source: str = "ol-ui") -> dict:
    """Validate and persist. Raises ValueError with a readable message."""
    old = params_schema.load_params()
    params_schema.save_params(new)                       # validates first
    cur = params_schema.load_params()
    logging_util.log_config_change({"option_listing": old}, {"option_listing": cur}, source=source)
    return cur


def reset_params(source: str = "ol-ui-reset") -> dict:
    old = params_schema.load_params()
    cur = params_schema.defaults()
    params_schema.save_params(cur)
    logging_util.log_config_change({"option_listing": old}, {"option_listing": cur}, source=source)
    return cur


def params_for_stats() -> tuple[dict, dict]:
    """(current, default) trees for the 'Most changed parameters' page."""
    cur_q = ol_queries.current()
    grid_def = {}
    return ({"option_listing": params_schema.load_params(),
             "option_listing_queries": {k: v["sql"] for k, v in cur_q.items()},
             "option_listing_grid": _grid_dict()},
            {"option_listing": params_schema.defaults(),
             "option_listing_queries": {k: v["default_sql"] for k, v in cur_q.items()},
             "option_listing_grid": grid_def})


# ---------------------------------------------------------------- queries ----
def queries_get() -> dict:
    cur = ol_queries.current()
    return {"queries": [{"key": k, **v} for k, v in cur.items()],
            "steps": {k: STEPS[k]["label"] for k in ("00", "07")}}


def _queries_log(key: str, old_sql: str, new_sql: str, source: str) -> None:
    logging_util.log_config_change({"option_listing_queries": {key: old_sql}},
                                   {"option_listing_queries": {key: new_sql}}, source=source)


def query_save(key: str, sql: str) -> None:
    before = ol_queries.current().get(key)
    if before is None:
        raise ValueError(f"unknown query '{key}'")
    ol_queries.save_override(key, sql)                   # validates
    after = ol_queries.current()[key]["sql"]
    _queries_log(key, before["sql"], after, "ol-ui")


def query_reset(key: str) -> None:
    before = ol_queries.current().get(key)
    if before is None:
        raise ValueError(f"unknown query '{key}'")
    ol_queries.reset(key)
    _queries_log(key, before["sql"], before["default_sql"], "ol-ui-reset")


def _preview_values() -> dict:
    """Stand-in values for the run-time placeholders when previewing a query."""
    from datetime import timedelta
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    lwd = today - timedelta(days=1)
    if lwd.weekday() == 6:                               # warehouse closed on Sunday
        lwd -= timedelta(days=1)
    grc = f"TRUNC(ENTRY_DATE) = DATE '{lwd:%Y-%m-%d}'"
    end = today - timedelta(days=1)
    return {
        "sale_date_filter": grc.replace("ENTRY_DATE", "TRUNC(BILLDATE)"),
        "ly_sale_date_filter": f"TRUNC(BILLDATE) >= DATE '2024-01-01' AND TRUNC(BILLDATE) <= DATE '{end:%Y-%m-%d}'",
        "_window_from": (end - timedelta(days=360)).strftime("%Y-%m-%d"),
        "_window_to": end.strftime("%Y-%m-%d"),
        "attr1_filter": "PREWINTER", "season_clause": "",
    }


def query_preview(key: str, sql: str | None = None) -> dict:
    """First 10 rows of a query (the saved one, or `sql` as currently typed)."""
    spec = ol_queries.defaults().get(key)
    if spec is None:
        raise ValueError(f"unknown query '{key}'")
    text = sql if sql is not None else ol_queries.current()[key]["sql"]
    problems = ol_queries.check_sql(text, spec["vars"])
    if problems:
        raise ValueError("; ".join(problems))
    vals = _preview_values()
    for name in spec["vars"]:
        text = text.replace("{" + name + "}", str(vals.get(name, "")))
    from .data_source import _db_query
    t0 = time.time()
    df = _db_query(f"SELECT * FROM ({text}) WHERE ROWNUM <= 10")
    return {"columns": list(df.columns), "rows": df.astype(str).values.tolist(),
            "seconds": round(time.time() - t0, 1), "placeholders": {k: vals[k] for k in spec["vars"] if k in vals}}


# ----------------------------------------------------------------- runner ----
_LOCK = threading.Lock()
_JOB: dict | None = None            # the current (or most recent) job
MAX_LOG_LINES = 30000


class JobBusy(RuntimeError):
    pass


def _download_args(o: dict) -> list[str]:
    scope = o.get("scope", "auto")
    args: list[str] = []
    if scope == "days" and o.get("days"):
        args += ["--days", str(int(o["days"]))]
    elif scope == "date" and o.get("date"):
        args += ["--date", re.sub(r"\D", "", str(o["date"]))]
    elif scope == "range" and o.get("from_date") and o.get("to_date"):
        args += ["--from-date", str(o["from_date"]), "--to-date", str(o["to_date"])]
    if o.get("ppo"):
        args.append("--ppo")
    return args


def _step_args(step: str, o: dict, planned_ratio: float) -> list[str]:
    ratio = o.get("dispatch_ratio")
    if step == "00":
        return _download_args(o)
    if step == "04":
        a: list[str] = []
        if ratio not in (None, ""):
            a += ["--dispatch-ratio", str(float(ratio))]
        if o.get("strategy") in ("concentrate", "fair_share"):
            a += ["--strategy", o["strategy"]]
        if str(o.get("department") or "").strip():
            a += ["--department", str(o["department"]).strip()]
        return a
    if step == "06":
        # The audit's A7 check needs the same ratio the engine used.
        r = float(ratio) if ratio not in (None, "") else planned_ratio
        return ["--dispatch-ratio", str(r)]
    return []


def _env() -> dict:
    env = dict(os.environ)
    env.update({
        "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
        "OL_OUTPUT_DIR": str(OUT_DIR),
        "ORACLE_USER": config.ORACLE_USER, "ORACLE_PASSWORD": config.ORACLE_PASSWORD,
        "ORACLE_PASS": config.ORACLE_PASSWORD, "ORACLE_DSN": config.ORACLE_DSN,
        "ORACLE_CLIENT_LIB_DIR": getattr(config, "ORACLE_CLIENT_LIB_DIR", "") or "",
    })
    return env


def start_job(step_ids: list[str], options: dict | None = None) -> str:
    global _JOB
    options = options or {}
    steps = [s for s in ORDER if s in set(step_ids)]       # pipeline order, whatever was picked
    if not steps:
        raise ValueError("no valid steps selected")
    with _LOCK:
        if _JOB and _JOB["status"] == "running":
            raise JobBusy("An Option Listing run is already in progress.")
        job = {
            "id": uuid.uuid4().hex[:10], "status": "running", "started": time.time(), "finished": None,
            "steps": [{"id": s, "label": STEPS[s]["label"], "file": STEPS[s]["file"], "status": "pending",
                       "started": None, "duration": None, "rc": None} for s in steps],
            "log": [], "log_total": 0, "options": options, "files": [], "error": None,
            "cancel": threading.Event(), "proc": None,
        }
        _JOB = job
    from . import ol_results
    ol_results.save_snapshot(job)
    threading.Thread(target=_run_job, args=(job,), daemon=True).start()
    return job["id"]


def _log(job: dict, line: str) -> None:
    job["log"].append(line)
    job["log_total"] += 1
    if len(job["log"]) > MAX_LOG_LINES:
        del job["log"][: len(job["log"]) - MAX_LOG_LINES]
    fh = job.get("fh")
    if fh:
        try:
            fh.write(line + "\n")
            fh.flush()
        except Exception:
            pass


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=15)
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _run_job(job: dict) -> None:
    ids = [s["id"] for s in job["steps"]]
    started_at = logging_util.log_run_start(
        job["id"], kind="option_listing", target=",".join(ids),
        name="Option Listing " + " → ".join(ids), params=job["options"])
    log_path = LOG_DIR / f"run_{datetime.fromtimestamp(job['started']):%Y%m%d_%H%M%S}.log"
    try:
        job["fh"] = log_path.open("w", encoding="utf-8")
    except Exception:
        job["fh"] = None
    planned_ratio = params_schema.load_params()["dispatch_ratio_by_phase"]["PLANNED"]
    env = _env()
    try:
        for st in job["steps"]:
            if job["cancel"].is_set():
                st["status"] = "skipped"
                continue
            spec = STEPS[st["id"]]
            args = _step_args(st["id"], job["options"], planned_ratio)
            cmd = [sys.executable, "-u", str(OL_DIR / spec["file"]), *args]
            _log(job, "=" * 70)
            _log(job, f"STEP {st['id']} — {spec['file']}  {' '.join(args)}".rstrip())
            _log(job, "=" * 70)
            st["status"], st["started"] = "running", time.time()
            proc = subprocess.Popen(
                cmd, cwd=str(OL_DIR), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            job["proc"] = proc

            def _pump(p=proc):
                for ln in p.stdout:
                    _log(job, ln.rstrip("\r\n"))
            t = threading.Thread(target=_pump, daemon=True)
            t.start()
            while proc.poll() is None:
                if job["cancel"].is_set():
                    _kill_tree(proc)
                    break
                time.sleep(0.25)
            proc.wait()
            t.join(timeout=5)
            st["rc"], st["duration"] = proc.returncode, round(time.time() - st["started"], 1)
            job["proc"] = None
            if job["cancel"].is_set():
                st["status"] = "cancelled"
                _log(job, f"⛔ Step {st['id']} cancelled")
                break
            if proc.returncode != 0:
                st["status"] = "error"
                job["error"] = f"Step {st['id']} ({spec['file']}) failed with exit code {proc.returncode}"
                _log(job, f"✖ {job['error']} — stopping the sequence")
                break
            st["status"] = "done"
            _log(job, f"✔ Step {st['id']} finished in {st['duration']}s")
        for st in job["steps"]:
            if st["status"] == "pending":
                st["status"] = "skipped"
    except Exception as e:                                   # runner bug, not a step failure
        job["error"] = f"{type(e).__name__}: {e}"
        _log(job, f"✖ runner error: {job['error']}")
    finally:
        job["files"] = _files_since(job["started"])
        if job["cancel"].is_set():
            job["status"] = "cancelled"
        elif job["error"]:
            job["status"] = "error"
        else:
            job["status"] = "done"
        job["finished"] = time.time()
        if job.get("fh"):
            try:
                job["fh"].close()
            except Exception:
                pass
        job["log_file"] = log_path.name
        try:
            from . import ol_results
            ol_results.finish_snapshot(job)
        except Exception:
            pass
        files = [{"name": f["name"], "rows": None} for f in job["files"]]
        if job["status"] == "done":
            logging_util.log_run_finish(job["id"], "option_listing", ",".join(ids),
                                        "Option Listing", job["options"], started_at, files)
        else:
            logging_util.log_run_error(job["id"], "option_listing", ",".join(ids), "Option Listing",
                                       job["options"], started_at,
                                       job["error"] or f"{job['status']}")


def cancel_job() -> bool:
    job = _JOB
    if not job or job["status"] != "running":
        return False
    job["cancel"].set()
    proc = job.get("proc")
    if proc:
        _kill_tree(proc)
    return True


def job_state(since: int = 0) -> dict:
    """Poll payload. `since` = how many log lines the client already has
    (counted over the whole run, so it survives the 30k-line rolling window)."""
    job = _JOB
    if not job:
        return {"job": None}
    total = job["log_total"]
    have = len(job["log"])
    first_idx = total - have                              # absolute index of log[0]
    start = max(since, first_idx) - first_idx
    return {"job": {
        "id": job["id"], "status": job["status"], "started": job["started"], "finished": job["finished"],
        "elapsed": round((job["finished"] or time.time()) - job["started"], 1),
        "steps": [{k: v for k, v in s.items()} for s in job["steps"]],
        "options": job["options"], "error": job["error"], "files": job["files"],
        "log_file": job.get("log_file"),
        "log": job["log"][start:], "log_from": first_idx + start, "log_total": total,
    }}


# ------------------------------------------------------------------ files ----
def _files_since(ts: float) -> list[dict]:
    out = []
    for f in OUT_DIR.iterdir():
        if f.is_file() and f.stat().st_mtime >= ts - 1:
            out.append({"name": f.name, "size": f.stat().st_size, "step": _step_of(f.name)})
    out.sort(key=lambda x: x["name"])
    return out


def list_files() -> dict:
    rows, dates = [], set()
    for f in OUT_DIR.iterdir():
        if not f.is_file():
            continue
        s = f.stat()
        m = _DATE_RE.search(f.name)
        d = m.group(1) if m else ""
        if d:
            dates.add(d)
        rows.append({"name": f.name, "size": s.st_size, "mtime": s.st_mtime,
                     "date": d, "step": _step_of(f.name)})
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    warnings = _output_warnings()
    return {"files": rows, "dates": sorted(dates, reverse=True), "warnings": warnings,
            "folder": str(OUT_DIR)}


def _output_warnings() -> list[str]:
    """Cheap sanity check on the engine output: a ColourDist_Final far smaller
    than its neighbours usually means a failed or empty run (known issue I7)."""
    finals = sorted(OUT_DIR.glob("ColourDist_Final_????????.csv"))
    sizes = [(f.name, f.stat().st_size) for f in finals]
    if len(sizes) < 3:
        return []
    med = sorted(s for _, s in sizes)[len(sizes) // 2]
    return [f"{n} is only {s / 1048576:.1f} MB (typical {med / 1048576:.0f} MB) — looks like a failed or empty run"
            for n, s in sizes if med and s < med * 0.1]


def resolve_file(name: str) -> Path | None:
    if not name or Path(name).name != name:
        return None
    p = OUT_DIR / name
    return p if p.is_file() else None


def zip_for_date(date: str) -> Path | None:
    if not re.fullmatch(r"\d{8}", date or ""):
        return None
    files = [f for f in OUT_DIR.iterdir() if f.is_file() and f"_{date}." in f.name]
    if not files:
        return None
    tmp = tempfile.NamedTemporaryFile(prefix=f"option_listing_{date}_", suffix=".zip", delete=False)
    tmp.close()
    with zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, arcname=f.name)
    return Path(tmp.name)


# ------------------------------------------------------------------- grid ----
def grid_get() -> dict:
    raw = pd.read_excel(GRID_PATH, sheet_name="Sheet1", header=None, dtype=object)
    header = [str(x) for x in raw.iloc[0].tolist()]
    rows = []
    for _, r in raw.iloc[1:].iterrows():
        rows.append([str(r.iloc[0])] + [int(float(x)) if str(x).strip() not in ("", "nan") else 0
                                         for x in r.iloc[1:].tolist()])
    return {"header": header, "grades": header[1:], "rows": rows, "path": str(GRID_PATH)}


def _grid_dict() -> dict:
    g = grid_get()
    return {r[0]: dict(zip(g["grades"], r[1:])) for r in g["rows"]}


def grid_save(rows: list[list], source: str = "ol-ui") -> dict:
    before = _grid_dict()
    out = _grid_save(rows)
    logging_util.log_config_change({"option_listing_grid": before}, {"option_listing_grid": _grid_dict()}, source=source)
    return out


def _grid_save(rows: list[list]) -> dict:
    cur = grid_get()
    n = len(cur["header"])
    body = []
    seen = set()
    for i, r in enumerate(rows):
        if len(r) != n:
            raise ValueError(f"row {i + 1}: expected {n} cells, got {len(r)}")
        label = str(r[0]).strip()
        if not label:
            raise ValueError(f"row {i + 1}: colour count is empty")
        if label in seen:
            raise ValueError(f"colour count '{label}' appears twice")
        seen.add(label)
        caps = []
        for g, v in zip(cur["header"][1:], r[1:]):
            try:
                iv = int(float(v))
            except (TypeError, ValueError):
                raise ValueError(f"row '{label}', grade {g}: '{v}' is not a number")
            if iv < 0:
                raise ValueError(f"row '{label}', grade {g}: cap cannot be negative")
            caps.append(iv)
        # "20+" must stay text; plain counts go back as numbers like the original file.
        body.append([int(label) if label.isdigit() else label] + caps)
    if not body:
        raise ValueError("the grid needs at least one row")
    out = pd.DataFrame([cur["header"]] + body)
    bak = GRID_PATH.with_suffix(".xlsx.bak")
    try:
        bak.write_bytes(GRID_PATH.read_bytes())
    except Exception:
        pass
    tmp = GRID_PATH.with_name("_grid_tmp.xlsx")
    out.to_excel(tmp, sheet_name="Sheet1", header=False, index=False)
    tmp.replace(GRID_PATH)
    return grid_get()


# -------------------------------------------------------------- dashboard ----
_DASH_CACHE: dict = {}
_DASH_COLS = ["store", "store_grade", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "MRP", "SZ_GRP", "concept_new", "color", "colour_family",
              "grc_qty", "supply_phase", "store_MRP_req", "Final_allocate_qty", "LIST_Tag", "Is_Frozen",
              "Alloc_Remark"]


def _yes(s: pd.Series) -> pd.Series:
    return s.astype(str).str.strip().str.upper().isin(["YES", "TRUE", "Y", "1"])


def dashboard(date: str | None = None) -> dict:
    finals = sorted(OUT_DIR.glob("ColourDist_Final_????????.csv"))
    if not finals:
        return {"available": False, "message": "No ColourDist_Final file yet — run the pipeline first."}
    if date:
        path = OUT_DIR / f"ColourDist_Final_{date}.csv"
        if not path.is_file():
            return {"available": False, "message": f"No ColourDist_Final for {date}."}
    else:
        path = finals[-1]
    key = (path.name, path.stat().st_mtime, path.stat().st_size)
    if _DASH_CACHE.get("key") == key:
        return _DASH_CACHE["data"]

    cols = pd.read_csv(path, nrows=0).columns
    use = [c for c in _DASH_COLS if c in cols]
    num = {c: "float64" for c in ("grc_qty", "store_MRP_req", "Final_allocate_qty") if c in use}
    strs = {c: "str" for c in use if c not in num}
    df = pd.read_csv(path, usecols=use, dtype={**num, **strs}, low_memory=False)
    for c in num:
        df[c] = df[c].fillna(0)
    min_fill = params_schema.load_params()["min_fill_rate"]

    alloc, req = df["Final_allocate_qty"], df["store_MRP_req"]
    total_units = int(alloc.sum())
    grc_total = float(df[["concept_new", "color", "grc_qty"]].drop_duplicates()["grc_qty"].sum()) \
        if {"concept_new", "color"} <= set(df.columns) else 0.0
    listed = _yes(df["LIST_Tag"]) if "LIST_Tag" in df else pd.Series(False, index=df.index)
    frozen = _yes(df["Is_Frozen"]) if "Is_Frozen" in df else pd.Series(False, index=df.index)
    kpis = {
        "rows": int(len(df)), "units": total_units,
        "stores": int(df["store"].nunique()), "articles": int(df["ARTICLE_NAME"].nunique()),
        "concepts": int(df["concept_new"].nunique()),
        "grc_units": int(grc_total), "utilisation_pct": round(total_units / grc_total * 100, 1) if grc_total else 0,
        "listed_rows": int(listed.sum()), "listed_units": int(alloc[listed].sum()),
        "frozen_units": int(alloc[frozen].sum()), "new_units": int(alloc[~frozen].sum()),
    }

    # store_MRP_req is one budget per store x article x MRP x size group x display
    # that is repeated on every colour row, so it must be counted once per budget.
    budget_key = [c for c in ("store", "ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE", "supply_phase") if c in df.columns]
    budgets = df.drop_duplicates(budget_key)

    def grp(by: str, top: int | None = None, order=None) -> list[dict]:
        if by not in df.columns:
            return []
        g = (df.groupby(by, dropna=False)
               .agg(stores=("store", "nunique"), alloc=("Final_allocate_qty", "sum")).reset_index())
        if by == "colour_family":                       # a colour-level split has no requirement of its own
            g["req"] = 0
        else:
            g = g.merge(budgets.groupby(by, dropna=False)["store_MRP_req"].sum().rename("req").reset_index(),
                        on=by, how="left")
            g["req"] = g["req"].fillna(0)
        g[by] = g[by].fillna("(blank)")
        g["fill_pct"] = (g["alloc"] / g["req"].clip(lower=1) * 100).round(1)
        if order:
            g["_o"] = g[by].map({k: i for i, k in enumerate(order)}).fillna(len(order))
            g = g.sort_values(["_o", by]).drop(columns="_o")
        else:
            g = g.sort_values("alloc", ascending=False)
        if top:
            g = g.head(top)
        return [{"name": str(r[by]), "stores": int(r["stores"]), "req": int(r["req"]),
                 "alloc": int(r["alloc"]), "fill_pct": float(r["fill_pct"])} for _, r in g.iterrows()]

    sf = (df.groupby(["store", "store_grade"], dropna=False)["Final_allocate_qty"].sum().rename("alloc").reset_index()
            .merge(budgets.groupby(["store", "store_grade"], dropna=False)["store_MRP_req"].sum().rename("req").reset_index(),
                   on=["store", "store_grade"], how="left"))
    sf["fill_pct"] = (sf["alloc"] / sf["req"].clip(lower=1) * 100)
    edges = list(range(0, 101, 10)) + [10**9]
    labels = [f"{a}-{b}%" for a, b in zip(edges[:-2], edges[1:-1])] + ["100%+"]
    hist = pd.cut(sf["fill_pct"], bins=[-1] + edges[1:-1] + [10**9], labels=labels, right=False)
    hist_rows = [{"bucket": str(k), "stores": int(v)} for k, v in hist.value_counts().sort_index().items()]
    below = sf[sf["fill_pct"] < min_fill * 100].sort_values("fill_pct")
    below_rows = [{"store": r["store"], "grade": str(r["store_grade"]), "req": int(r["req"]),
                   "alloc": int(r["alloc"]), "fill_pct": round(float(r["fill_pct"]), 1)}
                  for _, r in below.head(150).iterrows()]

    remarks = []
    if "Alloc_Remark" in df:
        norm = df["Alloc_Remark"].fillna("").str.replace(r"\d[\d,\.]*", "#", regex=True).str.slice(0, 90)
        rg = (pd.DataFrame({"remark": norm, "alloc": alloc})
              .groupby("remark").agg(rows=("alloc", "size"), units=("alloc", "sum"))
              .sort_values("rows", ascending=False).head(12).reset_index())
        remarks = [{"remark": r["remark"] or "(blank)", "rows": int(r["rows"]), "units": int(r["units"])}
                   for _, r in rg.iterrows()]

    data = {
        "available": True, "file": path.name, "date": path.name[-12:-4], "kpis": kpis, "min_fill_pct": min_fill * 100,
        "by_grade": grp("store_grade", order=["A+", "A", "B+", "B", "C", "D"]),
        "by_department": grp("DEPARTMENT", top=25), "by_family": grp("colour_family"),
        "by_phase": grp("supply_phase"), "fill_hist": hist_rows,
        "below_min": below_rows, "below_min_total": int(len(below)), "remarks": remarks,
        "warnings": _output_warnings(),
        "dates": sorted({p.name[-12:-4] for p in finals}, reverse=True),
    }
    _DASH_CACHE["key"], _DASH_CACHE["data"] = key, data
    return data
