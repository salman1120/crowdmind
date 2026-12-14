import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from src.api.storage.migrate import migrate


def test_no_database_url_skips_migrations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_connection(*args: object, **kwargs: object) -> None:
        pytest.fail("Migration runner tried to connect without DATABASE_URL")

    monkeypatch.setattr(psycopg, "connect", unexpected_connection)
    migrate(tmp_path)


@pytest.mark.skipif(
    not os.environ.get("CROWDMIND_TEST_DATABASE_URL"),
    reason="requires a disposable PostgreSQL database",
)
def test_migrations_apply_in_order_once_and_roll_back_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", dsn)
    table = f"migration_probe_{uuid4().hex}"
    (tmp_path / f"002_{table}.sql").write_text(f"INSERT INTO {table} VALUES (2);")
    (tmp_path / f"001_{table}.sql").write_text(f"CREATE TABLE {table} (value int);")
    migrate(tmp_path)
    migrate(tmp_path)

    third = tmp_path / f"003_{table}.sql"
    third.write_text(f"INSERT INTO {table} VALUES (3); SELECT 1 / 0;")
    with pytest.raises(RuntimeError, match=third.name):
        migrate(tmp_path)
    assert third.name in caplog.text and "22012" in caplog.text

    with psycopg.connect(dsn) as conn:
        assert conn.execute(f"SELECT value FROM {table}").fetchall() == [(2,)]
        assert conn.execute(
            "SELECT 1 FROM public.schema_migrations WHERE filename = %s", (third.name,)
        ).fetchone() is None

    third.write_text(f"INSERT INTO {table} VALUES (3);")
    migrate(tmp_path)
    with psycopg.connect(dsn) as conn:
        assert conn.execute(f"SELECT value FROM {table} ORDER BY value").fetchall() == [(2,), (3,)]
