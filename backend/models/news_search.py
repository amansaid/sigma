"""
Pencarian berita nyata untuk Profil Risiko SIGMA.

Sumber default: Google News RSS (link & tanggal publikasi nyata, tanpa API key).
"""

from __future__ import annotations

import html
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any


def _http_get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (compatible; SIGMA-RiskScanner/1.0; "
                "+https://localhost)"
            ),
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _clean_text(s: str | None) -> str:
    if not s:
        return ""
    t = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", t).strip()


def _parse_pub(pub: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "pub_date": None,
        "pub_year": None,
        "pub_month": None,
        "pub_label": None,
    }
    if not pub:
        return out
    dt = None
    try:
        dt = parsedate_to_datetime(pub)
    except (TypeError, ValueError, IndexError):
        try:
            dt = datetime.fromisoformat(pub.replace("Z", "+00:00"))
        except ValueError:
            dt = None
    if not dt:
        return out
    # normalize naive
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    months = [
        "",
        "Januari",
        "Februari",
        "Maret",
        "April",
        "Mei",
        "Juni",
        "Juli",
        "Agustus",
        "September",
        "Oktober",
        "November",
        "Desember",
    ]
    out["pub_date"] = dt.date().isoformat()
    out["pub_year"] = dt.year
    out["pub_month"] = dt.month
    out["pub_label"] = f"{months[dt.month]} {dt.year}"
    return out


def search_google_news(
    query: str,
    *,
    max_results: int = 6,
    lang: str = "id",
    country: str = "ID",
) -> list[dict[str, Any]]:
    """
    Cari berita via Google News RSS.
    Mengembalikan judul, url, sumber, dan tanggal publikasi (bulan/tahun).
    """
    q = (query or "").strip()
    if not q:
        return []

    params = {
        "q": q,
        "hl": lang,
        "gl": country,
        "ceid": f"{country}:{lang}",
    }
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)

    try:
        raw = _http_get(url)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
        return []

    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []

    items: list[dict[str, Any]] = []
    channel = root.find("channel")
    nodes = channel.findall("item") if channel is not None else root.findall(".//item")

    for node in nodes:
        title = _clean_text(node.findtext("title"))
        link = _clean_text(node.findtext("link"))
        source = _clean_text(node.findtext("source"))
        desc = _clean_text(node.findtext("description"))
        pub = node.findtext("pubDate")
        if not title or not link:
            continue
        meta = _parse_pub(pub)
        items.append(
            {
                "judul": title,
                "url": link,
                "sumber": source or "Google News",
                "ringkasan": desc[:280] if desc else "",
                **meta,
            }
        )
        if len(items) >= max_results:
            break
    return items


def build_risk_search_query(user_query: str, komponen: str, section: str) -> str:
    base = (user_query or "").strip()
    komp = (komponen or "").strip()
    loc = "Bali"
    theme = "PDRB" if section == "pdrb" else "inflasi"
    parts = [p for p in [base, komp, theme, loc] if p]
    # hindari query terlalu panjang
    return " ".join(parts)[:180]
