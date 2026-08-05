"""
AI Insight terstruktur untuk dashboard SIGMA (tampilan eksekutif).

Output JSON:
  summary, direction, direction_pct, compare_period,
  quality_label, quality_tone, mqi_score,
  forecast_table[], drivers[], risks[], recommendation[],
  technical_detail{}

- Default lokal (tanpa API key)
- Opsional LLM: DeepSeek (murah, prioritas) atau Anthropic Claude
  via DEEPSEEK_API_KEY / ANTHROPIC_API_KEY → JSON terstruktur
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any


SECTOR_PHENOMENA: dict[str, dict[str, list[str]]] = {
    "pertanian": {
        "up": [
            "Musim tanam/panen dan serapan produk lokal relatif mendukung",
            "Harga komoditas / NTP yang menopang daya beli petani",
            "Program pangan yang menambah penyerapan produksi lokal",
        ],
        "down": [
            "Cuaca ekstrem berpotensi menekan produksi",
            "Tekanan biaya produksi dan regenerasi tenaga kerja terbatas",
            "Volatilitas harga komoditas yang menahan momentum",
        ],
        "risk": [
            "Gangguan panen akibat anomali cuaca",
            "Penurunan daya beli petani jika harga jatuh",
            "Disrupsi distribusi antar wilayah",
        ],
    },
    "akmamin": {
        "up": [
            "Pemulihan kunjungan wisman dan tingkat hunian hotel",
            "Penambahan rute/frekuensi penerbangan langsung ke Bali",
            "Aktivitas F&B dan event yang menopang belanja wisatawan",
        ],
        "down": [
            "Ketidakpastian ekonomi negara sumber wisman",
            "Risiko travel advisory / geo-politik",
            "Persaingan destinasi yang menahan growth kedatangan",
        ],
        "risk": [
            "Penurunan willingness to travel dari pasar utama",
            "Shock eksternal yang memukul okupansi secara tiba-tiba",
            "Tekanan biaya operasional akomodasi",
        ],
    },
    "perdagangan": {
        "up": [
            "Daya beli rumah tangga dan perdagangan eceran relatif terjaga",
            "Transaksi digital / QRIS yang mendukung omzet",
            "Kredit konsumsi yang menopang belanja",
        ],
        "down": [
            "Motif berjaga-jaga konsumen di tengah ketidakpastian",
            "Tekanan harga dan biaya distribusi",
            "Perlambatan permintaan barang tahan lama",
        ],
        "risk": [
            "Pelemahan daya beli yang menekan volume eceran",
            "Gangguan rantai pasok dan logistik",
            "Persaingan harga yang menekan margin",
        ],
    },
    "transgud": {
        "up": [
            "Arus penumpang dan kargo seiring pemulihan pariwisata",
            "Ekspansi konektivitas udara/laut",
            "Aktivitas pergudangan yang mengikuti volume perdagangan",
        ],
        "down": [
            "Fluktuasi volume penumpang internasional",
            "Tekanan biaya BBM / logistik",
            "Gangguan operasional bandara/pelabuhan",
        ],
        "risk": [
            "Volatilitas kedatangan penumpang",
            "Kenaikan biaya bahan bakar",
            "Gangguan cuaca terhadap operasional angkutan",
        ],
    },
    "konstruksi": {
        "up": [
            "Realisasi proyek infrastruktur dan investasi nilai tinggi",
            "Penyerapan kredit / material konstruksi yang mendukung proyek",
            "Pipeline properti wisata dan konektivitas",
        ],
        "down": [
            "Ketidakpastian investasi yang menunda proyek",
            "Kenaikan harga material",
            "Kendala lahan / perizinan",
        ],
        "risk": [
            "Penundaan realisasi proyek strategis",
            "Lonjakan harga material konstruksi",
            "Pembatasan perizinan yang memperlambat groundbreaking",
        ],
    },
    "pdrb_bali": {
        "up": [
            "Momentum pariwisata, investasi, dan konsumsi domestik",
            "Perbaikan konektivitas dan pipeline proyek",
            "Permintaan agregat yang relatif menopang pertumbuhan",
        ],
        "down": [
            "Ketidakpastian global yang menular ke wisman dan investasi",
            "Risiko cuaca dan harga pangan terhadap konsumsi riil",
            "Perlambatan mitra dagang / sumber wisatawan",
        ],
        "risk": [
            "Shock eksternal terhadap pariwisata Bali",
            "Penundaan investasi infrastruktur",
            "Tekanan inflasi pangan terhadap daya beli",
        ],
    },
    "pdb_nasional": {
        "up": [
            "Permintaan domestik nasional relatif stabil",
            "Kebijakan yang menopang pertumbuhan",
            "Indikator leading yang sejalan dengan proyeksi",
        ],
        "down": [
            "Tekanan eksternal (nilai tukar, suku bunga global)",
            "Pelemahan mitra dagang",
            "Ketidakpastian kebijakan yang menahan investasi",
        ],
        "risk": [
            "Volatilitas nilai tukar",
            "Perlambatan ekspor",
            "Pengetatan kondisi keuangan global",
        ],
    },
}


def _fmt(v: Any, nd: int = 2) -> str:
    try:
        if v is None:
            return "-"
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return "-"


def _pct(a: Any, b: Any) -> float | None:
    try:
        a = float(a)
        b = float(b)
        if a == 0:
            return None
        return (b - a) / abs(a) * 100.0
    except (TypeError, ValueError):
        return None


def _quality_tone(category: str | None, score: Any) -> str:
    cat = (category or "").lower()
    if "sangat baik" in cat or cat == "baik":
        return "good"
    if "cukup" in cat:
        return "fair"
    if "kurang" in cat or "tidak layak" in cat:
        return "poor"
    try:
        s = float(score)
        if s >= 70:
            return "good"
        if s >= 55:
            return "fair"
        return "poor"
    except (TypeError, ValueError):
        return "fair"


def _direction_from_pct(pct: float | None) -> str:
    if pct is None:
        return "flat"
    if pct > 0.5:
        return "up"
    if pct < -0.5:
        return "down"
    return "flat"


def _pick(sector: str, key: str, n: int = 4) -> list[str]:
    bucket = SECTOR_PHENOMENA.get(sector.lower().strip(), SECTOR_PHENOMENA["pdrb_bali"])
    return list(bucket.get(key, []))[:n]


def build_structured_insight(payload: dict[str, Any]) -> dict[str, Any]:
    """Susun insight JSON untuk UI eksekutif."""
    sector = str(payload.get("sector") or "pdrb_bali")
    sector_name = str(payload.get("sector_name") or sector)
    model_type = str(payload.get("model_type") or "-").upper()
    target = str(payload.get("target_label") or "PDRB")
    last_period = payload.get("last_period") or "-"
    n_obs = payload.get("n_obs")
    mqi = payload.get("mqi") or {}
    rs = payload.get("raw_stats") or {}
    actual = payload.get("actual") or []
    forecast = payload.get("forecast") or []
    coefficients = payload.get("coefficients") or []
    risk_notes = payload.get("risk_notes") or []
    data_table = payload.get("data_table") or []

    last_act = actual[-1] if actual else None
    first_fc = forecast[0] if forecast else None

    vs_last = None
    if last_act and first_fc:
        vs_last = _pct(last_act.get("y"), first_fc.get("y_hat"))

    direction = _direction_from_pct(vs_last)
    mqi_score = mqi.get("score")
    mqi_cat = mqi.get("category") or "-"
    tone = _quality_tone(mqi_cat if isinstance(mqi_cat, str) else None, mqi_score)

    # Ringkasan 1 kalimat (<10 detik)
    if direction == "up":
        arah_kata = "naik"
    elif direction == "down":
        arah_kata = "turun"
    else:
        arah_kata = "relatif stabil"

    pct_txt = _fmt(abs(vs_last)) if vs_last is not None else "-"
    if direction == "flat":
        summary = (
            f"{sector_name} diproyeksikan {arah_kata} pada kuartal berikutnya "
            f"dibanding {last_period}."
        )
    else:
        summary = (
            f"{sector_name} diproyeksikan {arah_kata} {pct_txt}% pada kuartal berikutnya "
            f"dibanding realisasi {last_period}."
        )

    forecast_table = [
        {
            "period": f.get("period"),
            "value": f.get("y_hat"),
            "ci_lower": f.get("ci_lower"),
            "ci_upper": f.get("ci_upper"),
        }
        for f in forecast
    ]

    # Drivers: fenomena searah + upside dari risk notes (ringkas)
    drivers = _pick(sector, "up" if direction != "down" else "down", 4)
    # Risks: selalu downside spesifik sektor + dari profil risiko
    risks = _pick(sector, "risk", 3)
    for note in risk_notes:
        if isinstance(note, str) and note.strip():
            # Ambil potongan downside jika ada
            low = note.lower()
            if "downside" in low or "dominan downside" in low or "risiko" in low:
                short = note.split("downside")[-1].strip(" :—-") if "downside" in low else note
                short = re.sub(r"\s+", " ", short).strip()
                if short and short not in risks and len(risks) < 5:
                    risks.append(short[:160])
    risks = risks[:3]

    if tone == "good":
        rec = [
            "Gunakan proyeksi ini sebagai baseline asesmen dan pantau indikator leading terkait sektor.",
            "Siapkan catatan singkat untuk pimpinan fokus pada arah kuartal depan dan 1-2 risiko utama.",
        ]
    elif tone == "fair":
        rec = [
            "Pakai proyeksi sebagai referensi, sertakan skenario alternatif (baseline vs downside).",
            "Validasi arah model dengan indikator high-frequency sebelum dibawa ke forum pimpinan.",
        ]
    else:
        rec = [
            "Jangan andalkan satu angka titik; tekankan ketidakpastian model dan rentang skenario.",
            "Prioritaskan pemantauan indikator sektoral dan update asesmen jika data baru tersedia.",
        ]

    sig_vars = []
    for c in coefficients:
        if c.get("variable") == "Intercept":
            continue
        try:
            pv = c.get("p_value")
            if pv is not None and float(pv) < 0.05:
                sig_vars.append(
                    {
                        "name": c.get("variable"),
                        "coefficient": c.get("coefficient"),
                        "p_value": c.get("p_value"),
                        "vif": c.get("vif"),
                    }
                )
        except (TypeError, ValueError):
            continue

    actual_tail = [
        {"period": a.get("period"), "y": a.get("y"), "fitted": a.get("fitted")}
        for a in (actual[-8:] if actual else [])
    ]

    return {
        "summary": summary,
        "direction": direction,
        "direction_pct": None if vs_last is None else round(float(vs_last), 2),
        "compare_period": last_period,
        "sector_name": sector_name,
        "target_label": target,
        "quality_label": mqi_cat if mqi_cat != "-" else "Belum dinilai",
        "quality_tone": tone,
        "mqi_score": mqi_score,
        "forecast_table": forecast_table,
        "drivers": drivers[:5],
        "risks": risks[:3],
        "recommendation": rec[:2],
        "technical_detail": {
            "model_type": model_type,
            "n_obs": n_obs,
            "last_period": last_period,
            "mqi_score": mqi_score,
            "mqi_category": mqi_cat,
            "mape": rs.get("mape"),
            "adj_r2": rs.get("adj_r2"),
            "durbin_watson": rs.get("durbin_watson"),
            "f_pvalue": rs.get("f_pvalue"),
            "max_vif": rs.get("max_vif"),
            "aic": rs.get("aic"),
            "significant_vars": sig_vars,
            "actual_tail": actual_tail,
            "data_table": data_table,
        },
    }


def _llm_prompt(base: dict[str, Any], payload: dict[str, Any]) -> str:
    """Minta LLM mengembalikan JSON terstruktur (bukan paragraf bebas)."""
    facts = {
        "sector_name": base.get("sector_name"),
        "target_label": base.get("target_label"),
        "direction": base.get("direction"),
        "direction_pct": base.get("direction_pct"),
        "compare_period": base.get("compare_period"),
        "quality_label": base.get("quality_label"),
        "mqi_score": base.get("mqi_score"),
        "forecast_table": base.get("forecast_table"),
        "technical_detail": {
            k: base["technical_detail"].get(k)
            for k in (
                "model_type",
                "n_obs",
                "mqi_score",
                "mqi_category",
                "mape",
                "adj_r2",
                "durbin_watson",
                "significant_vars",
            )
        },
        "risk_notes_from_analyst": payload.get("risk_notes") or [],
        "seed_drivers": base.get("drivers"),
        "seed_risks": base.get("risks"),
    }
    return f"""Kamu ekonom Bank Indonesia KPw Bali. Susun AI Insight untuk PIMPINAN (bukan analis teknis).

WAJIB balas HANYA JSON valid (tanpa markdown backticks), skema:
{{
  "summary": "1 kalimat kesimpulan: sektor, arah naik/turun/stabil, % jika ada, dibanding periode apa",
  "direction": "up" | "down" | "flat",
  "direction_pct": number|null,
  "compare_period": "string",
  "quality_label": "string",
  "quality_tone": "good" | "fair" | "poor",
  "mqi_score": number|null,
  "forecast_table": [{{"period":"...","value":number}}],
  "drivers": ["maks 5 bullet non-teknis, singkat"],
  "risks": ["maks 3 bullet downside paling relevan"],
  "recommendation": ["1-2 bullet actionable manajerial"],
  "technical_detail": {{}}
}}

Aturan:
- JANGAN sebut p-value, DW, Adj R², VIF, MAPE di summary/drivers/risks/recommendation.
- Pakai bahasa manajerial, mudah dibaca <10 detik di summary.
- Pertahankan angka arah/proyeksi sesuai fakta di bawah; jangan mengarang angka baru.
- technical_detail boleh dikosongkan {{}} — backend akan mengisi statistik.

FAKTA MODEL (jangan diubah angkanya):
{json.dumps(facts, ensure_ascii=False, indent=2)}
"""


def _resolve_provider() -> str:
    """
    Pilih provider LLM:
    - SIGMA_LLM_PROVIDER=deepseek|anthropic|auto (default auto)
    - auto: DeepSeek jika ada DEEPSEEK_API_KEY, else Anthropic jika ada ANTHROPIC_API_KEY
    """
    forced = os.environ.get("SIGMA_LLM_PROVIDER", "auto").strip().lower()
    has_ds = bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())
    has_ant = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    if forced in ("deepseek", "anthropic", "none"):
        return forced
    if has_ds:
        return "deepseek"
    if has_ant:
        return "anthropic"
    return "none"


def _call_deepseek(prompt: str, max_tokens: int = 1600) -> str | None:
    """DeepSeek Chat API (OpenAI-compatible) — biasanya paling murah."""
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        return None
    base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.3,
    }
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "content-type": "application/json",
            "authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        if not choices:
            return None
        msg = choices[0].get("message") or {}
        text = (msg.get("content") or "").strip()
        return text or None
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, KeyError, IndexError):
        return None


def _call_anthropic(prompt: str, max_tokens: int = 1600) -> str | None:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return None
    body = {
        "model": os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parts = [
            c.get("text", "")
            for c in data.get("content", [])
            if isinstance(c, dict) and c.get("type") == "text"
        ]
        text = "".join(parts).strip()
        return text or None
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError):
        return None


def call_llm(prompt: str, max_tokens: int = 1600) -> tuple[str | None, str]:
    """
    Panggil LLM sesuai provider aktif.
    Return: (text|None, provider_name)
    provider_name: deepseek | anthropic | none
    """
    provider = _resolve_provider()
    if provider == "deepseek":
        return _call_deepseek(prompt, max_tokens=max_tokens), "deepseek"
    if provider == "anthropic":
        return _call_anthropic(prompt, max_tokens=max_tokens), "anthropic"
    return None, "none"


def llm_status() -> dict[str, Any]:
    provider = _resolve_provider()
    return {
        "provider": provider,
        "deepseek_configured": bool(os.environ.get("DEEPSEEK_API_KEY", "").strip()),
        "anthropic_configured": bool(os.environ.get("ANTHROPIC_API_KEY", "").strip()),
        "deepseek_model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        "anthropic_model": os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
    }


def _parse_llm_json(raw: str) -> dict[str, Any] | None:
    try:
        clean = raw.replace("```json", "").replace("```", "").strip()
        start = clean.find("{")
        end = clean.rfind("}")
        if start < 0 or end < 0:
            return None
        obj = json.loads(clean[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def _merge_llm(base: dict[str, Any], llm: dict[str, Any]) -> dict[str, Any]:
    """Gabungkan hasil LLM ke base; angka teknis & forecast tetap dari base jika LLM kosong/salah."""
    out = dict(base)
    for key in ("summary", "direction", "quality_label", "quality_tone", "compare_period"):
        if llm.get(key) not in (None, ""):
            out[key] = llm[key]
    if isinstance(llm.get("direction_pct"), (int, float)):
        out["direction_pct"] = llm["direction_pct"]
    if isinstance(llm.get("drivers"), list) and llm["drivers"]:
        out["drivers"] = [str(x).strip() for x in llm["drivers"] if str(x).strip()][:5]
    if isinstance(llm.get("risks"), list) and llm["risks"]:
        out["risks"] = [str(x).strip() for x in llm["risks"] if str(x).strip()][:3]
    if isinstance(llm.get("recommendation"), list) and llm["recommendation"]:
        out["recommendation"] = [str(x).strip() for x in llm["recommendation"] if str(x).strip()][:2]
    # forecast_table: prefer base (angka model); only fill if base empty
    if not out.get("forecast_table") and isinstance(llm.get("forecast_table"), list):
        out["forecast_table"] = llm["forecast_table"]
    # technical_detail always from base (angka resmi)
    out["technical_detail"] = base.get("technical_detail") or {}
    if out.get("direction") not in ("up", "down", "flat"):
        out["direction"] = base.get("direction", "flat")
    if out.get("quality_tone") not in ("good", "fair", "poor"):
        out["quality_tone"] = base.get("quality_tone", "fair")
    return out


# Kompatibilitas lama
def build_local_insight(payload: dict[str, Any]) -> str:
    s = build_structured_insight(payload)
    return s.get("summary") or ""


def generate_insight(payload: dict[str, Any], prefer_llm: bool = True) -> dict[str, Any]:
    structured = build_structured_insight(payload)
    status = llm_status()
    source = "local"
    note = (
        "Insight disusun lokal dari hasil model (tanpa biaya API). "
        "Untuk narasi AI murah: set DEEPSEEK_API_KEY lalu restart server. "
        "Alternatif: ANTHROPIC_API_KEY (Claude, lebih mahal)."
    )

    if prefer_llm:
        raw, provider = call_llm(_llm_prompt(structured, payload), max_tokens=1800)
        if raw:
            parsed = _parse_llm_json(raw)
            label = "DeepSeek" if provider == "deepseek" else ("Claude" if provider == "anthropic" else provider)
            if parsed:
                structured = _merge_llm(structured, parsed)
                source = provider
                note = f"Narasi diperhalus {label}; angka proyeksi & statistik dari hasil model."
            else:
                note = (
                    f"{label} merespons tetapi bukan JSON valid — memakai struktur lokal. "
                    + note
                )
        elif status["provider"] != "none":
            note = (
                f"Provider {status['provider']} dikonfigurasi tetapi gagal dipanggil — memakai insight lokal. "
                "Periksa API key / koneksi internet."
            )

    text_fallback = structured.get("summary") or ""

    return {
        "insight": structured,
        "text": text_fallback,
        "source": source,
        "note": note,
        "llm": status,
    }
