"""
Penyimpanan disk untuk Railway / production.

- Excel aktif: tersimpan sampai upload baru (diganti)
- Profil risiko: file terpisah, tidak ikut terhapus saat Excel diganti
- History Excel: snapshot yang disimpan manual (bisa diload ulang)
- Asesmen tracking AI: JSON di server (survive reload / device lain)
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def data_dir() -> Path:
    raw = os.environ.get("SIGMA_DATA_DIR", "").strip()
    if raw:
        p = Path(raw)
    else:
        # default: <repo>/data_store (lokal) atau /data (Docker/Railway volume)
        p = Path(__file__).resolve().parent.parent.parent / "data_store"
    p.mkdir(parents=True, exist_ok=True)
    (p / "uploads").mkdir(parents=True, exist_ok=True)
    (p / "history").mkdir(parents=True, exist_ok=True)
    return p


def _meta_path() -> Path:
    return data_dir() / "active_dataset.json"


def _risk_path() -> Path:
    return data_dir() / "risk_profile.json"


def _history_index_path() -> Path:
    return data_dir() / "history_index.json"


def _tracking_asesmen_path() -> Path:
    return data_dir() / "tracking_asesmen.json"


def save_active_excel(dataset_id: str, filename: str, content: bytes, summary: list | None = None) -> None:
    """Simpan Excel aktif (overwrite file sebelumnya agar hemat ruang Free tier)."""
    root = data_dir()
    uploads = root / "uploads"
    # hapus file upload lama
    for old in uploads.glob("*"):
        try:
            old.unlink()
        except OSError:
            pass
    safe_name = Path(filename or "data.xlsx").name
    dest = uploads / f"{dataset_id}_{safe_name}"
    dest.write_bytes(content)
    meta = {
        "dataset_id": dataset_id,
        "filename": safe_name,
        "path": str(dest.name),
        "summary": summary or [],
    }
    _meta_path().write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def load_active_meta() -> dict[str, Any] | None:
    p = _meta_path()
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def load_active_excel_bytes() -> tuple[str, str, bytes] | None:
    """
    Return (dataset_id, filename, content) atau None.
    """
    meta = load_active_meta()
    if not meta:
        return None
    rel = meta.get("path")
    if not rel:
        return None
    fpath = data_dir() / "uploads" / rel
    if not fpath.exists():
        return None
    return str(meta.get("dataset_id") or ""), str(meta.get("filename") or fpath.name), fpath.read_bytes()


def save_risk_profile(payload: dict[str, Any]) -> None:
    _risk_path().write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_risk_profile() -> dict[str, Any] | None:
    p = _risk_path()
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _load_history_index() -> list[dict[str, Any]]:
    p = _history_index_path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_history_index(items: list[dict[str, Any]]) -> None:
    _history_index_path().write_text(
        json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def list_history() -> list[dict[str, Any]]:
    """Daftar snapshot history (terbaru dulu), tanpa bytes file."""
    items = _load_history_index()
    return sorted(items, key=lambda x: x.get("saved_at") or "", reverse=True)


def clear_active_excel() -> None:
    """Hapus Excel aktif dari disk (uploads + meta)."""
    root = data_dir()
    uploads = root / "uploads"
    for old in uploads.glob("*"):
        try:
            old.unlink()
        except OSError:
            pass
    meta = _meta_path()
    if meta.exists():
        try:
            meta.unlink()
        except OSError:
            pass


def reset_app_data() -> dict[str, Any]:
    """
    Kosongkan data aktif aplikasi (bukan history snapshots).
    - Excel aktif
    - Profil risiko
    - Asesmen tracking
    """
    clear_active_excel()
    empty_risk = {"data": {"pdrb": [], "inflasi": []}, "meta": {}}
    empty_asm = {"meta": {}, "slides": {}}
    save_risk_profile(empty_risk)
    save_tracking_asesmen(empty_asm)
    return {"risk_profile": empty_risk, "tracking_asesmen": empty_asm}


def save_history_snapshot(
    *,
    label: str | None = None,
    note: str | None = None,
    bundle: dict[str, Any] | None = None,
    allow_empty_excel: bool = False,
) -> dict[str, Any]:
    """
    Salin Excel aktif + state aplikasi (risiko, tracking, asesmen) ke history.
    allow_empty_excel=True → boleh simpan snapshot tanpa Excel (mis. "reset data").
    """
    loaded = load_active_excel_bytes()
    if not loaded and not allow_empty_excel:
        raise FileNotFoundError("Belum ada Excel aktif untuk disimpan ke history.")

    hist_id = str(uuid.uuid4())
    hist_dir = data_dir() / "history"
    empty_excel = False
    dataset_id = ""
    filename = "(tanpa-excel)"
    content = b""
    summary: list = []
    dest_name = ""

    if loaded:
        dataset_id, filename, content = loaded
        meta = load_active_meta() or {}
        summary = meta.get("summary") or []
        safe_name = Path(filename or "data.xlsx").name
        dest = hist_dir / f"{hist_id}_{safe_name}"
        dest.write_bytes(content)
        dest_name = dest.name
        filename = safe_name
    else:
        empty_excel = True

    # Bundle state: risiko + tracking + asesmen (boleh dikirim client; fallback dari disk)
    state: dict[str, Any] = {}
    if isinstance(bundle, dict):
        state = {
            "risk_profile": bundle.get("risk_profile"),
            "tracking": bundle.get("tracking"),
            "tracking_asesmen": bundle.get("tracking_asesmen"),
            "empty_excel": empty_excel or bool(bundle.get("empty_excel")),
        }
    if not state.get("risk_profile"):
        state["risk_profile"] = load_risk_profile() or {
            "data": {"pdrb": [], "inflasi": []},
            "meta": {},
        }
    if not state.get("tracking_asesmen"):
        state["tracking_asesmen"] = load_tracking_asesmen() or {"meta": {}, "slides": {}}
    if empty_excel:
        state["empty_excel"] = True

    state_path = hist_dir / f"{hist_id}_state.json"
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    now = datetime.now(timezone.utc).isoformat()
    risk = state.get("risk_profile") or {}
    risk_data = risk.get("data") if isinstance(risk, dict) else {}
    n_pdrb = len((risk_data or {}).get("pdrb") or []) if isinstance(risk_data, dict) else 0
    n_inf = len((risk_data or {}).get("inflasi") or []) if isinstance(risk_data, dict) else 0

    entry = {
        "id": hist_id,
        "label": (label or "").strip() or ("reset data" if empty_excel else f"Snapshot {filename}"),
        "note": (note or "").strip(),
        "filename": filename,
        "path": dest_name,
        "state_path": state_path.name,
        "dataset_id_origin": dataset_id,
        "summary": summary,
        "saved_at": now,
        "size_bytes": len(content),
        "has_bundle": True,
        "empty_excel": empty_excel,
        "n_risk_pdrb": n_pdrb,
        "n_risk_inflasi": n_inf,
    }
    items = _load_history_index()
    items.append(entry)
    _save_history_index(items)
    return entry


def load_history_bytes(history_id: str) -> tuple[dict[str, Any], bytes] | None:
    items = _load_history_index()
    entry = next((x for x in items if x.get("id") == history_id), None)
    if not entry:
        return None
    # Snapshot tanpa Excel (reset data)
    if entry.get("empty_excel") or not entry.get("path"):
        return entry, b""
    fpath = data_dir() / "history" / entry["path"]
    if not fpath.exists():
        return None
    return entry, fpath.read_bytes()


def load_history_state(history_id: str) -> dict[str, Any] | None:
    items = _load_history_index()
    entry = next((x for x in items if x.get("id") == history_id), None)
    if not entry:
        return None
    rel = entry.get("state_path") or f"{history_id}_state.json"
    fpath = data_dir() / "history" / rel
    if not fpath.exists():
        return None
    try:
        data = json.loads(fpath.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def delete_history(history_id: str) -> bool:
    items = _load_history_index()
    entry = next((x for x in items if x.get("id") == history_id), None)
    if not entry:
        return False
    hist_dir = data_dir() / "history"
    for rel in (entry.get("path"), entry.get("state_path"), f"{history_id}_state.json"):
        if not rel:
            continue
        fpath = hist_dir / rel
        if fpath.exists():
            try:
                fpath.unlink()
            except OSError:
                pass
    _save_history_index([x for x in items if x.get("id") != history_id])
    return True


def save_tracking_asesmen(payload: dict[str, Any]) -> None:
    _tracking_asesmen_path().write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_tracking_asesmen() -> dict[str, Any] | None:
    p = _tracking_asesmen_path()
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
