"""Smoke test parser against Sigma Trial 3 V2.xlsx (fallback V1)."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from data.excel_parser import parse_excel

root = Path(__file__).resolve().parent.parent
path = root / "Sigma Trial 3 V2.xlsx"
if not path.exists():
    path = root / "Sigma Trial 3.xlsx"

parsed = parse_excel(path.read_bytes(), filename=path.name)
print("OK file:", path.name)
print("OK sheets:", parsed["sheets_found"])
print("skipped:", parsed.get("sheets_skipped"))
for s in parsed["summary"]:
    indep = ", ".join(f"{v['column']}:{v['key']}" for v in s["independents"])
    print(
        f"  [{s['kind']}] {s['display_name']}: {s['n_rows']} rows | "
        f"{s['first_period']} .. {s['last_period']} | "
        f"Excel rows {s['data_start_row']}-{s['data_end_row']} | "
        f"indep={s['n_independents']}"
    )
    print(f"    target={s['target']['key']} ({s['target']['label']}) [{s['target']['column']}] {s['target']['unit']}")
    print(f"    indeps: {indep or '(none)'}")

p = parsed["sectors"]["pertanian"]
print("Last pertanian:", p["rows"][-1]["period"], p["rows"][-1]["values"])
assert p["target"]["column"] == "D"
assert p["data_start_row"] == 9 or p["data_start_row"] >= 9
assert len(p["independents"]) >= 3

if "pdrb_bali" in parsed["sectors"]:
    bali = parsed["sectors"]["pdrb_bali"]
    print("PDRB Bali indeps:", [v["key"] for v in bali["independents"]])
    assert bali["target"]["key"] == "pdrb_bali"
    assert len(bali["independents"]) >= 5

if "pdb_nasional" in parsed["sectors"]:
    pdb = parsed["sectors"]["pdb_nasional"]
    print("PDB Nasional rows:", pdb["n_rows"], "indeps:", len(pdb["independents"]))
    assert pdb["target"]["column"] == "D"

print("PASS")
