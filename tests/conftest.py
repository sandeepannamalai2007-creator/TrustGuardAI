import contextlib
import os
import sys
import tempfile

# Keep tests away from the developer's real local databases: point the default
# SQLite database and the session store at a throwaway directory *before* the
# application modules are imported.
_TEST_DB_DIR = tempfile.mkdtemp(prefix="trustguard-tests-")
os.environ.setdefault("TRUSTGUARD_SQLITE_PATH", os.path.join(_TEST_DB_DIR, "trustguard.db"))
os.environ.setdefault("TRUSTGUARD_SESSION_DB_PATH", os.path.join(_TEST_DB_DIR, "sessions.db"))

# Tests import the backend's flat modules (main, crud, ...), the shared `ml`
# package from the project root, and tests/testing_utils.py.
_TESTS = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_TESTS)
for _p in (_TESTS, _ROOT, os.path.join(_ROOT, "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import database
import pytest
from database import Base, get_db
from fastapi.testclient import TestClient
from main import app
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture(scope="function")
def engine():
    # In-memory SQLite with StaticPool for test isolation
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return engine

@pytest.fixture(scope="function")
def db_session(engine):
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = Session()
    yield session
    session.close()

@pytest.fixture(scope="function")
def client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass
            
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """Rate-limit counters are process-global; reset them so tests stay independent."""
    # Tests import the app both as `main` and as `backend.main` (two module instances).
    apps = [app] + [m.app for m in (sys.modules.get("backend.main"),) if m is not None]
    for a in apps:
        with contextlib.suppress(Exception):  # storage backends without reset support
            a.state.limiter.reset()
    yield


@pytest.fixture(scope="session", autouse=True)
def default_database_schema():
    """Some tests use the app's default engine directly; give it a schema."""
    Base.metadata.create_all(bind=database.engine)
    yield


@pytest.fixture(autouse=True)
def fake_clock(monkeypatch):
    """Server clock that moves 5 s per call: one monitoring window per request."""
    import timing_window

    state = {"t": 1_700_000_000.0, "step": 5.0}

    def clock():
        state["t"] += state["step"]
        return state["t"]

    monkeypatch.setattr(timing_window, "clock", clock)
    return state
