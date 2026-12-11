from __future__ import annotations

import ipaddress

import pytest
from lionsearch import LionSearch, LionSearchError
from lionsearch.netguard import NetGuard, is_public_address

from .conftest import LocalServer


def client(**kw: object) -> LionSearch:
    return LionSearch("k-test-key-1234", **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("addr", "public"),
    [
        ("8.8.8.8", True),
        ("93.184.216.34", True),
        ("2606:4700:4700::1111", True),
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("192.168.1.1", False),
        ("172.16.0.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("::1", False),
        ("fe80::1", False),
        ("fc00::1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:8.8.8.8", True),
        ("224.0.0.1", False),
        ("64:ff9b::7f00:1", False),
    ],
)
def test_is_public_address(addr: str, public: bool) -> None:
    assert is_public_address(ipaddress.ip_address(addr)) is public


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/x",
        "file:///etc/passwd",
        "gopher://x/",
        "http://127.0.0.1/",
        "http://localhost/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data",
        "http://10.1.2.3:8080/",
        "http://user:pw@example.com/",
        "http://0x7f.1/",
        "http://2130706433/",
    ],
)
async def test_guard_blocks(url: str) -> None:
    with pytest.raises(LionSearchError) as ei:
        await NetGuard().check(url)
    assert ei.value.kind in ("fetch_blocked", "upstream_error", "invalid_args")
    assert ei.value.kind != "upstream_error" or "resolve" in ei.value.message


async def test_fetch_blocks_loopback_by_default(server: LocalServer) -> None:
    server.add("/p", "<p>hi</p>")
    async with client() as c:
        with pytest.raises(LionSearchError) as ei:
            await c.fetch_text(f"{server.base}/p")
    assert ei.value.kind == "fetch_blocked"
    assert server.hits == []


async def test_fetch_extracts_text(server: LocalServer) -> None:
    server.add("/p", "<html><title>T</title><body><p>Hello <b>world</b></p></body></html>")
    async with client(allow_addresses=["127.0.0.1"]) as c:
        r = await c.fetch_text(f"{server.base}/p")
    assert r.value.text == "Hello world"
    assert r.value.title == "T"
    assert r.value.status == 200
    assert r.value.content_type == "text/html"
    assert not r.value.truncated


async def test_fetch_truncates(server: LocalServer) -> None:
    server.add("/long", "x" * 500, ctype="text/plain")
    async with client(allow_addresses=["127.0.0.1"]) as c:
        r = await c.fetch_text(f"{server.base}/long", max_chars=100)
    assert len(r.value.text) == 100 and r.value.truncated and r.value.original_length == 500


async def test_redirect_to_private_is_blocked(server: LocalServer) -> None:
    server.add("/r", "", status=302, headers={"Location": "http://169.254.169.254/latest"})
    async with client(allow_addresses=["127.0.0.1"]) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.fetch_text(f"{server.base}/r")
    assert ei.value.kind == "fetch_blocked"


async def test_redirect_followed_and_loop_limited(server: LocalServer) -> None:
    server.add("/a", "", status=302, headers={"Location": "/b"})
    server.add("/b", "done", ctype="text/plain")
    server.add("/loop", "", status=302, headers={"Location": "/loop"})
    async with client(allow_addresses=["127.0.0.1"]) as c:
        r = await c.fetch_text(f"{server.base}/a")
        assert r.value.text == "done" and r.value.final_url.endswith("/b")
        with pytest.raises(LionSearchError) as ei:
            await c.fetch_text(f"{server.base}/loop")
    assert ei.value.kind == "fetch_blocked"


async def test_content_type_and_size_limits(server: LocalServer) -> None:
    server.add("/img", b"\x89PNG", ctype="image/png")
    server.add("/big", "y" * 5000, ctype="text/plain")
    async with client(allow_addresses=["127.0.0.1"], fetch_max_bytes=1000) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.fetch_text(f"{server.base}/img")
        assert ei.value.kind == "fetch_blocked"
        with pytest.raises(LionSearchError) as ei:
            await c.fetch_text(f"{server.base}/big")
        assert ei.value.kind == "fetch_blocked"


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (404, "upstream_error"),
        (403, "fetch_blocked"),
        (429, "rate_limited"),
        (500, "upstream_error"),
    ],
)
async def test_http_errors(server: LocalServer, status: int, kind: str) -> None:
    server.add("/e", "err", ctype="text/plain", status=status)
    async with client(allow_addresses=["127.0.0.1"]) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.fetch_text(f"{server.base}/e")
    assert ei.value.kind == kind


async def test_api_key_not_sent_to_fetched_sites(server: LocalServer) -> None:
    seen: dict[str, str] = {}

    def route(req):  # type: ignore[no-untyped-def]
        seen.update({k.lower(): v for k, v in req.headers.items()})
        return 200, {"Content-Type": "text/plain"}, b"ok"

    server.routes["/h"] = route
    async with client(allow_addresses=["127.0.0.1"]) as c:
        await c.fetch_text(f"{server.base}/h")
    assert "x-subscription-token" not in seen
    assert "k-test-key-1234" not in "".join(seen.values())
    assert seen["host"] == f"127.0.0.1:{server.port}"
