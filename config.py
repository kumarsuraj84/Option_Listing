"""Central config — env vars, project paths."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# ---- Oracle ----
ORACLE_USER = os.getenv("ORACLE_USER", "Report")
ORACLE_PASSWORD = os.getenv("ORACLE_PASSWORD", "Report")
ORACLE_DSN = os.getenv("ORACLE_DSN", "10.0.0.15:1521/Ginesys")
ORACLE_POOL_MIN = int(os.getenv("ORACLE_POOL_MIN", "2"))
ORACLE_POOL_MAX = int(os.getenv("ORACLE_POOL_MAX", "5"))
ORACLE_POOL_INCREMENT = int(os.getenv("ORACLE_POOL_INCREMENT", "1"))
# Oracle Instant Client dir — enables python-oracledb "thick" mode, needed
# because the DB account uses an older (10G) password verifier that thin mode
# rejects (DPY-3015). Leave blank to force thin mode.
ORACLE_CLIENT_LIB_DIR = os.getenv("ORACLE_CLIENT_LIB_DIR", r"C:\oracle\instantclient_19_24")

# ---- Paths ----
CSV_DIR = BASE_DIR           # sample CSVs sit at project root
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

# ---- Flask ----
FLASK_HOST = os.getenv("FLASK_HOST", "127.0.0.1")
FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))
FLASK_DEBUG = os.getenv("FLASK_DEBUG", "1") == "1"
