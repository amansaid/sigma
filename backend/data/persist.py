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


def save_history_snapshot(
    *,
    label: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """
    Salin Excel aktif ke folder history agar tidak hilang saat upload baru.
    """
    loaded = load_active_excel_bytes()
    if not loaded:
        raise FileNotFoundError("Belum ada Excel aktif untuk disimpan ke history.")
    dataset_id, filename, content = loaded
    meta = load_active_meta() or {}
    hist_id = str(uuid.uuid4())
    safe_name = Path(filename or "data.xlsx").name
    dest = data_dir() / "history" / f"{hist_id}_{safe_name}"
    dest.write_bytes(content)
    now = datetime.now(timezone.utc).isoformat()
    entry = {
        "id": hist_id,
        "label": (label or "").strip() or f"Snapshot {safe_name}",
        "note": (note or "").strip(),
        "filename": safe_name,
        "path": dest.name,
        "dataset_id_origin": dataset_id,
        "summary": meta.get("summary") or [],
        "saved_at": now,
        "size_bytes": len(content),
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
    fpath = data_dir() / "history" / entry["path"]
    if not fpath.exists():
        return None
    return entry, fpath.read_bytes()


def delete_history(history_id: str) -> bool:
    items = _load_history_index()
    entry = next((x for x in items if x.get("id") == history_id), None)
    if not entry:
        return False
    fpath = data_dir() / "history" / entry.get("path", "")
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
