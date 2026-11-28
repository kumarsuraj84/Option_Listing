"""
oracle_conn.py
--------------
Thin stand-in for the `cx_Oracle` calls the step scripts make, backed by
python-oracledb (the driver the Allocation app already uses).

The DB account uses an old (10G) password verifier that oracledb's thin mode
rejects, so thick mode is initialised against the Instant Client configured in
Allocation's config.py (ORACLE_CLIENT_LIB_DIR) before the first connection.

Scripts use:   import oracle_conn as cx   ->   cx.SessionPool(...), cx.connect(...)
"""
import oracledb

from pipeline_config import ORACLE_CLIENT_LIB_DIR

_initialised = False


def _init_thick():
    global _initialised
    if _initialised:
        return
    _initialised = True
    if ORACLE_CLIENT_LIB_DIR:
        try:
            oracledb.init_oracle_client(lib_dir=ORACLE_CLIENT_LIB_DIR)
        except Exception:
            pass  # already initialised, or the client isn't there -> thin mode


def connect(user, password, dsn, **kw):
    _init_thick()
    return oracledb.connect(user=user, password=password, dsn=dsn)


def SessionPool(user, password, dsn, min=1, max=3, increment=1, threaded=False, **kw):
    """cx_Oracle.SessionPool signature; `threaded` is accepted and ignored."""
    _init_thick()
    return oracledb.create_pool(user=user, password=password, dsn=dsn,
                                min=min, max=max, increment=increment)
