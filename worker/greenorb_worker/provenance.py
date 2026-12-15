"""Where a PDF came from: its own metadata, the web address that served it, and file fingerprints.

Everything here is read from the file or from the HTTP response that delivered it; nothing is
guessed. The result is stored on the report (`esg.reports.provenance`) and shown on its page.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

_PDF_DATE = re.compile(r"D?:?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?\s*([Zz+\-])?\s*(\d{2})?'?(\d{2})?'?")


def pdf_date(raw: str | None) -> str | None:
    """PDF date string (D:YYYYMMDDHHmmSS+HH'mm') → ISO 8601, or None when it can't be read."""
    if not raw:
        return None
    m = _PDF_DATE.match(raw.strip())
    if not m:
        return None
    y, mo, d, h, mi, s, sign, th, tm = m.groups()
    try:
        tz = timezone.utc
        if sign in ("+", "-") and th:
            delta = timedelta(hours=int(th), minutes=int(tm or 0))
            tz = timezone(delta if sign == "+" else -delta)
        dt = datetime(int(y), int(mo or 1), int(d or 1), int(h or 0), int(mi or 0), int(s or 0), tzinfo=tz)
    except ValueError:
        return None
    if not 1990 <= dt.year <= 2100:
        return None
    return dt.isoformat()


def http_date(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return parsedate_to_datetime(raw).astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


def _s(v, n: int = 300) -> str | None:
    v = (v or "").strip().replace("\x00", "") if isinstance(v, str) else None
    return v[:n] if v else None


def pdf_info(metadata: dict | None, *, page_count: int | None = None) -> dict:
    """The document's own information dictionary, normalised."""
    m = metadata or {}
    out = {
        "title": _s(m.get("title")),
        "author": _s(m.get("author"), 200),
        "subject": _s(m.get("subject")),
        "keywords": _s(m.get("keywords")),
        "creator": _s(m.get("creator"), 200),
        "producer": _s(m.get("producer"), 200),
        "created": pdf_date(m.get("creationDate")),
        "modified": pdf_date(m.get("modDate")),
        "format": _s(m.get("format"), 20),
        "encrypted": bool(m.get("encryption")),
        "pages": page_count,
    }
    return {k: v for k, v in out.items() if v not in (None, "")}


def host_of(url: str | None) -> str | None:
    if not url:
        return None
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def http_info(headers) -> dict:
    """The parts of the HTTP response that say when and how the server delivered the file."""
    if not headers:
        return {}
    low = {str(k).lower(): v for k, v in dict(headers).items()}
    get = low.get
    out = {
        "last_modified": http_date(get("last-modified")),
        "etag": _s(get("etag"), 120),
        "content_type": _s(get("content-type"), 120),
        "content_length": int(get("content-length")) if (get("content-length") or "").isdigit() else None,
        "server": _s(get("server"), 80),
    }
    return {k: v for k, v in out.items() if v not in (None, "")}


def build(
    *,
    data: bytes,
    metadata: dict | None,
    page_count: int | None,
    report: dict,
    source_url: str | None = None,
    final_url: str | None = None,
    http: dict | None = None,
    local_path: str | None = None,
) -> dict:
    """Assemble the provenance record for one report."""
    now = datetime.now(timezone.utc).isoformat()
    if local_path:
        parts = local_path.replace("\\", "/").rstrip("/").split("/")
        # Only the file name and its folder: the rest of a local path is about the machine, not the report.
        source = {"kind": "local", "file_name": parts[-1][:250], "folder": parts[-2][:120] if len(parts) > 1 else None}
    elif source_url:
        source = {"kind": "url", "url": source_url[:2000], "host": host_of(source_url)}
        if final_url and final_url != source_url:
            source["final_url"] = final_url[:2000]
            source["final_host"] = host_of(final_url)
        if http:
            source["http"] = http
        source["fetched_at"] = now
    else:
        source = {"kind": "upload", "file_name": _s(report.get("file_name"), 250), "uploaded_at": _iso(report.get("created_at"))}
    return {
        "pdf": pdf_info(metadata, page_count=page_count),
        "file": {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
        "source": {k: v for k, v in source.items() if v not in (None, "")},
        "recorded_at": now,
    }


def _iso(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).isoformat()
    return str(v)
