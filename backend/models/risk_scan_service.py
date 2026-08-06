"""
Risk scan: berita nyata (RSS) + judgment Upside/Downside untuk Profil Risiko.
"""

from __future__ import annotations

import json
import re
from typing import Any

from models.insight_service import call_llm, _parse_llm_json
from models.news_search import build_risk_search_query, search_google_news

# Sinyal ekonomi positif (pertumbuhan, pemulihan, daya beli, investasi)
_POS = (
    "tumbuh",
    "pertumbuhan",
    "naik",
    "melonjak",
    "meningkat",
    "pulih",
    "pemulihan",
    "rekor",
    "kuat",
    "menguat",
    "positif",
    "surplus",
    "ekspansi",
    "optimis",
    "optimistis",
    "prospek cerah",
    "lompatan",
    "lonjakan",
    "melesat",
    "mendongkrak",
    "mendorong",
    "penopang",
    "pilar",
    "mesin utama",
    "daya tarik",
    "investasi masuk",
    "fdi",
    "inbound",
    "kunjungan wisata",
    "wisatawan meningkat",
    "okupansi naik",
    "permintaan kuat",
    "penyerapan tenaga",
    "lapangan kerja",
    "sejahtera",
    "stabil tinggi",
)

# Sinyal ekonomi negatif (kontraksi, tekanan, risiko)
_NEG = (
    "turun",
    "merosot",
    "anjlok",
    "melemah",
    "lemah",
    "kontraksi",
    "resesi",
    "tekanan",
    "tertekan",
    "risiko",
    "ancaman",
    "krisis",
    "defisit",
    "efisiensi",
    "phk",
    "pemutusan",
    "gelombang phk",
    "tergerus",
    "menurun",
    "penurunan",
    "lambat",
    "melambat",
    "pelemahan",
    "ketidakpastian",
    "inflasi tinggi",
    "harga melonjak",
    "mahal",
    "kelangkaan",
    "banjir",
    "bencana",
    "gangguan",
    "hambatan",
    "pembatalan",
    "boikot",
    "sanksi",
    "konflik",
    "perang",
    "wabah",
    "covid",
    "negatif",
    "buruk",
    "khawatir",
    "waspada",
    "rentan",
    "tergantung",
    "ketergantungan",
    "terguncang",
    "guncangan",
    "shock",
    "kerentanan",
    "rapuh",
    "monokultur",
    "overtourism",
    "over tourism",
    "kepadatan berlebih",
    "sampai kapan",
    "perlu dipercepat",
    "belum diversifikasi",
    "struktur timpang",
)

# Untuk inflasi: kenaikan harga = downside; penurunan inflasi = upside
_INFLASI_UP = (
    "inflasi turun",
    "inflasi mereda",
    "inflasi terkendali",
    "deflasi",
    "harga turun",
    "harga mereda",
    "stabil",
    "terkendali",
)
_INFLASI_DOWN = (
    "inflasi naik",
    "inflasi melonjak",
    "inflasi tinggi",
    "harga naik",
    "harga melonjak",
    "mahal",
    "kelangkaan",
    "tekanan harga",
    "cost push",
)


def _normalize_arah(v: Any) -> str:
    s = str(v or "").strip().lower()
    if s in ("upside", "up", "positif", "positive", "baik"):
        return "Upside"
    if s in ("downside", "down", "negatif", "negative", "buruk"):
        return "Downside"
    if s in ("netral", "neutral", "seimbang", "balanced"):
        return "Netral"
    if "up" in s:
        return "Upside"
    if "down" in s:
        return "Downside"
    return "Netral"


def _count_hits(text: str, phrases: tuple[str, ...]) -> int:
    return sum(1 for p in phrases if p in text)


def classify_arah(
    judul: str,
    ringkasan: str = "",
    *,
    section: str = "pdrb",
) -> str:
    """
    Judgment ekonomi dari judul/ringkasan berita.
    Upside  = sinyal positif bagi perekonomian / komponen
    Downside = sinyal negatif / tekanan risiko
    """
    text = f"{judul or ''} {ringkasan or ''}".lower()
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "Netral"

    # --- Inflasi: naik harga = downside; turun/terkendali = upside ---
    if section == "inflasi":
        pos = _count_hits(text, _INFLASI_UP) * 2
        neg = _count_hits(text, _INFLASI_DOWN) * 2
        if re.search(
            r"(harga|inflasi|pangan|bbm|energi).{0,30}(naik|melonjak|tinggi|mahal|lonjakan)",
            text,
        ):
            neg += 3
        if re.search(
            r"(harga|inflasi|pangan).{0,30}(turun|mereda|terkendali|rendah|stabil)",
            text,
        ):
            pos += 3
        if "deflasi" in text:
            pos += 2
        # sinyal ekonomi umum tetap dihitung tipis (bukan "naik/melonjak" generik)
        soft_pos = (
            "pulih",
            "pemulihan",
            "kuat",
            "menguat",
            "positif",
            "terkendali",
            "optimis",
        )
        soft_neg = (
            "tekanan",
            "tertekan",
            "risiko",
            "khawatir",
            "waspada",
            "kelangkaan",
            "gangguan",
        )
        pos += _count_hits(text, soft_pos)
        neg += _count_hits(text, soft_neg)
        if pos > neg and pos > 0:
            return "Upside"
        if neg > pos and neg > 0:
            return "Downside"
        return "Netral"

    # --- PDRB / pertumbuhan ---
    pos = _count_hits(text, _POS)
    neg = _count_hits(text, _NEG)

    # Negasi sederhana: "tidak tumbuh" / "belum pulih"
    if re.search(r"(tidak|belum|kurang)\s+(tumbuh|pulih|naik|kuat|positif)", text):
        pos = max(0, pos - 2)
        neg += 1
    if re.search(r"(tidak|belum|minim)\s+(risiko|tekanan|turun|lemah)", text):
        neg = max(0, neg - 2)
        pos += 1

    if pos > neg and pos > 0:
        return "Upside"
    if neg > pos and neg > 0:
        return "Downside"
    if pos == neg and pos > 0:
        if any(k in text for k in ("kontraksi", "krisis", "anjlok", "phk", "resesi")):
            return "Downside"
        if any(k in text for k in ("tumbuh", "rekor", "pulih", "surplus", "penopang", "pilar")):
            return "Upside"
        return "Netral"
    return "Netral"


def _build_isu_from_articles(
    articles: list[dict[str, Any]],
    *,
    section: str,
) -> list[dict[str, Any]]:
    out = []
    for a in articles:
        arah = classify_arah(
            a.get("judul") or "",
            a.get("ringkasan") or "",
            section=section,
        )
        out.append(
            {
                "judul": a["judul"],
                "url": a["url"],
                "ringkasan": a.get("ringkasan") or a["judul"],
                "sumber": a.get("sumber") or "Google News",
                "pub_date": a.get("pub_date"),
                "pub_year": a.get("pub_year"),
                "pub_month": a.get("pub_month"),
                "pub_label": a.get("pub_label"),
                "arah": arah,
            }
        )
    return out


def _fallback_analysis(
    isu: list[dict[str, Any]],
    komponen: str,
) -> dict[str, Any]:
    upside = [i["judul"] for i in isu if i.get("arah") == "Upside"]
    downside = [i["judul"] for i in isu if i.get("arah") == "Downside"]
    # jika semua Netral, tetap beri factor dari judul agar kartu tidak kosong
    if not upside and not downside and isu:
        for i in isu:
            a = classify_arah(i.get("judul") or "", i.get("ringkasan") or "")
            if a == "Upside":
                upside.append(i["judul"])
            elif a == "Downside":
                downside.append(i["judul"])

    n_up, n_down = len(upside), len(downside)
    if n_down > n_up:
        dominan = "Downside"
    elif n_up > n_down:
        dominan = "Upside"
    else:
        dominan = "Balanced"

    narasi_bits = []
    if n_up:
        narasi_bits.append(f"{n_up} berita cenderung upside (positif bagi perekonomian)")
    if n_down:
        narasi_bits.append(f"{n_down} berita cenderung downside (tekanan/risiko)")
    if not narasi_bits:
        narasi_bits.append("sinyal berita masih campuran/netral")

    return {
        "upside_factors": upside[:5] or (["Belum ada sinyal upside yang jelas"] if isu else []),
        "downside_factors": downside[:5] or (["Belum ada sinyal downside yang jelas"] if isu else []),
        "kesimpulan_dominan": dominan,
        "narasi_singkat": (
            f"Asesmen awal komponen {komponen}: " + "; ".join(narasi_bits) + ". "
            "Validasi lewat tautan berita sebelum asesmen final."
        ),
    }


def run_risk_scan(
    *,
    query: str,
    komponen: str,
    section: str = "pdrb",
    max_articles: int = 6,
) -> dict[str, Any]:
    search_q = build_risk_search_query(query, komponen, section)
    articles = search_google_news(search_q, max_results=max_articles)

    if not articles:
        articles = search_google_news(
            f"{query} Bali ekonomi",
            max_results=max_articles,
        )

    isu = _build_isu_from_articles(articles, section=section)
    analysis = _fallback_analysis(isu, komponen)
    source = "local"

    if articles:
        facts = {
            "komponen": komponen,
            "section": section,
            "query": query,
            "artikel": [
                {
                    "judul": a["judul"],
                    "url": a["url"],
                    "sumber": a.get("sumber"),
                    "pub_label": a.get("pub_label"),
                    "ringkasan": a.get("ringkasan"),
                    "arah_lokal": i.get("arah"),
                }
                for a, i in zip(articles, isu)
            ],
        }
        prompt = f"""Kamu analis ekonomi Bank Indonesia KPw Bali.
Berdasarkan HANYA daftar artikel berita nyata berikut, susun asesmen risiko untuk komponen "{komponen}" ({"PDRB" if section == "pdrb" else "Inflasi"}).

WAJIB balas HANYA JSON valid (tanpa markdown):
{{
  "isu": [
    {{
      "judul": "samakan/dekat dengan judul artikel",
      "url": "WAJIB salin URL persis dari daftar",
      "ringkasan": "1-2 kalimat dampak ekonomi",
      "arah": "Upside" | "Downside" | "Netral",
      "sumber": "nama sumber",
      "pub_label": "Bulan Tahun dari daftar jika ada"
    }}
  ],
  "upside_factors": ["faktor positif singkat"],
  "downside_factors": ["faktor negatif/risiko singkat"],
  "kesimpulan_dominan": "Upside" | "Downside" | "Balanced",
  "narasi_singkat": "2-3 kalimat untuk pimpinan"
}}

Aturan judgment arah (PENTING):
- Upside = berita POSITIF / bagus bagi perekonomian atau komponen (tumbuh, pulih, kuat, investasi naik, wisatawan naik, dll).
- Downside = berita NEGATIF / tekanan risiko (kontraksi, turun, PHK, bencana, harga tertekan, ketidakpastian, dll).
- Netral HANYA jika benar-benar tidak ada sinyal arah yang jelas.
- JANGAN menandai semua isu sebagai Netral. Mayoritas isu harus Upside atau Downside.
- Untuk Inflasi: kenaikan harga/inflasi = Downside; penurunan/terkendali = Upside.
- JANGAN membuat URL baru. Setiap isu.url harus salah satu URL dari daftar.
- Cantumkan pub_label jika tersedia.

DATA ARTIKEL (arah_lokal = hint klasifikasi lokal, boleh dikoreksi jika salah):
{json.dumps(facts, ensure_ascii=False, indent=2)}
"""
        raw, provider = call_llm(prompt, max_tokens=1800)
        if raw:
            parsed = _parse_llm_json(raw)
            if parsed:
                source = provider
                allowed = {a["url"]: a for a in articles}
                local_by_url = {i["url"]: i for i in isu}
                llm_isu = parsed.get("isu") if isinstance(parsed.get("isu"), list) else []
                merged: list[dict[str, Any]] = []
                for item in llm_isu:
                    if not isinstance(item, dict):
                        continue
                    u = (item.get("url") or "").strip()
                    if u not in allowed:
                        title = (item.get("judul") or "").strip().lower()
                        match = next(
                            (a for a in articles if title and title in a["judul"].lower()),
                            None,
                        )
                        if not match:
                            continue
                        base = match
                    else:
                        base = allowed[u]
                    local = local_by_url.get(base["url"], {})
                    arah = _normalize_arah(item.get("arah"))
                    # jika LLM bilang Netral, pakai judgment lokal bila ada sinyal
                    if arah == "Netral" and local.get("arah") in ("Upside", "Downside"):
                        arah = local["arah"]
                    if arah == "Netral":
                        arah = classify_arah(
                            item.get("judul") or base["judul"],
                            item.get("ringkasan") or base.get("ringkasan") or "",
                            section=section,
                        )
                    merged.append(
                        {
                            "judul": item.get("judul") or base["judul"],
                            "url": base["url"],
                            "ringkasan": item.get("ringkasan") or base.get("ringkasan") or "",
                            "sumber": item.get("sumber") or base.get("sumber") or "Google News",
                            "pub_date": base.get("pub_date"),
                            "pub_year": base.get("pub_year"),
                            "pub_month": base.get("pub_month"),
                            "pub_label": item.get("pub_label") or base.get("pub_label"),
                            "arah": arah,
                        }
                    )
                if merged:
                    isu = merged
                    analysis = _fallback_analysis(isu, komponen)

                ups = parsed.get("upside_factors")
                dns = parsed.get("downside_factors")
                if isinstance(ups, list) and ups:
                    analysis["upside_factors"] = [str(x) for x in ups if str(x).strip()][:5]
                if isinstance(dns, list) and dns:
                    analysis["downside_factors"] = [str(x) for x in dns if str(x).strip()][:5]
                dom = parsed.get("kesimpulan_dominan")
                if dom in ("Upside", "Downside", "Balanced"):
                    analysis["kesimpulan_dominan"] = dom
                elif isu:
                    analysis["kesimpulan_dominan"] = _fallback_analysis(isu, komponen)[
                        "kesimpulan_dominan"
                    ]
                if parsed.get("narasi_singkat"):
                    analysis["narasi_singkat"] = str(parsed["narasi_singkat"])

    # pastikan daftar faktor selaras dengan badge isu
    up_titles = [i["judul"] for i in isu if i.get("arah") == "Upside"]
    down_titles = [i["judul"] for i in isu if i.get("arah") == "Downside"]
    if up_titles and (
        not analysis["upside_factors"]
        or analysis["upside_factors"] == ["Belum ada sinyal upside yang jelas"]
    ):
        analysis["upside_factors"] = up_titles[:5]
    if down_titles and (
        not analysis["downside_factors"]
        or analysis["downside_factors"] == ["Belum ada sinyal downside yang jelas"]
    ):
        analysis["downside_factors"] = down_titles[:5]

    # Narasi & n_articles selalu mengikuti isu yang benar-benar ditampilkan
    # (hindari teks LLM "6 berita" padahal hanya 4 yang lolos merge)
    synced = _fallback_analysis(isu, komponen)
    analysis["narasi_singkat"] = synced["narasi_singkat"]
    if not analysis.get("kesimpulan_dominan"):
        analysis["kesimpulan_dominan"] = synced["kesimpulan_dominan"]

    return {
        "query": query,
        "search_query": search_q,
        "komponen": komponen,
        "section": section,
        "source": source,
        "n_articles": len(isu),
        "isu": isu,
        "upside_factors": analysis["upside_factors"],
        "downside_factors": analysis["downside_factors"],
        "kesimpulan_dominan": analysis["kesimpulan_dominan"],
        "narasi_singkat": analysis["narasi_singkat"],
        "note": (
            "Tautan dari Google News RSS. Badge Upside/Downside = judgment dampak ekonomi "
            "(positif vs tekanan risiko), bukan sekadar tone berita."
            if isu
            else "Tidak ada berita ditemukan untuk kata kunci ini. Coba ubah kata kunci."
        ),
    }
