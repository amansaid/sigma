"""
SIGMA Backend — FastAPI
Tahap 1: upload + parser
Tahap 2: forecast MLR + MQI
Tahap 3: forecast ARIMA + MQI tereduksi
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pathlib import Path

from data.excel_parser import SECTOR_SCHEMAS, get_sector_variables, parse_excel
from data.persist import (
    data_dir,
    delete_history,
    list_history,
    load_active_excel_bytes,
    load_active_meta,
    load_history_bytes,
    load_history_state,
    load_risk_profile,
    load_tracking_asesmen,
    reset_app_data,
    clear_active_excel,
    save_active_excel,
    save_history_snapshot,
    save_risk_profile,
    save_tracking_asesmen,
)
from models.arima_service import run_arima
from models.mlr_service import run_mlr
from models.shock_service import run_shock_simulation
from models.mqi_service import MQI_INDICATOR_INFO
from models.suggest_service import suggest_best_variables
from models.insight_service import generate_insight

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"

app = FastAPI(
    title="SIGMA Forecasting API",
    description="Backend forecasting PDRB sektoral Bali (ARIMA + MLR)",
    version="0.5.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory store: dataset_id → parsed workbook (di-restore dari disk saat boot)
DATASETS: dict[str, dict[str, Any]] = {}
ACTIVE_DATASET_ID: str | None = None


def _restore_active_dataset() -> None:
    """Muat Excel terakhir dari disk ke RAM (setelah restart / redeploy)."""
    global ACTIVE_DATASET_ID
    loaded = load_active_excel_bytes()
    if not loaded:
        return
    dataset_id, filename, content = loaded
    if not dataset_id or not content:
        return
    try:
        parsed = parse_excel(content, filename=filename)
        DATASETS[dataset_id] = parsed
        ACTIVE_DATASET_ID = dataset_id
    except Exception as exc:
        print(f"[SIGMA] Gagal restore Excel aktif: {exc}")


@app.on_event("startup")
def on_startup() -> None:
    data_dir()  # pastikan folder ada
    _restore_active_dataset()
    print(f"[SIGMA] data_dir={data_dir()} active={ACTIVE_DATASET_ID}")


class MLRForecastRequest(BaseModel):
    dataset_id: str
    sector: str
    independent_vars: list[str] = Field(..., min_length=1)
    horizon: int = Field(default=4, ge=1, le=8)
    missing_strategy: Literal["exclude", "interpolate"] = "exclude"
    future_mode: Literal["naive_growth", "manual"] = "naive_growth"
    future_input: dict[str, list[float]] | None = None


class ARIMAForecastRequest(BaseModel):
    dataset_id: str
    sector: str
    horizon: int = Field(default=4, ge=1, le=8)
    auto: bool = True
    order: list[int] | None = Field(
        default=None,
        description="Manual [p,d,q] jika auto=false",
        min_length=3,
        max_length=3,
    )
    seasonal: bool = False
    alpha: float = Field(default=0.05, gt=0, lt=1)
    series_key: str | None = Field(
        default=None,
        description="Key variabel yang diproyeksikan (target PDRB atau independen). Default=target.",
    )


class ShockSimulationRequest(BaseModel):
    model_id: str
    shock_values: dict[str, float] = Field(default_factory=dict)


class SuggestVarsRequest(BaseModel):
    dataset_id: str
    sector: str
    missing_strategy: Literal["exclude", "interpolate"] = "exclude"
    max_vars: int | None = Field(default=None, ge=1, le=10)
    top_n: int = Field(default=5, ge=1, le=15)


class AIInsightRequest(BaseModel):
    """Payload untuk menyusun AI Insight dari hasil forecast."""
    sector: str
    sector_name: str | None = None
    model_type: str | None = None
    target_label: str | None = None
    last_period: str | None = None
    horizon: int | None = None
    n_obs: int | None = None
    mqi: dict[str, Any] | None = None
    raw_stats: dict[str, Any] | None = None
    actual: list[dict[str, Any]] | None = None
    forecast: list[dict[str, Any]] | None = None
    coefficients: list[dict[str, Any]] | None = None
    risk_notes: list[str] | None = None
    data_snapshot: str | None = None
    data_table: list[dict[str, Any]] | None = None
    prefer_llm: bool = True


@app.get("/")
def root():
    if (FRONTEND_DIR / "index.html").exists():
        return RedirectResponse(url="/app/")
    return {
        "service": "SIGMA Forecasting API",
        "version": "0.4.0",
        "stage": 4,
        "endpoints": [
            "POST /api/upload",
            "GET  /api/template/excel",
            "GET  /api/sectors",
            "GET  /api/sectors/{sector}/variables",
            "GET  /api/datasets/{dataset_id}/summary",
            "GET  /api/datasets/{dataset_id}/sectors/{sector}/data",
            "POST /api/forecast/mlr",
            "POST /api/forecast/arima",
            "GET  /app/  (frontend)",
        ],
    }


@app.get("/app")
@app.get("/app/")
def serve_app():
    index = FRONTEND_DIR / "index.html"
    if not index.exists():
        raise HTTPException(status_code=404, detail="frontend/index.html tidak ditemukan.")
    return FileResponse(index)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "active_dataset_id": ACTIVE_DATASET_ID,
        "data_dir": str(data_dir()),
        "has_risk_profile": load_risk_profile() is not None,
    }


@app.get("/api/datasets/active")
def get_active_dataset():
    """Dataset Excel aktif yang tersimpan di disk (survive restart jika ada volume)."""
    if not ACTIVE_DATASET_ID or ACTIVE_DATASET_ID not in DATASETS:
        raise HTTPException(status_code=404, detail="Belum ada Excel tersimpan. Upload dulu.")
    ds = DATASETS[ACTIVE_DATASET_ID]
    meta = load_active_meta() or {}
    return {
        "dataset_id": ACTIVE_DATASET_ID,
        "filename": ds.get("filename") or meta.get("filename"),
        "sheets_found": ds.get("sheets_found"),
        "summary": ds.get("summary") or meta.get("summary") or [],
        "message": "Dataset aktif dimuat dari penyimpanan server.",
    }


class RiskProfilePayload(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)


@app.get("/api/persist/risk-profile")
def get_risk_profile():
    """Profil risiko — independen dari Excel; selalu tersimpan di server."""
    stored = load_risk_profile()
    if not stored:
        return {"data": {"pdrb": [], "inflasi": []}, "meta": {}, "empty": True}
    return {
        "data": stored.get("data") or {"pdrb": [], "inflasi": []},
        "meta": stored.get("meta") or {},
        "empty": False,
    }


@app.put("/api/persist/risk-profile")
def put_risk_profile(body: RiskProfilePayload):
    """Simpan profil risiko ke disk (tidak ikut terhapus saat Excel diganti)."""
    payload = {"data": body.data, "meta": body.meta}
    save_risk_profile(payload)
    return {"ok": True, "message": "Profil risiko disimpan di server."}


class HistorySaveRequest(BaseModel):
    label: str | None = None
    note: str | None = None
    # State lengkap saat snapshot (risiko, tracking, asesmen)
    risk_profile: dict[str, Any] | None = None
    tracking: dict[str, Any] | None = None
    tracking_asesmen: dict[str, Any] | None = None
    allow_empty_excel: bool = False


class TrackingAsesmenPayload(BaseModel):
    meta: dict[str, Any] = Field(default_factory=dict)
    slides: dict[str, Any] = Field(default_factory=dict)


@app.post("/api/reset")
def post_reset_all():
    """Kosongkan Excel aktif + profil risiko + asesmen tracking (history tetap aman)."""
    global ACTIVE_DATASET_ID
    DATASETS.clear()
    ACTIVE_DATASET_ID = None
    payload = reset_app_data()
    return {
        "ok": True,
        "message": "Data aktif dikosongkan (Excel, risiko, asesmen). History snapshot tidak dihapus.",
        "bundle": {
            "risk_profile": payload["risk_profile"],
            "tracking_asesmen": payload["tracking_asesmen"],
            "empty_excel": True,
        },
    }


@app.get("/api/history")
def get_history_list():
    """Daftar snapshot yang disimpan manual (Excel + state)."""
    return {"items": list_history()}


@app.post("/api/history")
def post_history_save(body: HistorySaveRequest = HistorySaveRequest()):
    """Simpan Excel aktif + profil risiko + tracking + asesmen ke history."""
    bundle = {
        "risk_profile": body.risk_profile,
        "tracking": body.tracking,
        "tracking_asesmen": body.tracking_asesmen,
        "empty_excel": body.allow_empty_excel and load_active_excel_bytes() is None,
    }
    try:
        entry = save_history_snapshot(
            label=body.label,
            note=body.note,
            bundle=bundle,
            allow_empty_excel=body.allow_empty_excel,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal simpan history: {exc}") from exc
    msg = "Snapshot lengkap disimpan (Excel + risiko + tracking + asesmen)."
    if entry.get("empty_excel"):
        msg = "Snapshot kosong disimpan (tanpa Excel — cocok untuk label 'reset data')."
    return {"ok": True, "item": entry, "message": msg}


@app.post("/api/history/{history_id}/restore")
def post_history_restore(history_id: str):
    """Muat ulang snapshot: Excel aktif + kembalikan state risiko/tracking/asesmen."""
    loaded = load_history_bytes(history_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="History tidak ditemukan.")
    entry, content = loaded
    state = load_history_state(history_id) or {}
    empty_excel = bool(entry.get("empty_excel") or state.get("empty_excel") or not content)

    global ACTIVE_DATASET_ID
    DATASETS.clear()
    ACTIVE_DATASET_ID = None
    dataset_id = None
    parsed_summary: list = []
    parsed_filename = entry.get("filename") or ""
    sheets_found: list = []

    if not empty_excel:
        filename = entry.get("filename") or "history.xlsx"
        try:
            parsed = parse_excel(content, filename=filename)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Gagal memproses Excel history: {exc}") from exc

        dataset_id = str(uuid.uuid4())
        DATASETS[dataset_id] = parsed
        ACTIVE_DATASET_ID = dataset_id
        parsed_summary = parsed.get("summary") or []
        parsed_filename = parsed["filename"]
        sheets_found = parsed.get("sheets_found") or []
        try:
            save_active_excel(dataset_id, parsed["filename"], content, summary=parsed.get("summary"))
        except Exception as exc:
            print(f"[SIGMA] Gagal simpan Excel history ke aktif: {exc}")
    else:
        try:
            clear_active_excel()
        except Exception as exc:
            print(f"[SIGMA] Gagal clear Excel saat restore kosong: {exc}")

    # Terapkan state ke file aktif di server agar konsisten setelah restore
    risk = state.get("risk_profile")
    if isinstance(risk, dict) and (risk.get("data") is not None or risk.get("meta") is not None):
        try:
            save_risk_profile({
                "data": risk.get("data") or {"pdrb": [], "inflasi": []},
                "meta": risk.get("meta") or {},
            })
        except Exception as exc:
            print(f"[SIGMA] Gagal restore risk profile dari history: {exc}")
    elif empty_excel:
        save_risk_profile({"data": {"pdrb": [], "inflasi": []}, "meta": {}})

    asm = state.get("tracking_asesmen")
    if isinstance(asm, dict):
        try:
            save_tracking_asesmen({
                "meta": asm.get("meta") or {},
                "slides": asm.get("slides") or {},
            })
        except Exception as exc:
            print(f"[SIGMA] Gagal restore asesmen dari history: {exc}")
    elif empty_excel:
        save_tracking_asesmen({"meta": {}, "slides": {}})

    return {
        "dataset_id": dataset_id,
        "filename": parsed_filename,
        "sheets_found": sheets_found,
        "summary": parsed_summary,
        "history_id": history_id,
        "label": entry.get("label"),
        "empty_excel": empty_excel,
        "bundle": {
            "risk_profile": risk if isinstance(risk, dict) else (
                {"data": {"pdrb": [], "inflasi": []}, "meta": {}} if empty_excel else None
            ),
            "tracking": state.get("tracking") if isinstance(state.get("tracking"), dict) else (
                {"period": {}, "data": [], "fromExcel": False} if empty_excel else None
            ),
            "tracking_asesmen": asm if isinstance(asm, dict) else (
                {"meta": {}, "slides": {}} if empty_excel else None
            ),
            "has_bundle": bool(state) or empty_excel,
            "empty_excel": empty_excel,
        },
        "message": (
            f"Snapshot '{entry.get('label')}' dimuat (data kosong / reset)."
            if empty_excel
            else (
                f"Snapshot '{entry.get('label')}' dimuat: Excel + "
                + ("state lengkap." if state else "Excel saja (snapshot lama tanpa state).")
            )
        ),
        "persisted": True,
    }


@app.delete("/api/history/{history_id}")
def delete_history_item(history_id: str):
    if not delete_history(history_id):
        raise HTTPException(status_code=404, detail="History tidak ditemukan.")
    return {"ok": True, "message": "History dihapus."}


@app.get("/api/persist/tracking-asesmen")
def get_tracking_asesmen():
    stored = load_tracking_asesmen()
    if not stored:
        return {"meta": {}, "slides": {}, "empty": True}
    return {
        "meta": stored.get("meta") or {},
        "slides": stored.get("slides") or {},
        "empty": False,
    }


@app.put("/api/persist/tracking-asesmen")
def put_tracking_asesmen(body: TrackingAsesmenPayload):
    save_tracking_asesmen({"meta": body.meta, "slides": body.slides})
    return {"ok": True, "message": "Asesmen tracking disimpan di server."}


@app.get("/api/sectors")
def list_sectors():
    return {
        "sectors": [
            {
                "key": key,
                "display_name": schema["display_name"],
                "sheet_name": schema["sheet_name"],
                "kind": schema["kind"],
                "target_column": "D",
                "independents_note": "Discovered automatically from Excel columns E→right on upload",
            }
            for key, schema in SECTOR_SCHEMAS.items()
        ]
    }


@app.get("/api/sectors/{sector}/variables")
def sector_variables(sector: str, dataset_id: str | None = None):
    """
    Metadata variabel.
    Jika dataset_id diberikan → independen dari discovery Excel (fleksibel).
    Tanpa dataset → stub target saja.
    """
    if dataset_id:
        ds = DATASETS.get(dataset_id)
        if not ds:
            raise HTTPException(status_code=404, detail="Dataset tidak ditemukan. Upload ulang.")
        key = sector.lower().strip()
        if key not in ds["sectors"]:
            raise HTTPException(
                status_code=404,
                detail=f"Sektor '{sector}' tidak ada. Pilihan: {list(ds['sectors'])}",
            )
        payload = ds["sectors"][key]
        return {
            "sector": key,
            "display_name": payload["display_name"],
            "kind": payload.get("kind"),
            "sheet_name": payload["sheet_name"],
            "target": payload["target"],
            "independents": payload["independents"],
            "dataset_id": dataset_id,
        }
    try:
        return get_sector_variables(sector)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


TEMPLATE_EXCEL_PATH = FRONTEND_DIR / "assets" / "Sigma_Trial_3_V2.xlsx"
TEMPLATE_EXCEL_DOWNLOAD_NAME = "Sigma Trial 3 V2.xlsx"


@app.get("/api/template/excel")
def download_excel_template():
    """Unduh template Excel SIGMA (Sigma Trial 3 V2)."""
    if not TEMPLATE_EXCEL_PATH.exists():
        raise HTTPException(
            status_code=404,
            detail="Template Excel tidak ditemukan di server.",
        )
    return FileResponse(
        path=TEMPLATE_EXCEL_PATH,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=TEMPLATE_EXCEL_DOWNLOAD_NAME,
    )


@app.post("/api/upload")
async def upload_excel(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Nama file kosong.")
    lower = file.filename.lower()
    if not (lower.endswith(".xlsx") or lower.endswith(".xlsm")):
        raise HTTPException(
            status_code=400,
            detail="Format tidak didukung. Unggah file .xlsx / .xlsm.",
        )

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="File kosong.")

    try:
        parsed = parse_excel(content, filename=file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal memproses Excel: {exc}") from exc

    global ACTIVE_DATASET_ID
    # Ganti dataset aktif: hapus yang lama dari RAM agar hemat memori Free tier
    DATASETS.clear()
    dataset_id = str(uuid.uuid4())
    DATASETS[dataset_id] = parsed
    ACTIVE_DATASET_ID = dataset_id
    try:
        save_active_excel(dataset_id, parsed["filename"], content, summary=parsed.get("summary"))
    except Exception as exc:
        print(f"[SIGMA] Gagal simpan Excel ke disk: {exc}")

    return {
        "dataset_id": dataset_id,
        "filename": parsed["filename"],
        "sheets_found": parsed["sheets_found"],
        "summary": parsed["summary"],
        "message": "Upload & parse berhasil. Data tersimpan di server sampai upload berikutnya.",
        "persisted": True,
    }


@app.get("/api/datasets/{dataset_id}/summary")
def dataset_summary(dataset_id: str):
    ds = DATASETS.get(dataset_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset tidak ditemukan. Upload ulang.")
    return {
        "dataset_id": dataset_id,
        "filename": ds["filename"],
        "sheets_found": ds["sheets_found"],
        "summary": ds["summary"],
    }


@app.get("/api/datasets/{dataset_id}/sectors/{sector}/data")
def sector_data(dataset_id: str, sector: str):
    """Detail data historis per sektor (untuk menu Detail Data di frontend)."""
    ds = DATASETS.get(dataset_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset tidak ditemukan. Upload ulang.")
    key = sector.lower().strip()
    if key not in ds["sectors"]:
        raise HTTPException(
            status_code=404,
            detail=f"Sektor '{sector}' tidak ada. Pilihan: {list(ds['sectors'])}",
        )
    sector_payload = ds["sectors"][key]
    return {
        "dataset_id": dataset_id,
        "sector": key,
        "display_name": sector_payload["display_name"],
        "target": sector_payload["target"],
        "independents": sector_payload["independents"],
        "n_rows": sector_payload["n_rows"],
        "first_period": sector_payload["first_period"],
        "last_period": sector_payload["last_period"],
        "rows": sector_payload["rows"],
    }


def _get_sector_payload(dataset_id: str, sector: str) -> tuple[str, dict[str, Any]]:
    ds = DATASETS.get(dataset_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset tidak ditemukan. Upload ulang.")
    key = sector.lower().strip()
    if key not in ds["sectors"]:
        raise HTTPException(
            status_code=404,
            detail=f"Sektor '{sector}' tidak ada. Pilihan: {list(ds['sectors'])}",
        )
    return key, ds["sectors"][key]


@app.post("/api/forecast/mlr")
def forecast_mlr(body: MLRForecastRequest):
    """
    MLR (statsmodels.OLS) + tabel koefisien + VIF + MQI.
    Response: forecast[], coefficients[], mqi, raw_stats.
    """
    sector_key, sector_payload = _get_sector_payload(body.dataset_id, body.sector)
    try:
        result = run_mlr(
            sector_data=sector_payload,
            independent_vars=body.independent_vars,
            horizon=body.horizon,
            missing_strategy=body.missing_strategy,
            future_mode=body.future_mode,
            future_input=body.future_input,
            sector_key=sector_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal menjalankan MLR: {exc}") from exc
    return result


@app.post("/api/forecast/arima")
def forecast_arima(body: ARIMAForecastRequest):
    """
    ARIMA univariate (auto_arima / manual order) + CI + MQI tereduksi.
    series_key opsional: proyeksikan PDRB target ATAU variabel independen.
    """
    sector_key, sector_payload = _get_sector_payload(body.dataset_id, body.sector)

    order_tuple = None
    if body.order is not None:
        if len(body.order) != 3 or any(x < 0 for x in body.order):
            raise HTTPException(status_code=422, detail="order harus [p,d,q] dengan nilai >= 0.")
        order_tuple = (body.order[0], body.order[1], body.order[2])

    try:
        result = run_arima(
            sector_data=sector_payload,
            horizon=body.horizon,
            order=order_tuple,
            auto=body.auto,
            seasonal=body.seasonal,
            alpha=body.alpha,
            sector_key=sector_key,
            series_key=body.series_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal menjalankan ARIMA: {exc}") from exc
    return result


@app.get("/api/mqi/info")
def mqi_info():
    """Definisi indikator MQI untuk tooltip UI (non-ekonom)."""
    return {"indicators": MQI_INDICATOR_INFO}


@app.post("/api/suggest-variables")
def suggest_variables(body: SuggestVarsRequest):
    """
    Sarankan kombinasi variabel independen terbaik berdasarkan MQI (exhaustive/stepwise).
    """
    sector_key, sector_payload = _get_sector_payload(body.dataset_id, body.sector)
    try:
        return suggest_best_variables(
            sector_data=sector_payload,
            missing_strategy=body.missing_strategy,
            max_vars=body.max_vars,
            top_n=body.top_n,
            sector_key=sector_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal menyarankan variabel: {exc}") from exc


@app.post("/api/shock-simulation")
def shock_simulation(body: ShockSimulationRequest):
    """
    Shock Q+1 memakai koefisien MLR tersimpan (tanpa retrain).
    """
    try:
        return run_shock_simulation(
            model_id=body.model_id,
            shock_values=body.shock_values or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal shock simulation: {exc}") from exc


@app.post("/api/ai/insight")
def ai_insight(body: AIInsightRequest):
    """
    Susun AI Insight dari hasil forecast.
    Default lokal. Jika DEEPSEEK_API_KEY / ANTHROPIC_API_KEY ada, perhalus narasi via LLM.
    """
    try:
        result = generate_insight(body.model_dump(), prefer_llm=body.prefer_llm)
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal menyusun insight: {exc}") from exc


class AICompleteRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    max_tokens: int = Field(default=1600, ge=200, le=4000)


@app.get("/api/ai/status")
def ai_status():
    """Cek provider LLM yang aktif (deepseek / anthropic / none)."""
    from models.insight_service import llm_status

    return llm_status()


class RiskScanRequest(BaseModel):
    query: str = Field(..., min_length=2)
    komponen: str = Field(..., min_length=2)
    section: Literal["pdrb", "inflasi"] = "pdrb"
    max_articles: int = Field(default=6, ge=3, le=10)


@app.post("/api/ai/risk-scan")
def ai_risk_scan(body: RiskScanRequest):
    """
    Cari berita nyata (Google News RSS) + ringkas dengan LLM (jika API key ada).
    Mengembalikan isu dengan URL yang bisa dibuka dan tanggal publikasi.
    """
    from models.risk_scan_service import run_risk_scan

    try:
        return run_risk_scan(
            query=body.query,
            komponen=body.komponen,
            section=body.section,
            max_articles=body.max_articles,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal risk scan: {exc}") from exc


@app.post("/api/ai/complete")
def ai_complete(body: AICompleteRequest):
    """
    Proxy LLM opsional (DeepSeek atau Anthropic).
    Dipakai AI News Scanner / prompt bebas. Tanpa key → 503.
    """
    from models.insight_service import call_llm

    text, provider = call_llm(body.prompt, max_tokens=body.max_tokens)
    if text:
        return {"text": text, "source": provider}
    raise HTTPException(
        status_code=503,
        detail=(
            "Layanan LLM tidak tersedia. Opsi termurah: set DEEPSEEK_API_KEY "
            "(https://platform.deepseek.com), atau ANTHROPIC_API_KEY, lalu restart uvicorn. "
            "Generate Insight forecast tetap bisa jalan mode lokal tanpa API key."
        ),
    )


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
