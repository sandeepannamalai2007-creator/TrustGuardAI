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

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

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
