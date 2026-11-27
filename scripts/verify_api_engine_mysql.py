"""Explicit real-MySQL acceptance in a newly created disposable database.

Set API_ENGINE_MYSQL_TEST_URL (mysql+pymysql://.../), and
API_ENGINE_ALLOW_TEMP_DATABASE=1. The supplied account must be authorized to
create/drop a temporary schema. No .env or development database is consulted.
"""
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url


def main():
    uri = os.environ.get("API_ENGINE_MYSQL_TEST_URL")
    if not uri or os.environ.get("API_ENGINE_ALLOW_TEMP_DATABASE") != "1":
        raise SystemExit("Explicit API_ENGINE_MYSQL_TEST_URL and API_ENGINE_ALLOW_TEMP_DATABASE=1 are required")
    url = make_url(uri)
    if url.drivername != "mysql+pymysql":
        raise SystemExit("Only an explicitly configured mysql+pymysql test server is accepted")
    database = "atp_engine_test_" + uuid4().hex
    engine = create_engine(url.set(database=None), connect_args={"connect_timeout": 3, "read_timeout": 10, "write_timeout": 10})
    created = False
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE `{database}` CHARACTER SET utf8mb4")
            created = True
        environment = dict(os.environ)
        environment["API_ENGINE_TEST_DATABASE_URI"] = url.set(database=database).render_as_string(hide_password=False)
        root = Path(__file__).resolve().parents[1]
        completed = subprocess.run([sys.executable, "-m", "pytest", "-c", "pytest-engine.ini", "-q",
                                    "tests/api_engine/platform/test_host.py", "tests/api_engine/platform/mysql_observer_check.py"],
                                   cwd=root, env=environment, timeout=300)
        return completed.returncode
    finally:
        if created:
            with engine.begin() as connection:
                connection.exec_driver_sql(f"DROP DATABASE `{database}`")
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
