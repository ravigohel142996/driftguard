"""
Shared PostgreSQL connection helper, driven entirely by env vars.
Not called anywhere yet — this is the config layer for when incident
tables get added. Copy this file into worker/ too when the worker needs DB
access.
"""
import os

import psycopg2


def get_connection():
    """
    Reads DATABASE_URL from the environment (set manually in the Zerops
    GUI after the db service is created — see README).
    Raises a clear error if it's missing rather than failing silently.
    """
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Configure it on this service's "
            "environment variables in the Zerops GUI."
        )
    return psycopg2.connect(database_url)
