"""
Penyimpanan disk untuk Railway / production.

- Excel aktif: tersimpan sampai upload baru (diganti)
- Profil risiko: file terpisah, tidak ikut terhapus saat Excel diganti
"""

from __future__ import annotations

import json
import os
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
    return p


def _meta_path() -> Path:
    return data_dir() / "active_dataset.json"


def _risk_path() -> Path:
    return data_dir() / "risk_profile.json"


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
