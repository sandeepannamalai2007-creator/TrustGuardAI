import crud
from database import Base, SessionLocal, engine


def test_db_operations():
    # Guarantee schema is initialized in the test session SQLite
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        student = crud.get_student(db, "22CS101")
        if student is None:
            student = crud.create_student(
                db,
                student_id="22CS101",
                name="John Doe",
                email="john@example.com"
            )
        assert student.student_id == "22CS101"
        assert student.name == "John Doe"
        assert student.email == "john@example.com"
    finally:
        db.close()

def test_sqlite_database_url_is_the_file_migrations_use(tmp_path):
    """A sqlite:/// DATABASE_URL must point the app at the file alembic migrated."""
    import os
    import subprocess
    import sys
    db = tmp_path / "chosen.db"
    code = "import database; print(database.SQLite_DB_PATH)"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db}", "TRUSTGUARD_ENV": "development"}
    env.pop("TRUSTGUARD_SQLITE_PATH", None)
    backend = os.path.join(os.path.dirname(__file__), "..", "..", "backend")
    out = subprocess.run([sys.executable, "-c", code], cwd=backend, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip().splitlines()[-1] == str(db)
