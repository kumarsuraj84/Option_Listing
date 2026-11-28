"""Generic job runner — one job per module invocation.

The old single-pipeline runner is replaced by a module-aware version.
Each job holds a Queue of SSE events plus the list of output files.

Cancellation is cooperative — a `threading.Event` on each job is checked
every time the module reports a step via emit(). On cancel the step raises
`CancelledError`, which _run / _run_engine catch and report as a cancel.
"""
from __future__ import annotations
from queue import Queue
from threading import Thread, Event
from pathlib import Path
import traceback
import uuid

from .modules import MODULES
from . import engines as engine_pkg
from . import logging_util
from . import snapshots


def _config_now() -> dict | None:
    try:
        from .pipeline_config import load_config
        return load_config()
    except Exception:
        return None


class CancelledError(Exception):
    """Raised by the wrapped emit() when the job's cancel event is set.
    Modules don't need to catch it — the runner's _run/_run_engine do."""


JOBS: dict[str, dict] = {}   # job_id -> {"queue": Queue, "files": list, "cancel": Event}


def start_module_job(module_id: str, **params) -> str:
    if module_id not in MODULES:
        raise ValueError(f"unknown module {module_id!r}")
    job_id = uuid.uuid4().hex[:12]
    q: Queue = Queue()
    JOBS[job_id] = {"queue": q, "files": [], "module": module_id, "cancel": Event()}
    t = Thread(target=_run, args=(job_id, module_id, params), daemon=True)
    JOBS[job_id]["thread"] = t
    t.start()
    return job_id


def start_engine_job(engine_key: str, **params) -> str:
    """Run one Module-1 rules engine (CAT6/SPARKY/BARCODE/…), then chain its
    needed downstream modules to produce a fresh final Excel. See
    pipeline/engines.py for the engine registry."""
    if engine_key not in engine_pkg.ENGINES:
        raise ValueError(f"unknown engine {engine_key!r}")
    job_id = uuid.uuid4().hex[:12]
    q: Queue = Queue()
    JOBS[job_id] = {"queue": q, "files": [], "engine": engine_key, "cancel": Event()}
    t = Thread(target=_run_engine, args=(job_id, engine_key, params), daemon=True)
    JOBS[job_id]["thread"] = t
    t.start()
    return job_id


def start_engines_job(engine_keys: list[str], **params) -> str:
    """Re-run several engines once each, then the downstream modules once."""
    job_id = uuid.uuid4().hex[:12]
    q: Queue = Queue()
    JOBS[job_id] = {"queue": q, "files": [], "engine": ",".join(engine_keys), "cancel": Event()}
    t = Thread(target=_run_engines, args=(job_id, engine_keys, params), daemon=True)
    JOBS[job_id]["thread"] = t
    t.start()
    return job_id


def _run_engines(job_id: str, engine_keys: list[str], params: dict):
    q = JOBS[job_id]["queue"]
    cancel = JOBS[job_id]["cancel"]
    names = ", ".join(engine_pkg.ENGINES[k]["label"] for k in engine_keys)
    title = f"Re-run {len(engine_keys)} engines → final Excel"
    target = ",".join(engine_keys)
    started_at = logging_util.log_run_start(job_id, kind="engine", target=target,
                                            name=title, params={"engines": engine_keys, **params})
    cfg_at_start = _config_now()
    try:
        q.put({"event": "start", "engine": target, "name": f"{title} ({names})"})
        emit = _emit_factory(q, cancel)
        files = engine_pkg.rerun_engines_chain(emit, engine_keys, **params)
        JOBS[job_id]["files"] = files or []
        if cfg_at_start is not None:
            snapshots.snapshot_outputs(files, cfg_at_start, started_at, ran_module6=True)
        q.put({"status": "finished", "engine": target,
               "files": [{"name": f["name"], "download": f"/download/{job_id}/{i}",
                          "rows": f.get("rows")} for i, f in enumerate(files or [])]})
        logging_util.log_run_finish(job_id, kind="engine", target=target, name=title,
                                    params={"engines": engine_keys, **params},
                                    started_at=started_at, files=files or [])
    except CancelledError as e:
        q.put({"status": "cancelled", "message": str(e)})
        logging_util.log_run_error(job_id, kind="engine", target=target, name=title,
                                   params={"engines": engine_keys}, started_at=started_at,
                                   error=f"cancelled: {e}")
    except Exception as e:
        q.put({"status": "error", "message": str(e), "traceback": traceback.format_exc()})
        logging_util.log_run_error(job_id, kind="engine", target=target, name=title,
                                   params={"engines": engine_keys}, started_at=started_at,
                                   error=str(e))
    finally:
        q.put({"status": "closed"})


def cancel_job(job_id: str) -> bool:
    """Request a running job to stop at its next emit(). Returns True if the
    job existed and the cancel was flagged (idempotent — safe to call twice)."""
    j = JOBS.get(job_id)
    if not j or "cancel" not in j:
        return False
    j["cancel"].set()
    return True


def get_queue(job_id: str) -> Queue | None:
    j = JOBS.get(job_id)
    return j["queue"] if j else None


def get_files(job_id: str) -> list[dict]:
    j = JOBS.get(job_id)
    return j["files"] if j else []


def _emit_factory(q: Queue, cancel: Event):
    """emit() is called between every pipeline substep. We piggy-back the
    cancel check on it: if the user hit Cancel, the next emit raises and the
    runner's except branch takes over — no module code needs to change."""
    def emit(step: int, name: str, status: str, **extra):
        if cancel.is_set():
            raise CancelledError(f"cancelled before step {step}: {name}")
        q.put({"step": step, "name": name, "status": status, **extra})
    return emit


def _run(job_id: str, module_id: str, params: dict):
    q = JOBS[job_id]["queue"]
    cancel = JOBS[job_id]["cancel"]
    mod = MODULES[module_id]
    started_at = logging_util.log_run_start(
        job_id, kind="module", target=module_id, name=mod["name"], params=params)
    cfg_at_start = _config_now()
    try:
        q.put({"event": "start", "module": module_id, "name": mod["name"]})
        emit = _emit_factory(q, cancel)
        files = mod["func"](emit, **params)
        JOBS[job_id]["files"] = files or []
        if module_id in ("6", "7") and cfg_at_start is not None:
            snapshots.snapshot_outputs(files, cfg_at_start, started_at, ran_module6=(module_id == "6"))
        q.put({"status": "finished",
               "module": module_id,
               "files": [{"name": f["name"], "download": f"/download/{job_id}/{i}",
                          "rows": f.get("rows")}
                         for i, f in enumerate(files or [])]})
        logging_util.log_run_finish(
            job_id, kind="module", target=module_id, name=mod["name"],
            params=params, started_at=started_at, files=files or [])
    except CancelledError as e:
        q.put({"status": "cancelled", "message": str(e)})
        logging_util.log_run_error(
            job_id, kind="module", target=module_id, name=mod["name"],
            params=params, started_at=started_at, error=f"cancelled: {e}")
    except Exception as e:
        tb = traceback.format_exc()
        q.put({"status": "error", "message": str(e), "traceback": tb})
        logging_util.log_run_error(
            job_id, kind="module", target=module_id, name=mod["name"],
            params=params, started_at=started_at, error=str(e))
    finally:
        q.put({"status": "closed"})


def _run_engine(job_id: str, engine_key: str, params: dict):
    q = JOBS[job_id]["queue"]
    cancel = JOBS[job_id]["cancel"]
    spec = engine_pkg.ENGINES[engine_key]
    label = spec["label"]
    started_at = logging_util.log_run_start(
        job_id, kind="engine", target=engine_key,
        name=f"Re-run {label} → final Excel", params=params)
    cfg_at_start = _config_now()
    try:
        q.put({"event": "start", "engine": engine_key,
               "name": f"Re-run {label} → final Excel"})
        emit = _emit_factory(q, cancel)
        files = engine_pkg.rerun_engine_chain(emit, engine_key, **params)
        JOBS[job_id]["files"] = files or []
        if cfg_at_start is not None:
            snapshots.snapshot_outputs(files, cfg_at_start, started_at, ran_module6=True)
        q.put({"status": "finished",
               "engine": engine_key,
               "files": [{"name": f["name"], "download": f"/download/{job_id}/{i}",
                          "rows": f.get("rows")}
                         for i, f in enumerate(files or [])]})
        logging_util.log_run_finish(
            job_id, kind="engine", target=engine_key, name=f"Re-run {label}",
            params=params, started_at=started_at, files=files or [])
    except CancelledError as e:
        q.put({"status": "cancelled", "message": str(e)})
        logging_util.log_run_error(
            job_id, kind="engine", target=engine_key, name=f"Re-run {label}",
            params=params, started_at=started_at, error=f"cancelled: {e}")
    except Exception as e:
        tb = traceback.format_exc()
        q.put({"status": "error", "message": str(e), "traceback": tb})
        logging_util.log_run_error(
            job_id, kind="engine", target=engine_key, name=f"Re-run {label}",
            params=params, started_at=started_at, error=str(e))
    finally:
        q.put({"status": "closed"})


def resolve_file(job_id: str, idx: int) -> Path | None:
    files = get_files(job_id)
    try:
        return Path(files[idx]["path"])
    except (IndexError, KeyError):
        return None
