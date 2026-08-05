"""Smoke test FastAPI upload endpoint."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
root = Path(__file__).resolve().parent.parent
xlsx = root / "Sigma Trial 3 V2.xlsx"
if not xlsx.exists():
    xlsx = root / "Sigma Trial 3.xlsx"

r = client.get("/api/health")
assert r.status_code == 200, r.text
print("health:", r.json())

r = client.get("/api/sectors")
assert r.status_code == 200
print("sectors:", [s["key"] for s in r.json()["sectors"]])

r = client.get("/api/sectors/pertanian/variables")
assert r.status_code == 200
print("pertanian stub target:", r.json()["target"]["key"])

with xlsx.open("rb") as f:
    r = client.post(
        "/api/upload",
        files={
            "file": (
                xlsx.name,
                f,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
assert r.status_code == 200, r.text
body = r.json()
print("upload dataset_id:", body["dataset_id"])
for s in body["summary"]:
    print(
        f"  {s['display_name']}: {s['n_rows']} rows "
        f"({s['first_period']} .. {s['last_period']}) indep={s['n_independents']}"
    )

ds = body["dataset_id"]
r = client.get(f"/api/sectors/pertanian/variables?dataset_id={ds}")
assert r.status_code == 200
vars_body = r.json()
assert vars_body["target"]["key"] == "lu_pertanian"
assert len(vars_body["independents"]) >= 3
print(
    "pertanian discovered:",
    vars_body["target"]["key"],
    [v["key"] for v in vars_body["independents"]],
)

r = client.get(f"/api/datasets/{ds}/sectors/pertanian/data")
assert r.status_code == 200
data = r.json()
assert data["n_rows"] == 53
assert data["last_period"] == "2026 Q1"
print("detail data last period:", data["rows"][-1]["period"])

if "pdrb_bali" in body["sheets_found"] or any(s["sector"] == "pdrb_bali" for s in body["summary"]):
    r = client.get(f"/api/datasets/{ds}/sectors/pdrb_bali/data")
    assert r.status_code == 200
    assert r.json()["n_independents"] if "n_independents" in r.json() else len(r.json()["independents"]) >= 5
    print("pdrb_bali indeps:", len(r.json()["independents"]))

print("API STAGE-1 PASS")
