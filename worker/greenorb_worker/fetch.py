"""Safe PDF download: public hosts only, size-capped, follows a landing page to its report PDF."""
from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

import httpcore
import httpx

UA = "Mozilla/5.0 (compatible; GreenOrbBot/4.0; +https://greenorb-gilt.vercel.app)"


class FetchError(RuntimeError):
    """A download that did not produce a PDF. `transient` failures (a busy or unreachable host) are
    worth another attempt; the rest are final. `code` is the stable reason stored with the job."""

    def __init__(self, message: str, *, code: str = "fetch_blocked", transient: bool = False):
        super().__init__(message)
        self.code = code
        self.transient = transient


TRANSIENT_STATUS = {408, 425, 429}


def http_error(status: int) -> FetchError:
    transient = status in TRANSIENT_STATUS or status >= 500
    return FetchError(f"Download failed: HTTP {status}.", code="fetch_transient" if transient else "fetch_http", transient=transient)


def _is_public(address: str) -> bool:
    """An address on the open internet. Everything reserved is refused, including the carrier-grade range
    (100.64.0.0/10), cloud metadata (169.254.169.254) and IPv4 addresses written inside IPv6 ones."""
    ip = ipaddress.ip_address(address.split("%")[0])
    for inner in (getattr(ip, "ipv4_mapped", None), getattr(ip, "sixtofour", None)):
        if inner is not None:
            ip = inner
            break
    return ip.is_global and not ip.is_multicast


def public_address(host: str, port: int) -> str:
    """The address to connect to for `host`. Refused when any address the name resolves to is not public."""
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise FetchError(f"Could not resolve {host}.", code="fetch_transient", transient=True) from exc
    addresses = [str(info[4][0]) for info in infos]
    if not addresses or not all(_is_public(a) for a in addresses):
        raise FetchError("URL resolves to a private or reserved address.")
    return addresses[0]


def assert_public(url: str) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise FetchError("Only http(s) URLs are allowed.")
    if u.username or u.password:
        raise FetchError("URLs with credentials are not allowed.")
    if u.port not in (None, 80, 443, 8080, 8443):
        raise FetchError("Only the usual web ports are allowed.")
    public_address(u.hostname, u.port or (443 if u.scheme == "https" else 80))


class PublicOnly(httpcore.SyncBackend):
    """Connects only to the address that was checked.

    Checking a name and then letting the HTTP library look it up again leaves a gap: a hostile name server can give a
    public address the first time and 127.0.0.1 or the cloud's metadata service the second. Here the lookup, the check
    and the connection are one step. The certificate is still checked against the name in the URL."""

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        return super().connect_tcp(public_address(host, port), port, timeout, local_address, socket_options)


def _client(timeout: httpx.Timeout) -> httpx.Client:
    client = httpx.Client(timeout=timeout, headers={"user-agent": UA}, follow_redirects=False)
    proxied = any(m is not None for m in client._mounts.values())
    if not proxied:                              # behind a proxy the proxy makes the connection, and assert_public stands alone
        client._transport._pool._network_backend = PublicOnly()
    return client


def _get(client: httpx.Client, url: str, max_bytes: int, info: dict | None = None) -> tuple[bytes, str, str]:
    """GET with manual redirects (each hop re-checked) and a hard size cap. Fills `info["headers"]`."""
    for _ in range(6):
        assert_public(url)
        with client.stream("GET", url) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers.get("location", ""))
                continue
            if r.status_code >= 400:
                raise http_error(r.status_code)
            declared = int(r.headers.get("content-length") or 0)
            if declared > max_bytes:
                raise FetchError(f"File is larger than the {max_bytes // 1_048_576} MB limit.", code="too_large")
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise FetchError(f"File is larger than the {max_bytes // 1_048_576} MB limit.", code="too_large")
            if info is not None:
                info["headers"] = dict(r.headers)
            return bytes(buf), r.headers.get("content-type", ""), str(r.url)
    raise FetchError("Too many redirects.", code="fetch_http")


_REPORT_WORDS = re.compile(r"sustainab|esg|brsr|business.responsibility|responsib|climate|impact|environment|annual|integrated|csr", re.I)


def link_score(href: str, text: str, year_hint: int | None = None) -> int:
    """How report-like a PDF link on a landing page is. With a year hint, a link for that fiscal year
    ("2024-25", "FY25", "2025") is preferred and a link that names only other years is marked down."""
    blob = f"{href} {text}"
    score = len(_REPORT_WORDS.findall(blob)) + (2 if re.search(r"20[2-3]\d", blob) else 0)
    if year_hint:
        yy, prev = year_hint % 100, (year_hint - 1) % 100
        wanted = re.compile(rf"{year_hint - 1}\s*[-_/–]\s*(?:20)?{yy:02d}|fy\s*[-_']?\s*(?:20)?{yy:02d}(?!\d)|(?<!\d){prev:02d}\s*[-_/–]\s*{yy:02d}(?!\d)|(?<![\d-]){year_hint}(?![\d-])", re.I)
        years = {int(y) for y in re.findall(r"(?<!\d)(20[12]\d)(?!\d)", blob)}
        if wanted.search(blob):
            score += 4
        elif years and year_hint not in years and year_hint - 1 not in years:
            score -= 3
    return score


def fetch_pdf(url: str, *, max_mb: int = 80, timeout_s: int = 90, info: dict | None = None, year_hint: int | None = None) -> tuple[bytes, str]:
    """Return (pdf bytes, final url). If the URL is an HTML page, follow its most report-like PDF link.

    Pass `info={}` to receive the delivering response's headers in `info["headers"]` (provenance)."""
    max_bytes = max_mb * 1_048_576
    with _client(httpx.Timeout(timeout_s, connect=15)) as client:
        data, ctype, final = _get(client, url, max_bytes, info)
        if b"%PDF-" in data[:1024]:
            return data, final
        if "html" not in ctype.lower() and b"<html" not in data[:2048].lower():
            raise FetchError("The URL did not return a PDF.", code="not_pdf")
        html = data.decode("utf-8", errors="ignore")
        links = []
        for m in re.finditer(r"""href\s*=\s*["']([^"']+?\.pdf(?:\?[^"']*)?)["'][^>]*>(.*?)</a>""", html, re.I | re.S):
            href, text = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
            links.append((link_score(href, text, year_hint), urljoin(final, href)))
        links.sort(reverse=True)
        if not links or links[0][0] <= 0:
            raise FetchError("The URL is a web page without a sustainability-report PDF link. Paste the PDF link directly.", code="not_pdf")
        data, _, final2 = _get(client, links[0][1], max_bytes, info)
        if b"%PDF-" not in data[:1024]:
            raise FetchError("The linked file is not a PDF.", code="not_pdf")
        return data, final2
