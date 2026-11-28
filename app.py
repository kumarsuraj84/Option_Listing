"""Flask entrypoint — 4 module endpoints, one SSE stream, one download route."""
from __future__ import annotations
import json
from queue import Empty
from flask import Flask, render_template, request, jsonify, Response, send_file, abort

import config
from pipeline import runner
from pipeline.modules import MODULES
from pipeline.pipeline_config import (
    load_config, save_config, reset_config,
    get_dataset_columns, get_grid_columns,
)

app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html", modules=MODULES)


@app.route("/api/config", methods=["GET"])
def get_config():
    return jsonify(load_config())


@app.route("/api/config", methods=["POST"])
def set_config():
    data = request.get_json(force=True, silent=True)
    if data is None:
        return jsonify({"error": "invalid JSON body"}), 400
    try:
        save_config(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"status": "ok", "config": data})


@app.route("/api/config/reset", methods=["POST"])
def reset_config_route():
    return jsonify(reset_config())


@app.route("/api/grid-columns")
def grid_columns():
    """Fixed schema of the grid + enrichment outputs — used to populate
    the grid_col dropdowns in the module editors.
    """
    return jsonify({"columns": get_grid_columns()})


@app.route("/api/query/preview", methods=["POST"])
def query_preview():
    """Run a query with a 10-row cap and return the preview.
    Body: {"sql": "SELECT ...", "key": "grc"}  (key is optional, for CSV mode)
    """
    data = request.get_json(force=True, silent=True) or {}
    sql = (data.get("sql") or "").strip()
    key = data.get("key")
    if not sql and not key:
        return jsonify({"error": "sql or key is required"}), 400

    # If Oracle credentials are set, run against DB with rownum <= 10.
    # Otherwise fall back to the sample CSV so the user still gets a preview.
    import os
    from pipeline.data_source import _db_query, _csv_read
    use_db = bool(os.environ.get("ORACLE_USER") and os.environ.get("ORACLE_PASSWORD"))
    if use_db and sql:
        try:
            # Wrap user SQL to cap rows without editing their query.
            capped = f"SELECT * FROM ({sql}) WHERE ROWNUM <= 10"
            df = _db_query(capped)
        except Exception as e:
            return jsonify({"error": f"DB error: {e}"}), 400
        return jsonify({
            "source": "db",
            "columns": list(df.columns),
            "rows": df.head(10).astype(str).values.tolist(),
            "row_count": len(df),
        })

    # CSV fallback — read the sample CSV that pairs with this dataset key.
    if not key:
        return jsonify({"error": "Oracle env vars not set — pass key to preview from CSV"}), 400
    cfg = load_config()
    fname = cfg["csv_files"].get(key)
    if not fname:
        return jsonify({"error": f"no CSV file configured for '{key}'"}), 400
    try:
        df = _csv_read(fname).head(10)
    except Exception as e:
        return jsonify({"error": f"CSV error: {e}"}), 400
    return jsonify({
        "source": "csv",
        "csv_file": fname,
        "columns": list(df.columns),
        "rows": df.astype(str).values.tolist(),
        "row_count": len(df),
    })


@app.route("/api/dataset-columns/<key>")
def dataset_columns(key):
    """Real column names of a dataset's sample CSV — powers the
    match-column dropdowns in Settings so the user picks from what
    actually exists on that table instead of typing free text.
    """
    try:
        cols = get_dataset_columns(key)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    cfg = load_config()
    return jsonify({
        "key": key,
        "columns": cols,
        "csv_file": cfg["csv_files"].get(key),
        "query": cfg["queries"].get(key),
    })


@app.route("/module/<mod>/run", methods=["POST"])
def run_module(mod):
    if mod not in MODULES:
        return jsonify({"error": f"unknown module {mod}"}), 404
    data = request.get_json(silent=True) or {}
    params = {}
    if "source_mode" in MODULES[mod]["params"]:
        src = data.get("source", "csv")
        if src not in ("db", "csv"):
            return jsonify({"error": "source must be 'db' or 'csv'"}), 400
        params["source_mode"] = src
    if "reuse_cache" in MODULES[mod]["params"]:
        params["reuse_cache"] = bool(data.get("reuse_cache", False))
    if "only" in MODULES[mod]["params"]:
        only = data.get("only")
        params["only"] = [str(x) for x in only] if isinstance(only, list) and only else None
    if "manual_filters" in MODULES[mod]["params"]:
        rules = data.get("manual_filters", []) or []
        rules = [
            {str(k).upper(): (v or "").strip() for k, v in row.items() if v}
            for row in rules
        ]
        rules = [r for r in rules if r]
        params["manual_filters"] = rules

    if "use_option_listing" in MODULES[mod]["params"]:
        params["use_option_listing"] = bool(data.get("use_option_listing", True))

    if "ol_steps" in MODULES[mod]["params"]:
        steps_sel = data.get("steps")
        params["ol_steps"] = [str(x) for x in steps_sel] if isinstance(steps_sel, list) else None
        params["ol_options"] = data.get("options") if isinstance(data.get("options"), dict) else {}

    job_id = runner.start_module_job(mod, **params)
    return jsonify({"job_id": job_id, "module": mod})


# ===================== Module 1: individual datasets ====================
@app.route("/api/module1/datasets")
def api_module1_datasets():
    from pipeline import modules as _m
    return jsonify({"groups": _m.m1_dataset_overview()})


@app.route("/api/module1/preview/<path:name>")
def api_module1_preview(name):
    from pipeline import modules as _m
    try:
        return jsonify(_m.m1_preview(name))
    except (ValueError, FileNotFoundError) as e:
        return jsonify({"error": str(e)}), 404


# =============================== logs ==================================
@app.route("/api/logs/timeline")
def api_logs_timeline():
    """Unified newest-first feed of runs + config changes."""
    from pipeline import logging_util
    limit = min(500, int(request.args.get("limit", 200)))
    return jsonify({"entries": logging_util.read_timeline(limit=limit)})


@app.route("/api/logs/runs")
def api_logs_runs():
    from pipeline import logging_util
    limit = min(500, int(request.args.get("limit", 200)))
    return jsonify({"entries": logging_util.read_runs(limit=limit)})


@app.route("/api/logs/params")
def api_logs_params():
    from pipeline import logging_util
    limit = min(500, int(request.args.get("limit", 200)))
    return jsonify({"entries": logging_util.read_param_changes(limit=limit)})


@app.route("/api/logs/param-stats")
def api_logs_param_stats():
    """Most frequently changed parameters, from the parameter log."""
    from pipeline import logging_util
    from pipeline.pipeline_config import DEFAULT_CONFIG
    try:
        days = int(request.args.get("days", 0)) or None
    except ValueError:
        days = None
    # Option Listing's parameters are logged under the "option_listing" path
    # prefix, so show their live/default values here too.
    from pipeline import option_listing as ol
    ol_cur, ol_def = ol.params_for_stats()
    return jsonify(logging_util.param_stats({**load_config(), **ol_cur},
                                            {**DEFAULT_CONFIG, **ol_def}, days))


@app.route("/engine/<engine_key>/rerun", methods=["POST"])
def rerun_engine(engine_key):
    """Fast-path: run one Module-1 rules engine's Python compute step on
    cached raw data, then chain its needed downstream modules to produce a
    fresh final Excel."""
    from pipeline import engines as engine_pkg
    if engine_key not in engine_pkg.ENGINES:
        return jsonify({"error": f"unknown engine {engine_key}"}), 404
    missing = engine_pkg.missing_prereqs(engine_key)
    if missing:
        return jsonify({
            "error": "prerequisites missing — run a full Module 1 first",
            "missing": missing,
        }), 400
    job_id = runner.start_engine_job(engine_key)
    return jsonify({"job_id": job_id, "engine": engine_key})


@app.route("/engines/rerun", methods=["POST"])
def rerun_engines():
    """Body: {"config_keys": ["mc_rules", "art_rules", ...]} — the config
    sections whose parameters changed. Re-runs the affected engines once each
    (plus dependents), then the downstream modules once."""
    from pipeline import engines as engine_pkg
    data = request.get_json(force=True, silent=True) or {}
    keys = [k for k in (data.get("config_keys") or []) if isinstance(k, str)]
    plan = engine_pkg.plan_engines(keys)
    if not plan["engines"]:
        return jsonify({"error": "none of the changed parameters belong to a fast re-runnable engine",
                        "skipped": plan["skipped"]}), 400
    missing = sorted({m for k in plan["engines"] for m in engine_pkg.missing_prereqs(k)})
    if missing:
        return jsonify({"error": "prerequisites missing — run a full Module 1 first",
                        "missing": missing}), 400
    job_id = runner.start_engines_job(plan["engines"])
    return jsonify({"job_id": job_id, **plan})


@app.route("/stream/<job_id>")
def stream(job_id):
    q = runner.get_queue(job_id)
    if q is None:
        abort(404)

    def gen():
        while True:
            try:
                evt = q.get(timeout=30)
            except Empty:
                yield ": ping\n\n"
                continue
            yield f"data: {json.dumps(evt)}\n\n"
            if evt.get("status") == "closed":
                break

    return Response(gen(), mimetype="text/event-stream")


@app.route("/download/<job_id>/<int:idx>")
def download(job_id, idx):
    path = runner.resolve_file(job_id, idx)
    if not path or not path.exists():
        abort(404)
    return send_file(path, as_attachment=True, download_name=path.name)


@app.route("/job/<job_id>/cancel", methods=["POST"])
def cancel_job(job_id):
    """Flag a running job to stop at its next progress emit. The worker thread
    will raise CancelledError, surface a {status: 'cancelled'} SSE event, and
    tear down normally. Idempotent."""
    ok = runner.cancel_job(job_id)
    if not ok:
        return jsonify({"ok": False, "error": "unknown job"}), 404
    return jsonify({"ok": True, "job_id": job_id})


# ===================== Results grid + number journey =====================
@app.route("/api/results/files")
def results_files():
    """Every final/sorted output the Results grid can open, newest first."""
    from pipeline import journey
    return jsonify({"files": journey.list_result_files()})


@app.route("/api/results/params")
def results_params():
    """Parameters in effect when an output file was produced (exact snapshot
    if one was saved, else rolled back from the change log)."""
    from pipeline import journey, snapshots
    file_id = request.args.get("file", "")
    p = journey._resolve(file_id)
    if p is None:
        return jsonify({"error": f"unknown results file: {file_id}"}), 404
    return jsonify(snapshots.params_for_file(p.name, p.stat().st_mtime, load_config()))


@app.route("/api/results/params/apply", methods=["POST"])
def results_params_apply():
    """Make the live parameters equal to the ones a result file was produced
    with. Logged in the parameter log as 'restore:<file>'."""
    from pipeline import journey, snapshots
    data = request.get_json(force=True, silent=True) or {}
    p = journey._resolve(data.get("file", ""))
    if p is None:
        return jsonify({"error": "unknown results file"}), 404
    current = load_config()
    new_cfg, changes, info = snapshots.apply_to_current(p.name, p.stat().st_mtime, current)
    if not changes:
        return jsonify({"applied": 0, "sections": [], "message": "Live parameters already match this run."})
    try:
        save_config(new_cfg, source=f"restore:{p.name}")
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"applied": len(changes),
                    "sections": sorted({c["path"].split(".")[0].split("[")[0] for c in changes}),
                    "exact": info["exact"], "unreversible": info["unreversible"]})


@app.route("/api/results/compare")
def results_compare():
    """Selected result file vs the previous run (or an explicit baseline)."""
    from pipeline import compare
    table = request.args.get("table", "final")
    try:
        if table != "final":
            return jsonify(compare.compare_table(
                request.args.get("new", ""), request.args.get("base") or None,
                table, request.args.get("dim", ""), load_config()))
        return jsonify(compare.compare(
            request.args.get("new", ""), request.args.get("base") or None,
            request.args.get("dim", "") or "DEPARTMENT", load_config()))
    except (FileNotFoundError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"compare failed: {e}"}), 500


@app.route("/api/results/data")
def results_data():
    """One page of an output file's rows."""
    from pipeline import journey
    file_id = request.args.get("file", "")
    try:
        offset = max(0, int(request.args.get("offset", 0)))
        limit = min(200, max(1, int(request.args.get("limit", 50))))
    except ValueError:
        return jsonify({"error": "offset/limit must be integers"}), 400
    q = request.args.get("q", "")
    try:
        return jsonify(journey.results_page(file_id, offset, limit, q))
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"could not read results: {e}"}), 400


@app.route("/api/journey", methods=["POST"])
def number_journey():
    """Reconstruct how one cell's value came to be, from the row + live config."""
    from pipeline import journey
    data = request.get_json(force=True, silent=True) or {}
    row = data.get("row")
    column = data.get("column")
    if not isinstance(row, dict) or not column:
        return jsonify({"error": "row (object) and column are required"}), 400
    if column not in row:
        return jsonify({"error": f"column '{column}' is not in the row"}), 400
    try:
        return jsonify(journey.build_journey(row, column, load_config()))
    except Exception as e:
        return jsonify({"error": f"journey failed: {e}"}), 400


# ===================== Option Listing (AW26 colour distribution) =====================
# The step scripts live in option_listing/ and run as subprocesses; see
# pipeline/option_listing.py. One run at a time; the page polls /api/ol/job.
# ===================== Files & downloads (Modules 1-8) =====================
@app.route("/api/files")
def files_list():
    from pipeline import files as out_files
    return jsonify(out_files.list_files())


@app.route("/api/files/download/<module>/<path:name>")
def files_download(module, name):
    from pipeline import files as out_files
    p = out_files.resolve(module, name)
    if not p:
        abort(404)
    return send_file(p, as_attachment=True, download_name=p.name)


@app.route("/api/files/zip")
def files_zip():
    from pipeline import files as out_files
    p, name = out_files.zip_selection(request.args.get("module", ""), request.args.get("date", ""),
                                      request.args.get("kind", ""))
    if not p:
        return jsonify({"error": "no files match that selection"}), 404
    resp = send_file(p, as_attachment=True, download_name=name)
    resp.call_on_close(lambda: p.unlink(missing_ok=True))
    return resp


@app.route("/api/ol/meta")
def ol_meta():
    from pipeline import option_listing as ol
    return jsonify({"steps": [{"id": k, **ol.STEPS[k]} for k in ol.ORDER], "order": ol.ORDER,
                    "folder": str(ol.OUT_DIR)})


@app.route("/api/ol/run", methods=["POST"])
def ol_run():
    from pipeline import option_listing as ol
    data = request.get_json(force=True, silent=True) or {}
    try:
        job_id = ol.start_job(data.get("steps") or [], data.get("options") or {})
    except ol.JobBusy as e:
        return jsonify({"error": str(e)}), 409
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"job_id": job_id})


@app.route("/api/ol/job")
def ol_job():
    from pipeline import option_listing as ol
    try:
        since = int(request.args.get("since", 0))
    except ValueError:
        since = 0
    return jsonify(ol.job_state(since))


@app.route("/api/ol/cancel", methods=["POST"])
def ol_cancel():
    from pipeline import option_listing as ol
    return jsonify({"ok": ol.cancel_job()})


@app.route("/api/ol/params", methods=["GET"])
def ol_params_get():
    from pipeline import option_listing as ol
    return jsonify(ol.get_params())


@app.route("/api/ol/params", methods=["POST"])
def ol_params_set():
    from pipeline import option_listing as ol
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "invalid JSON body"}), 400
    try:
        ol.save_params(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(ol.get_params())


@app.route("/api/ol/params/reset", methods=["POST"])
def ol_params_reset():
    from pipeline import option_listing as ol
    ol.reset_params()
    return jsonify(ol.get_params())


@app.route("/api/ol/queries", methods=["GET"])
def ol_queries_get():
    from pipeline import option_listing as ol
    return jsonify(ol.queries_get())


@app.route("/api/ol/queries/<key>", methods=["POST"])
def ol_query_save(key):
    from pipeline import option_listing as ol
    data = request.get_json(force=True, silent=True) or {}
    try:
        ol.query_save(key, data.get("sql", ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(ol.queries_get())


@app.route("/api/ol/queries/<key>/reset", methods=["POST"])
def ol_query_reset(key):
    from pipeline import option_listing as ol
    try:
        ol.query_reset(key)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(ol.queries_get())


@app.route("/api/ol/queries/<key>/preview", methods=["POST"])
def ol_query_preview(key):
    from pipeline import option_listing as ol
    data = request.get_json(force=True, silent=True) or {}
    try:
        return jsonify(ol.query_preview(key, data.get("sql")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"DB error: {e}"}), 400


@app.route("/api/ol/grid", methods=["GET"])
def ol_grid_get():
    from pipeline import option_listing as ol
    try:
        return jsonify(ol.grid_get())
    except Exception as e:
        return jsonify({"error": f"could not read the grid: {e}"}), 400


@app.route("/api/ol/grid", methods=["POST"])
def ol_grid_set():
    from pipeline import option_listing as ol
    data = request.get_json(force=True, silent=True) or {}
    try:
        return jsonify(ol.grid_save(data.get("rows") or []))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/ol/results/files")
def ol_results_files():
    from pipeline import ol_results
    return jsonify({"files": ol_results.list_finals()})


@app.route("/api/ol/results/meta")
def ol_results_meta():
    from pipeline import ol_results
    try:
        return jsonify(ol_results.meta(request.args.get("file", "")))
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404


@app.route("/api/ol/results/data")
def ol_results_data():
    from pipeline import ol_results
    try:
        offset = max(0, int(request.args.get("offset", 0)))
        limit = min(200, max(1, int(request.args.get("limit", 50))))
    except ValueError:
        return jsonify({"error": "offset/limit must be integers"}), 400
    f = {k: request.args.get(k, "") for k in ("store", "department", "phase", "tag", "frozen", "allocated", "grade", "q")}
    f["nonzero"] = request.args.get("nonzero") == "1"
    try:
        return jsonify(ol_results.page(request.args.get("file", ""), offset, limit, f))
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404


@app.route("/api/ol/results/explain")
def ol_results_explain():
    from pipeline import ol_results
    try:
        return jsonify(ol_results.explain(request.args.get("file", ""), int(request.args.get("row", -1))))
    except (FileNotFoundError, ValueError) as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/ol/results/params")
def ol_results_params():
    from pipeline import ol_results
    try:
        return jsonify(ol_results.params_for_file(request.args.get("file", "")))
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404


@app.route("/api/ol/results/params/apply", methods=["POST"])
def ol_results_params_apply():
    from pipeline import ol_results
    data = request.get_json(force=True, silent=True) or {}
    try:
        return jsonify(ol_results.apply_file_params(data.get("file", "")))
    except (FileNotFoundError, ValueError) as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/ol/results/compare")
def ol_results_compare():
    from pipeline import ol_results
    try:
        return jsonify(ol_results.compare(request.args.get("new", ""), request.args.get("base") or None,
                                          request.args.get("dim", "DEPARTMENT")))
    except (FileNotFoundError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"compare failed: {e}"}), 500


@app.route("/api/ol/dashboard")
def ol_dashboard():
    from pipeline import option_listing as ol
    try:
        return jsonify(ol.dashboard(request.args.get("date") or None))
    except Exception as e:
        return jsonify({"error": f"dashboard failed: {e}"}), 400


@app.route("/api/ol/files")
def ol_files():
    from pipeline import option_listing as ol
    return jsonify(ol.list_files())


@app.route("/api/ol/file/<path:name>")
def ol_file(name):
    from pipeline import option_listing as ol
    p = ol.resolve_file(name)
    if not p:
        abort(404)
    return send_file(p, as_attachment=True, download_name=p.name)


@app.route("/api/ol/zip/<date>")
def ol_zip(date):
    from pipeline import option_listing as ol
    p = ol.zip_for_date(date)
    if not p:
        abort(404)
    resp = send_file(p, as_attachment=True, download_name=f"option_listing_{date}.zip")
    resp.call_on_close(lambda: p.unlink(missing_ok=True))
    return resp


if __name__ == "__main__":
    app.run(host=config.FLASK_HOST, port=config.FLASK_PORT,
            debug=config.FLASK_DEBUG, threaded=True)
