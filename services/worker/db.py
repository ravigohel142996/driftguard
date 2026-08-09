"""
Shared PostgreSQL connection helper for Worker service, driven entirely by env vars.
Reads DATABASE_URL from the environment.
"""
import os
import psycopg2


def get_connection():
    """
    Reads DATABASE_URL from the environment.
    Raises a clear error if it's missing rather than failing silently.
    """
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Configure it on this service's "
            "environment variables in the Zerops GUI."
        )
    return psycopg2.connect(database_url)
