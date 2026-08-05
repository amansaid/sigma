"""Integration smoke: upload + MLR + ARIMA + detail data + frontend."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
xlsx = Path(__file__).resolve().parent.parent / "Sigma Trial 3 V2.xlsx"

r = client.get("/app/")
assert r.status_code == 200, r.status_code
assert "Forecast Engine" in r.text
assert "Detail Data" in r.text
assert "runForecastApi" in r.text
print("frontend OK")

with xlsx.open("rb") as f:
    up = client.post("/api/upload", files={"file": ("Sigma Trial 3 V2.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
assert up.status_code == 200, up.text
ds = up.json()["dataset_id"]

r = client.get(f"/api/datasets/{ds}/sectors/pertanian/data")
assert r.status_code == 200
assert r.json()["n_rows"] > 0
print("detail data OK", r.json()["n_rows"])

r = client.post("/api/forecast/mlr", json={
    "dataset_id": ds, "sector": "pertanian",
    "independent_vars": ["kredit_pertanian"], "horizon": 4,
})
assert r.status_code == 200, r.text
print("MLR OK MQI", r.json()["mqi"]["score"])

r = client.post("/api/forecast/arima", json={
    "dataset_id": ds, "sector": "pertanian", "horizon": 4, "auto": True,
})
assert r.status_code == 200, r.text
print("ARIMA OK MQI", r.json()["mqi"]["score"])
print("STAGE-4 PASS")
