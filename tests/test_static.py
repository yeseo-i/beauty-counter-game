"""One server: the built screen (frontend/dist) at /, the API at /api unchanged."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import DEFAULT_STATIC_DIR, NOT_BUILT, create_app

INDEX = '<!doctype html><html><body><div id="root"></div><script src="/assets/app.js"></script></body></html>'


@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(INDEX, encoding="utf-8")
    (d / "assets" / "app.js").write_text("console.log('screen')", encoding="utf-8")
    return d


def make(tmp_path, static_dir):
    return TestClient(create_app(records_dir=tmp_path / "records", coach_method="rule",
                                 static_dir=static_dir))


def test_root_serves_built_screen(tmp_path, dist):
    c = make(tmp_path, dist)
    r = c.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert r.text == INDEX
    js = c.get("/assets/app.js")
    assert js.status_code == 200 and js.text == "console.log('screen')"
    assert c.get("/index.html").text == INDEX


def test_api_unchanged_with_screen(tmp_path, dist):
    c = make(tmp_path, dist)
    h = c.get("/api/history")
    assert h.status_code == 200
    assert h.json() == {"coach_method": "rule", "conditions": ["톤", "밝기", "분위기", "예산"],
                        "finished": [], "current": None}
    r = c.post("/api/round/new")
    assert r.status_code == 200 and r.json()["round"] == 1
    q = c.post("/api/round/1/ask", json={"question": r.json()["questions"][4]})
    assert q.status_code == 200 and q.json()["answer"]
    assert c.post("/api/round/new").status_code == 409
    # Unknown API paths stay JSON 404s from the API, not files or the screen.
    for method, path in (("get", "/api/nothing"), ("post", "/api/round/1/nothing"),
                         ("get", "/api/index.html")):
        resp = getattr(c, method)(path)
        assert resp.status_code == 404
        assert resp.headers["content-type"].startswith("application/json")
        assert "detail" in resp.json()


def test_missing_file_is_404(tmp_path, dist):
    assert make(tmp_path, dist).get("/assets/none.js").status_code == 404


def test_files_outside_dist_are_not_served(tmp_path, dist):
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    c = make(tmp_path, dist)
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        r = c.get(path)
        assert "secret" not in r.text


def test_without_build_root_says_how_to_build_and_api_works(tmp_path):
    c = make(tmp_path, tmp_path / "no_dist")
    r = c.get("/")
    assert r.status_code == 404 and r.text == NOT_BUILT
    assert c.get("/api/history").status_code == 200


@pytest.mark.skipif(not (DEFAULT_STATIC_DIR / "index.html").is_file(),
                    reason="frontend/dist is not built; run `cd frontend && npm run build`")
def test_real_build_is_served(tmp_path):
    """The actual `npm run build` output at /, with its JS and CSS files."""
    c = make(tmp_path, None)
    r = c.get("/")
    assert r.status_code == 200
    assert r.text == (DEFAULT_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assets = sorted(p.name for p in (DEFAULT_STATIC_DIR / "assets").iterdir())
    assert any(a.endswith(".js") for a in assets) and any(a.endswith(".css") for a in assets)
    for a in assets:
        assert f"/assets/{a}" in r.text
        assert c.get(f"/assets/{a}").status_code == 200
