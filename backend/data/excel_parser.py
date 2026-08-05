"""
Parser Excel SIGMA — struktur Sigma Trial 3 V2.xlsx (dan kompatibel V1).

Workbook berisi 7 sheet:
  - PDB Nasional, PDRB BALI  (agregat / makro)
  - Pertanian, Akmamin, Perdagangan, Transgud, Konstruksi  (PDRB sektoral)

Konvensi kolom (fleksibel):
  - Kolom A = label periode (1Q13, 2Q26*, …)
  - Kolom D = target (PDB / PDRB / LU sektor)
  - Kolom E… = variabel independen (jumlah kolom bebas)
  - Baris ~5 = nama variabel, ~6 = satuan, data mulai baris 9

Independen di-discover otomatis dari header sheet. Kolom baru di kanan D
langsung terbaca tanpa mengubah schema hardcode.
"""

from __future__ import annotations

import io
import re
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

# Pola periode: 1Q13, 2Q26, 4Q21, dst. (opsional tanda * di akhir, mis. 1Q26*)
PERIOD_RE = re.compile(r"^([1-4])Q(\d{2})\*?$", re.IGNORECASE)

# Kolom target selalu D; independen mulai E
TARGET_COL = 4  # D
INDEP_START_COL = 5  # E
DATA_START_HINT = 9

# ---------------------------------------------------------------------------
# Registry sheet — hanya identitas + preferred target key (independen dinamis)
# ---------------------------------------------------------------------------

# Urutan kanonik: Pertanian → Akmamin → Perdagangan → Transgud → Konstruksi → PDRB Bali → PDB Nasional
SECTOR_SCHEMAS: dict[str, dict[str, Any]] = {
    "pertanian": {
        "sheet_name": "Pertanian",
        "display_name": "Pertanian",
        "kind": "sector",
        "target_key": "lu_pertanian",
        "target_label_fallback": "LU Pertanian (ADHK)",
        "target_unit_fallback": "Rp M",
    },
    "akmamin": {
        "sheet_name": "Akmamin",
        "display_name": "Akmamin",
        "kind": "sector",
        "target_key": "lu_akmamin",
        "target_label_fallback": "LU Akmamin (ADHK)",
        "target_unit_fallback": "Rp M",
    },
    "perdagangan": {
        "sheet_name": "Perdagangan",
        "display_name": "Perdagangan",
        "kind": "sector",
        "target_key": "lu_perdagangan",
        "target_label_fallback": "LU Perdagangan (ADHK)",
        "target_unit_fallback": "Rp M",
    },
    "transgud": {
        "sheet_name": "Transgud",
        "display_name": "Transgud",
        "kind": "sector",
        "target_key": "lu_transgud",
        "target_label_fallback": "LU Transgud (ADHK)",
        "target_unit_fallback": "Rp M",
    },
    "konstruksi": {
        "sheet_name": "Konstruksi",
        "display_name": "Konstruksi",
        "kind": "sector",
        "target_key": "lu_konstruksi",
        "target_label_fallback": "LU Konstruksi (ADHK)",
        "target_unit_fallback": "Rp M",
    },
    "pdrb_bali": {
        "sheet_name": "PDRB BALI",
        "display_name": "PDRB Bali",
        "kind": "macro",
        "target_key": "pdrb_bali",
        "target_label_fallback": "PDRB Bali (ADHK)",
        "target_unit_fallback": "Rp M",
    },
    "pdb_nasional": {
        "sheet_name": "PDB Nasional",
        "display_name": "PDB Nasional",
        "kind": "macro",
        "target_key": "pdb_nasional",
        "target_label_fallback": "PDB Nasional (ADHK)",
        "target_unit_fallback": "Rp M",
    },
}

# Alias label → key stabil (agar API/UI lama tetap cocok). Label di-normalize dulu.
_PREFERRED_KEYS: dict[str, str] = {
    "pdb nasional (adhk)": "pdb_nasional",
    "pdb nasional": "pdb_nasional",
    "pdrb bali (adhk)": "pdrb_bali",
    "pdrb bali": "pdrb_bali",
    "lu pertanian (adhk)": "lu_pertanian",
    "lu pertanian (target)": "lu_pertanian",
    "lu pertanian": "lu_pertanian",
    "kredit pertanian": "kredit_pertanian",
    "skdu pertanian, kehutanan, dan perikanan": "skdu_pertanian",
    "skdu pertanian, kehutanan, perikanan": "skdu_pertanian",
    "produksi padi gkg (ton)": "produksi_padi_gkg",
    "produksi padi gkg": "produksi_padi_gkg",
    "ntp bali": "ntp_bali",
    "lu akmamin (adhk)": "lu_akmamin",
    "lu akmamin (target)": "lu_akmamin",
    "lu akmamin": "lu_akmamin",
    "kredit akmamin": "kredit_akmamin",
    "skdu akmamin": "skdu_akmamin",
    "total wisman": "total_wisman",
    "wisnus bali": "wisnus_bali",
    "listrik bisnis": "listrik_bisnis",
    "tpk bintang": "tpk_bintang",
    "lu perdagangan (adhk)": "lu_perdagangan",
    "lu perdagangan (target)": "lu_perdagangan",
    "lu perdagangan": "lu_perdagangan",
    "kredit perdagangan": "kredit_perdagangan",
    "kredit kkb": "kredit_kkb",
    "skdu perdagangan": "skdu_perdagangan",
    "total kendaraan": "total_kendaraan",
    "total penjualan (rp juta) - non kendaraan": "penjualan_non_kendaraan",
    "total penjualan non kendaraan": "penjualan_non_kendaraan",
    "lu transgud (adhk)": "lu_transgud",
    "lu transgud (target)": "lu_transgud",
    "lu transgud": "lu_transgud",
    "kredit transkom": "kredit_transkom",
    "skdu transgud": "skdu_transgud",
    "total penumpang pesawat": "penumpang_pesawat",
    "total kargo pesawat": "kargo_pesawat",
    "jumlah barang laut": "barang_laut",
    "jumlah penumpang laut": "penumpang_laut",
    "arus penumpang gilimanuk (total)": "arus_gilimanuk",
    "lu konstruksi (adhk)": "lu_konstruksi",
    "lu konstruksi (target)": "lu_konstruksi",
    "lu konstruksi": "lu_konstruksi",
    "kredit konstruksi": "kredit_konstruksi",
    "skdu konstruksi": "skdu_konstruksi",
    "pengadaan semen": "pengadaan_semen",
    "jumlah proyek konstruksi": "jml_proyek",
    "nilai proyek konstruksi": "nilai_proyek",
}

# Sheet sektoral wajib; makro (PDB/PDRB) opsional agar V1 tetap jalan
REQUIRED_SECTOR_SHEETS = {
    s["sheet_name"] for s in SECTOR_SCHEMAS.values() if s["kind"] == "sector"
}


def col_letter_to_index(letter: str) -> int:
    """A=1, B=2, ... (1-based, openpyxl style)."""
    result = 0
    for ch in letter.upper():
        result = result * 26 + (ord(ch) - ord("A") + 1)
    return result


def parse_period_label(raw: Any) -> dict[str, Any] | None:
    """Parse '1Q13' / '1Q26*' → {label, year, quarter, display}."""
    if raw is None:
        return None
    text = str(raw).strip()
    m = PERIOD_RE.match(text)
    if not m:
        return None
    quarter = int(m.group(1))
    yy = int(m.group(2))
    year = 2000 + yy if yy < 100 else yy
    return {
        "raw": text,
        "year": year,
        "quarter": quarter,
        "display": f"{year} Q{quarter}",
        "sort_key": year * 10 + quarter,
    }


def _cell_float(value: Any) -> float | None:
    """Convert cell to float; None/blank → None; 0 tetap 0 (bukan missing)."""
    if value is None:
        return None
    if isinstance(value, str):
        s = value.strip()
        if s == "" or s.lower() in {"na", "n/a", "-", "#n/a", "#null!"}:
            return None
        try:
            return float(s.replace(",", ""))
        except ValueError:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_label(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip().lower())


def _slugify_key(label: str) -> str:
    """Buat key API dari label header Excel."""
    s = _normalize_label(label)
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    if not s:
        s = "var"
    if s[0].isdigit():
        s = f"v_{s}"
    return s[:64]


def _resolve_var_key(
    label: str,
    preferred_target_key: str | None = None,
    is_target: bool = False,
) -> str:
    norm = _normalize_label(label)
    if is_target and preferred_target_key:
        return preferred_target_key
    if norm in _PREFERRED_KEYS:
        return _PREFERRED_KEYS[norm]
    return _slugify_key(label)


def _find_header_rows(ws: Worksheet) -> tuple[int, int]:
    """
    Cari baris nama variabel & satuan.
    Biasanya nama di baris 5, satuan di baris 6; fallback scan baris 1–15.
    """
    name_row = None
    unit_row = None
    for r in range(1, 16):
        a_val = ws.cell(r, 1).value
        d_val = ws.cell(r, 4).value
        a_str = str(a_val).strip().lower() if a_val is not None else ""
        if a_str == "satuan":
            unit_row = r
        if d_val and isinstance(d_val, str) and d_val.strip():
            d_up = d_val.strip().upper()
            if any(d_up.startswith(p) for p in ("LU ", "PDB", "PDRB")):
                name_row = r
    if name_row is None:
        name_row = 5
    if unit_row is None:
        unit_row = name_row + 1
    return name_row, unit_row


def _find_data_row_range(ws: Worksheet) -> tuple[int, int]:
    """Deteksi baris pertama–terakhir berisi label periode di kolom A."""
    first = None
    last = None
    empty_streak = 0
    for r in range(1, (ws.max_row or DATA_START_HINT) + 1):
        period = parse_period_label(ws.cell(r, 1).value)
        if period:
            if first is None:
                first = r
            last = r
            empty_streak = 0
        elif first is not None:
            empty_streak += 1
            if empty_streak >= 3:
                break
    if first is None or last is None:
        raise ValueError("Tidak ditemukan baris data periode (pola 1Q13, 2Q13, ...).")
    return first, last


def _max_used_col(ws: Worksheet, name_row: int) -> int:
    """Kolom terakhir yang punya header di name_row."""
    max_c = ws.max_column or TARGET_COL
    last = TARGET_COL
    for c in range(TARGET_COL, max_c + 1):
        header = ws.cell(name_row, c).value
        if header is not None and str(header).strip():
            last = c
    return last


def _discover_variables(
    ws: Worksheet,
    schema: dict[str, Any],
    name_row: int,
    unit_row: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Baca target (kolom D) + seluruh independen di kanan D dari header sheet.
    Kolom tanpa nama di name_row diabaikan.
    """
    last_col = _max_used_col(ws, name_row)
    used_keys: set[str] = set()

    def make_var(col_idx: int, *, is_target: bool) -> dict[str, Any] | None:
        raw_label = ws.cell(name_row, col_idx).value
        if raw_label is None or not str(raw_label).strip():
            return None
        label = str(raw_label).strip()
        unit_raw = ws.cell(unit_row, col_idx).value
        unit = (
            str(unit_raw).strip()
            if unit_raw is not None and str(unit_raw).strip()
            else (schema["target_unit_fallback"] if is_target else "")
        )
        key = _resolve_var_key(
            label,
            preferred_target_key=schema["target_key"] if is_target else None,
            is_target=is_target,
        )
        base = key
        n = 2
        while key in used_keys:
            key = f"{base}_{n}"
            n += 1
        used_keys.add(key)
        source_raw = ws.cell(unit_row + 1, col_idx).value
        source = (
            str(source_raw).strip()
            if source_raw is not None and str(source_raw).strip()
            else None
        )
        return {
            "key": key,
            "label": label,
            "column": get_column_letter(col_idx),
            "unit": unit or schema.get("target_unit_fallback", ""),
            "source": source,
        }

    target = make_var(TARGET_COL, is_target=True)
    if target is None:
        target = {
            "key": schema["target_key"],
            "label": schema["target_label_fallback"],
            "column": "D",
            "unit": schema["target_unit_fallback"],
            "source": None,
        }
        used_keys.add(target["key"])

    independents: list[dict[str, Any]] = []
    for c in range(INDEP_START_COL, last_col + 1):
        var = make_var(c, is_target=False)
        if var is not None:
            independents.append(var)

    return target, independents


def _parse_sheet(ws: Worksheet, sector_key: str, schema: dict[str, Any]) -> dict[str, Any]:
    name_row, unit_row = _find_header_rows(ws)
    first_row, last_row = _find_data_row_range(ws)
    target, independents = _discover_variables(ws, schema, name_row, unit_row)

    header_label = ws.cell(name_row, TARGET_COL).value
    if header_label is None or not str(header_label).strip():
        raise ValueError(
            f"Sheet '{schema['sheet_name']}': header kolom target (D) kosong "
            f"di baris {name_row}."
        )

    all_vars = [target] + independents
    col_map = {v["key"]: col_letter_to_index(v["column"]) for v in all_vars}

    rows: list[dict[str, Any]] = []
    missing_counts: dict[str, int] = {v["key"]: 0 for v in all_vars}

    for r in range(first_row, last_row + 1):
        period = parse_period_label(ws.cell(r, 1).value)
        if not period:
            continue
        record: dict[str, Any] = {
            "period": period["display"],
            "period_raw": period["raw"],
            "year": period["year"],
            "quarter": period["quarter"],
            "excel_row": r,
            "values": {},
        }
        for key, col_idx in col_map.items():
            val = _cell_float(ws.cell(r, col_idx).value)
            record["values"][key] = val
            if val is None:
                missing_counts[key] += 1
        rows.append(record)

    rows.sort(key=lambda x: (x["year"], x["quarter"]))

    def public_var(v: dict[str, Any]) -> dict[str, Any]:
        out = {
            "key": v["key"],
            "label": v["label"],
            "column": v["column"],
            "unit": v["unit"],
        }
        if v.get("source"):
            out["source"] = v["source"]
        return out

    return {
        "sector": sector_key,
        "display_name": schema["display_name"],
        "sheet_name": schema["sheet_name"],
        "kind": schema["kind"],
        "target": public_var(target),
        "independents": [public_var(v) for v in independents],
        "header_name_row": name_row,
        "header_unit_row": unit_row,
        "data_start_row": first_row,
        "data_end_row": last_row,
        "n_rows": len(rows),
        "first_period": rows[0]["period"] if rows else None,
        "last_period": rows[-1]["period"] if rows else None,
        "missing_counts": missing_counts,
        "rows": rows,
    }


def parse_excel(file_bytes: bytes, filename: str | None = None) -> dict[str, Any]:
    """
    Parse workbook Excel SIGMA.

    Returns:
        {
          filename, sheets_found, sectors: {sector_key: parsed_sector},
          summary: [{sector, sheet, n_rows, first_period, last_period, ...}]
        }
    """
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    except Exception as exc:
        raise ValueError(f"File Excel tidak dapat dibaca: {exc}") from exc

    found = set(wb.sheetnames)
    missing = REQUIRED_SECTOR_SHEETS - found
    if missing:
        raise ValueError(
            f"Sheet sektoral wajib tidak ditemukan: {sorted(missing)}. "
            f"Sheet yang ada: {wb.sheetnames}"
        )

    sectors: dict[str, Any] = {}
    errors: list[str] = []
    skipped: list[str] = []

    for sector_key, schema in SECTOR_SCHEMAS.items():
        sheet_name = schema["sheet_name"]
        if sheet_name not in found:
            skipped.append(sheet_name)
            continue
        try:
            sectors[sector_key] = _parse_sheet(wb[sheet_name], sector_key, schema)
        except Exception as exc:
            errors.append(f"{sheet_name}: {exc}")

    if errors:
        raise ValueError("Gagal parse sheet: " + "; ".join(errors))
    if not sectors:
        raise ValueError("Tidak ada sheet yang berhasil di-parse.")

    summary = [
        {
            "sector": sk,
            "display_name": data["display_name"],
            "sheet_name": data["sheet_name"],
            "kind": data["kind"],
            "n_rows": data["n_rows"],
            "first_period": data["first_period"],
            "last_period": data["last_period"],
            "data_start_row": data["data_start_row"],
            "data_end_row": data["data_end_row"],
            "target": data["target"],
            "n_independents": len(data["independents"]),
            "independents": [
                {"key": v["key"], "label": v["label"], "column": v["column"]}
                for v in data["independents"]
            ],
            "missing_counts": data["missing_counts"],
        }
        for sk, data in sectors.items()
    ]

    return {
        "filename": filename or "upload.xlsx",
        "sheets_found": wb.sheetnames,
        "sheets_skipped": skipped,
        "sectors": sectors,
        "summary": summary,
    }


def get_sector_variables(sector_key: str) -> dict[str, Any]:
    """
    Metadata stub sektor (tanpa data historis).
    Independen final selalu dari hasil parse upload (discovery dinamis).
    """
    key = sector_key.lower().strip()
    if key not in SECTOR_SCHEMAS:
        raise KeyError(f"Sektor tidak dikenal: {sector_key}. Pilihan: {list(SECTOR_SCHEMAS)}")
    schema = SECTOR_SCHEMAS[key]
    return {
        "sector": key,
        "display_name": schema["display_name"],
        "kind": schema["kind"],
        "sheet_name": schema["sheet_name"],
        "target": {
            "key": schema["target_key"],
            "label": schema["target_label_fallback"],
            "column": "D",
            "unit": schema["target_unit_fallback"],
        },
        "independents": [],
        "note": (
            "Daftar independen kosong di endpoint statis — "
            "gunakan hasil upload (discovery otomatis dari kolom E ke kanan)."
        ),
    }
