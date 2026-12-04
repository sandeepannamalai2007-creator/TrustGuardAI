"""The API serves the built proctor console at /console (skipped until `npm run build` has run)."""
import os

import main
import pytest

pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(main.CONSOLE_DIR, "index.html")),
                                reason="web/dist not built")


def test_client_side_routes_get_the_app(client):
    for path in ("/console", "/console/", "/console/threats", "/console/sessions/abc"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert '<div id="root">' in r.text
        assert "default-src 'self'" in r.headers["content-security-policy"]


def test_built_files_are_served(client):
    assert client.get("/console/favicon.svg").headers["content-type"].startswith("image/svg")


def test_no_path_traversal(client):
    r = client.get("/console/..%2f..%2fbackend%2fmain.py")
    assert r.status_code == 200
    assert "FastAPI" not in r.text and '<div id="root">' in r.text
