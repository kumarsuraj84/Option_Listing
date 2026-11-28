"""
ol_queries.py
-------------
The Oracle queries of steps 00 and 07, kept as data instead of code so they can
be reviewed and edited from the app (Option Listing > Queries).

  queries_default.json   shipped defaults: {key: {label, step, file, tables, vars, sql}}
  ol_queries.json        user overrides:   {key: "<sql>"}  (only the edited ones)

`render(key, **values)` returns the SQL to run: the override if there is one,
else the default, with each {placeholder} filled in. Placeholders are the run-time
values a script computes (date filters, the season clause ...); anything else in
the SQL is left exactly as written.

Only read-only SQL is accepted (SELECT / WITH). Pure Python, no third-party imports.
"""
from __future__ import annotations
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULTS_PATH = HERE / "queries_default.json"
OVERRIDES_PATH = HERE / "ol_queries.json"

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|drop|alter|truncate|create|grant|revoke|commit|rollback|execute|exec|call)\b",
    re.IGNORECASE)


def defaults() -> dict:
    return json.loads(DEFAULTS_PATH.read_text(encoding="utf-8"))


def overrides() -> dict:
    try:
        d = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def current() -> dict:
    """Defaults with the overrides applied; each entry also carries `modified`."""
    out, ov = defaults(), overrides()
    for k, spec in out.items():
        spec["default_sql"] = spec["sql"]
        spec["modified"] = k in ov and ov[k].strip() != spec["sql"].strip()
        if k in ov:
            spec["sql"] = ov[k]
    return out


def check_sql(sql: str, allowed_vars: list[str] | None = None) -> list[str]:
    """Problems that should block a save; an empty list means OK."""
    problems = []
    s = (sql or "").strip()
    if not s:
        return ["the query is empty"]
    # ignore string literals and comments when looking for forbidden words
    bare = re.sub(r"'(?:[^']|'')*'", "''", s)
    bare = re.sub(r"--[^\n]*", "", bare)
    bare = re.sub(r"/\*.*?\*/", "", bare, flags=re.S)
    if not re.match(r"^\s*\(?\s*(select|with)\b", bare, re.IGNORECASE):
        problems.append("a query must start with SELECT or WITH")
    m = _FORBIDDEN.search(bare)
    if m:
        problems.append(f"only read-only SQL is allowed (found '{m.group(0).upper()}')")
    if ";" in bare:
        problems.append("remove the trailing semicolon / extra statements")
    for name in re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", s):
        if allowed_vars is not None and name not in allowed_vars:
            problems.append(f"unknown placeholder {{{name}}} (allowed: {', '.join(allowed_vars) or 'none'})")
    return problems


def render(key: str, **values) -> str:
    spec = defaults()[key]
    sql = overrides().get(key, spec["sql"])
    problems = check_sql(sql, spec["vars"])
    if problems:
        raise SystemExit(f"Query '{key}' is not valid: {'; '.join(problems)}")
    for name in spec["vars"]:
        sql = sql.replace("{" + name + "}", str(values.get(name, "")))
    return sql


def save_override(key: str, sql: str) -> None:
    spec = defaults().get(key)
    if spec is None:
        raise ValueError(f"unknown query '{key}'")
    problems = check_sql(sql, spec["vars"])
    if problems:
        raise ValueError(f"{spec['label']}: " + "; ".join(problems))
    ov = overrides()
    if sql.strip() == spec["sql"].strip():
        ov.pop(key, None)                       # identical to the default -> no override
    else:
        ov[key] = sql
    _write(ov)


def reset(key: str | None = None) -> None:
    ov = overrides()
    if key is None:
        ov = {}
    else:
        ov.pop(key, None)
    _write(ov)


def _write(ov: dict) -> None:
    if not ov:
        OVERRIDES_PATH.unlink(missing_ok=True)
        return
    tmp = Path(str(OVERRIDES_PATH) + ".tmp")
    tmp.write_text(json.dumps(ov, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(OVERRIDES_PATH)
