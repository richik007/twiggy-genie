"""Shared test setup: a throw-away database, so tests never touch your real one.

By default tests use a temporary SQLite file. CI also runs them against real Postgres by setting
TEST_DATABASE_URL. Never point TEST_DATABASE_URL at Supabase: every test drops and recreates all tables.
"""

import os
import tempfile
from pathlib import Path

# These must be set BEFORE any app module is imported, because app/settings.py reads them at import time.
TEMPORARY_SQLITE_FILE_FOR_TESTS = f"sqlite:///{Path(tempfile.mkdtemp()) / 'test.db'}"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or TEMPORARY_SQLITE_FILE_FOR_TESTS
os.environ["PASSWORD_ITERATIONS"] = "1000"  # fast hashing in tests only
os.environ["AUTO_SEED"] = "false"
os.environ["ENFORCE_OPEN_HOURS"] = "true"  # so the rule is tested, although it is off by default
os.environ["LLM_API_KEY"] = ""  # tests must never call a real model
