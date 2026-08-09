"""
init_db.py – DriftGuard database initialiser
=============================================
Reads DATABASE_URL from the environment, opens a connection via
db.get_connection(), then executes services/api/schema.sql.

Usage
-----
    python services/api/init_db.py

Environment
-----------
    DATABASE_URL  – PostgreSQL DSN, e.g.
                    postgresql://user:pass@host:5432/driftguard

Exit codes
----------
    0  – all tables and indexes created (or already existed)
    1  – missing DATABASE_URL or any SQL / connection error
"""

import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Make sure the script works regardless of where it is called from.
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = SCRIPT_DIR / "schema.sql"

# ---------------------------------------------------------------------------
# Import the shared connection helper from db.py in the same directory.
# ---------------------------------------------------------------------------
sys.path.insert(0, str(SCRIPT_DIR))
from db import get_connection  # noqa: E402 – path is set just above


def run_migration() -> None:
    """Execute schema.sql against the configured PostgreSQL database."""

    # --- Load SQL -------------------------------------------------------
    if not SCHEMA_PATH.exists():
        print(f"[ERROR] Schema file not found: {SCHEMA_PATH}", file=sys.stderr)
        sys.exit(1)

    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    print(f"[INFO]  Loaded schema from {SCHEMA_PATH}")

    # --- Connect --------------------------------------------------------
    print("[INFO]  Connecting to database …")
    try:
        conn = get_connection()
    except RuntimeError as exc:
        # get_connection() raises RuntimeError when DATABASE_URL is absent.
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] Could not connect to database: {exc}", file=sys.stderr)
        sys.exit(1)

    print("[INFO]  Connected. Running migration …")

    # --- Execute --------------------------------------------------------
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql)
        print("[OK]    Schema applied successfully.")
        print(
            "[OK]    Tables: incidents, evidence, diagnoses, "
            "proposed_fixes, verifications"
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] Migration failed: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        conn.close()
        print("[INFO]  Connection closed.")


if __name__ == "__main__":
    run_migration()
