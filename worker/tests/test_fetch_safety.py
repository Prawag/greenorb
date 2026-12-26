"""A link someone submits must never reach the machine that reads it, its network or the cloud it runs in."""
import http.server
import socket
import threading

import httpcore
import httpx
import pytest

from greenorb_worker import fetch
from greenorb_worker.fetch import FetchError, _is_public, assert_public, fetch_pdf


def answers(*lists):
    """A name server that gives each list of addresses in turn, then keeps giving the last."""
    calls = []

    def getaddrinfo(host, port, *a, **k):
        got = lists[min(len(calls), len(lists) - 1)]
        calls.append(host)
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in got]
    return getaddrinfo, calls


@pytest.fixture
def no_proxy(monkeypatch):
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(k, raising=False)


def test_only_addresses_on_the_open_internet_are_public():
    for ip in ("93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"):
        assert _is_public(ip)
    for ip in ("127.0.0.1", "10.1.2.3", "172.20.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.9", "0.0.0.0", "224.0.0.1", "255.255.255.255", "192.0.2.1",
               "::1", "fe80::1", "fe80::1%eth0", "fc00::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "2002:7f00:1::", "ff02::1", "::"):
        assert not _is_public(ip), ip


def test_a_name_with_one_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", answers(["93.184.216.34", "10.0.0.7"])[0])
    with pytest.raises(FetchError, match="private"):
        assert_public("https://reports.example.com/a.pdf")


@pytest.mark.parametrize("url", ["ftp://example.com/a", "file:///etc/passwd", "http://user:pw@example.com/a", "http://example.com:6379/", "http://example.com:22/", "https:///a"])
def test_odd_urls_are_refused(monkeypatch, url):
    monkeypatch.setattr(socket, "getaddrinfo", answers(["93.184.216.34"])[0])
    with pytest.raises(FetchError):
        assert_public(url)


def test_a_name_that_changes_its_address_between_the_check_and_the_connection(monkeypatch, no_proxy):
    """DNS rebinding: a public address when asked first, this machine when asked again."""
    seen = []

    class Secret(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"%PDF-1.4 secret")

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 8080), Secret)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # First, that the attack works on a plain client: the second answer is the one it connects to.
        lookup, _ = answers(["127.0.0.1"])
        monkeypatch.setattr(socket, "getaddrinfo", lookup)
        assert httpx.get("http://rebind.example.com:8080/x").content.startswith(b"%PDF")
        seen.clear()
        lookup, calls = answers(["93.184.216.34"], ["127.0.0.1"])
        monkeypatch.setattr(socket, "getaddrinfo", lookup)
        with pytest.raises(FetchError, match="private"):
            fetch_pdf("http://rebind.example.com:8080/x", timeout_s=3)
        assert len(calls) >= 2 and seen == []
    finally:
        server.shutdown()


def test_the_connection_goes_to_the_checked_address(monkeypatch, no_proxy):
    """If httpx ever changes how it is wired inside, this fails and the gap does not open quietly."""
    monkeypatch.setattr(socket, "getaddrinfo", answers(["93.184.216.34"])[0])
    went = []
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", lambda self, host, port, *a, **k: went.append((host, port)) or (_ for _ in ()).throw(httpcore.ConnectError("stop")))
    with pytest.raises(httpx.ConnectError):
        with fetch._client(httpx.Timeout(3)) as client:
            client.get("http://reports.example.com/a.pdf")
    assert went == [("93.184.216.34", 80)]


def test_a_redirect_into_the_network_is_refused(monkeypatch, no_proxy):
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254" if host.startswith("169") else "93.184.216.34", port))])
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})))
    with pytest.raises(FetchError, match="private"):
        fetch._get(client, "https://reports.example.com/a.pdf", 1000)
