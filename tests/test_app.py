from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import main as core_main
from core.registry import discover_modules


def test_landing_and_modules_open(make_app: Callable[..., FastAPI]) -> None:
    c = TestClient(make_app())  # auth off
    assert c.get("/").status_code == 200
    pe = c.get("/pe-monitor/")
    assert pe.status_code == 200 and 'id="pe-mode"' in pe.text and 'data-mode="zscore"' in pe.text
    assert c.get("/margin-debt/").status_code == 200
    assert c.get("/cot/").status_code == 200
    assert c.get("/crypto-tracker/").status_code == 200
    assert c.get("/docs").status_code == 200


def test_prefixed_api_routes(make_app: Callable[..., FastAPI]) -> None:
    c = TestClient(make_app())
    r = c.get("/pe-monitor/api/tickers")
    assert r.status_code == 200 and isinstance(r.json(), list)
    r = c.get("/margin-debt/api/data")
    assert r.status_code == 200 and "rows" in r.json()
    r = c.get("/cot/api/data")
    assert r.status_code == 200 and "markets" in r.json()


def test_static_and_favicon(make_app: Callable[..., FastAPI]) -> None:
    c = TestClient(make_app())
    for name in ("icon.svg", "icon-192.png", "manifest.webmanifest", "chart.umd.js", "terminal.js"):
        assert c.get(f"/static/{name}").status_code == 200
    assert c.get("/pe-monitor/static/grid-prefs.js").status_code == 200
    assert c.get("/pe-monitor/static/icon.svg").status_code == 404  # modules share the core favicon
    assert c.get("/favicon.ico").status_code == 200
    assert c.get("/openapi.json", headers={"Accept-Encoding": "gzip"}).headers.get("content-encoding") == "gzip"


def test_openapi_tags_and_dashboards_excluded(make_app: Callable[..., FastAPI]) -> None:
    oj = TestClient(make_app()).get("/openapi.json").json()
    tags = {t for p in oj["paths"].values() for op in p.values() for t in op.get("tags", [])}
    assert {"P/E Monitor", "Margin Debt", "CFTC COT", "Crypto Tracker"} <= tags
    assert "/pe-monitor/" not in oj["paths"]  # dashboard is include_in_schema=False


def test_discovery_order_and_unique_slugs() -> None:
    slugs = [m.slug for m in discover_modules()]
    assert slugs == ["pe-monitor", "averaging-calc", "margin-debt", "cot", "crypto-tracker"]  # ordered by Module.order
    assert len(slugs) == len(set(slugs))


def test_auth_enabled_flow(make_app: Callable[..., FastAPI]) -> None:
    c = TestClient(make_app(auth_tokens=["secret-abc"]))
    assert c.get("/pe-monitor/api/tickers", follow_redirects=False).status_code == 401
    c.get("/?token=secret-abc")  # sets signed cookie
    assert c.get("/pe-monitor/api/tickers").status_code == 200
    bad = TestClient(make_app(auth_tokens=["secret-abc"]))
    assert bad.get("/?token=wrong", follow_redirects=False).status_code == 401


def test_auth_revocation(make_app: Callable[..., FastAPI]) -> None:
    ca = TestClient(make_app(auth_tokens=["tokA"]))
    ca.get("/?token=tokA")
    jar = ca.cookies
    cb = TestClient(make_app(auth_tokens=["tokB"]))  # same secret, tokA removed
    cb.cookies.update(jar)
    assert cb.get("/pe-monitor/api/tickers", follow_redirects=False).status_code == 401


def test_session_cookie_isolated_by_port(make_app: Callable[..., FastAPI]) -> None:
    c1 = TestClient(make_app(port=9090, auth_tokens=["tok1"], secret_key="secret-one-0123456789"))
    c2 = TestClient(make_app(port=9090, session_cookie="gt_custom", auth_tokens=["tok2"], secret_key="secret-two-0123456789"))
    c1.get("/?token=tok1")
    c2.get("/?token=tok2")
    assert "gt_session_9090" in c1.cookies and "gt_custom" in c2.cookies
    c1.cookies.update(c2.cookies)
    assert c1.get("/pe-monitor/api/tickers").status_code == 200


def test_build_app_rejects_weak_secret_with_auth(make_app: Callable[..., FastAPI]) -> None:
    with pytest.raises(RuntimeError):
        make_app(auth_tokens=["x"], secret_key="short")


def test_duplicate_slugs_rejected() -> None:
    from fastapi import APIRouter
    from core import config as hc
    from core.main import build_app
    from core.module import Module
    cfg = hc.load_config()
    dup = [
        Module(slug="dup", name="A", description="", router=APIRouter()),
        Module(slug="dup", name="B", description="", router=APIRouter()),
    ]
    with pytest.raises(RuntimeError):
        build_app(cfg, dup)


_SHA1, _SHA2 = "a" * 40, "0123456789abcdef" * 4


@pytest.mark.parametrize("files,want", [
    ({".git/HEAD": "ref: refs/heads/main\n", ".git/refs/heads/main": f"{_SHA1.upper()}\n"}, "aaaaaaa"),
    ({".git/HEAD": "ref: refs/heads/main\n", ".git/packed-refs": b"# comment\n\xff refs/heads/bad\n" + f"{_SHA2} refs/heads/main\n".encode()}, "0123456"),
    ({".git/HEAD": f"{_SHA2}\n"}, "0123456"),
    ({}, None),
    ({".git": "gitdir: wt\n"}, None),
    ({".git/HEAD": "ref: ../escape\n"}, None),
    ({".git/HEAD": "ref: refs/../../x\n", "x": f"{_SHA1}\n"}, None),
    ({".git/HEAD": "deadbeef\n"}, None),
])
def test_read_git_commit(tmp_path: Path, files: dict[str, str | bytes], want: str | None) -> None:
    for rel, data in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
    assert core_main.read_git_commit(tmp_path) == want


def test_unified_topbar(make_app: Callable[..., FastAPI], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(core_main, "read_git_commit", lambda *_a: "abc1234")
    c = TestClient(make_app(instance_label="us-prd1"))
    ic = '<img class="brand-ic" src="/static/icon.svg" alt="" width="20" height="20">'
    home = f'<a href="/">{ic}GAMBLER\'S TERMINAL</a>'
    for url, title in [
        ("/", None), ("/averaging-calc/", "Pyramiding Calculator"), ("/crypto-tracker/", "Crypto Tracker"),
        ("/margin-debt/", "Margin Debt"), ("/cot/", "CFTC COT"), ("/pe-monitor/", "P/E Monitor"), ("/pe-monitor/delta", "Δ Fwd P/E"),
    ]:
        html = c.get(url).text
        assert '<link rel="icon" type="image/svg+xml" href="/static/icon.svg">' in html
        assert '<header class="term-header">' in html and '<span class="env-badge">us-prd1</span>' in html
        assert '·</span><code>abc1234</code>' in html
        if title is None:
            assert f'<h1>{ic}GAMBLER\'S TERMINAL<span class="cursor"' in html
            assert 'id="clock"' not in html and "setInterval(tick" not in html
        else:
            assert home in html and f'<h1 aria-current="page">{title}</h1>' in html
    assert '<a href="/pe-monitor/">P/E Monitor</a>' in c.get("/pe-monitor/delta").text
    default_html = TestClient(make_app()).get("/").text
    assert "env-badge" not in default_html and '<div class="term-meta"><code>abc1234</code>' in default_html
    xss = TestClient(make_app(instance_label="<script>alert(1)</script>")).get("/").text
    assert "<script>alert(1)</script>" not in xss and "&lt;script&gt;" in xss
    monkeypatch.setattr(core_main, "read_git_commit", lambda *_a: None)
    assert "term-meta" not in TestClient(make_app(instance_label="   ")).get("/").text
    assert '<span class="env-badge">us-prd1</span></div>' in TestClient(make_app(instance_label="us-prd1")).get("/").text
