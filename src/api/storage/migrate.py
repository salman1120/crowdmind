"""Apply ordered database migrations and track applied versions."""

import logging
import os
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

MIGRATIONS = Path(__file__).parent.parent.joinpath("migrations")
LOCK_ID = 448_710_769_750
logger = logging.getLogger(__name__)


def migrate(directory: Path = MIGRATIONS) -> None:
    """Apply pending ordered SQL migrations using the configured database."""
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn:
        return

    try:
        settings = conninfo_to_dict(dsn)
        if "6543" in str(settings.get("port") or "").split(","):
            raise RuntimeError("Use a direct or session-mode database URL for migrations.")
        if (os.environ.get("APP_ENV") == "production" or os.environ.get("RENDER")) and (
            settings.get("sslmode") != "verify-full"
        ):
            raise RuntimeError("Set sslmode=verify-full for the hosted database connection.")
        with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
            conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
            try:
                with conn.transaction():
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS public.schema_migrations (
                            filename text PRIMARY KEY,
                            applied_at timestamptz NOT NULL DEFAULT now()
                        );
                        ALTER TABLE public.schema_migrations ENABLE ROW LEVEL SECURITY;
                        REVOKE ALL ON TABLE public.schema_migrations FROM PUBLIC, anon, authenticated;
                        """)
                applied = {
                    row[0] for row in conn.execute(
                        "SELECT filename FROM public.schema_migrations"
                    )
                }
                for migration in sorted(directory.glob("*.sql")):
                    if migration.name in applied:
                        continue
                    try:
                        with conn.transaction():
                            conn.execute(migration.read_text(encoding="utf-8"))
                            conn.execute(
                                "INSERT INTO public.schema_migrations (filename) VALUES (%s)",
                                (migration.name,),
                            )
                    except (psycopg.Error, OSError, UnicodeError) as exc:
                        detail = (exc.sqlstate or type(exc).__name__) if isinstance(exc, psycopg.Error) else type(exc).__name__
                        logger.error("[CM] Migration %s failed: %s", migration.name, detail)
                        raise RuntimeError(f"Migration {migration.name} failed.") from None
            finally:
                conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
    except psycopg.Error as exc:
        logger.error("[CM] Could not initialize migrations: %s", exc.sqlstate or type(exc).__name__)
        raise RuntimeError("Could not initialize database migrations.") from None
