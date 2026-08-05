"""Stage 5 + feedback smoke tests."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
xlsx = Path(__file__).resolve().parent.parent / "Sigma Trial 3 V2.xlsx"

with xlsx.open("rb") as f:
    up = client.post("/api/upload", files={"file": ("Sigma Trial 3 V2.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
assert up.status_code == 200, up.text
ds = up.json()["dataset_id"]

# ARIMA on independent variable
r = client.post("/api/forecast/arima", json={
    "dataset_id": ds, "sector": "pertanian", "horizon": 4, "auto": True,
    "series_key": "kredit_pertanian",
})
assert r.status_code == 200, r.text
body = r.json()
assert body["series"]["key"] == "kredit_pertanian"
assert body["series"]["is_target"] is False
assert body["forecast"][0].get("ci_lower") is not None
assert body["mqi"]["breakdown"][0].get("info")
print("ARIMA indep OK", body["series"]["label"], "MQI", body["mqi"]["score"])

# MLR + shock
r = client.post("/api/forecast/mlr", json={
    "dataset_id": ds, "sector": "pertanian",
    "independent_vars": ["kredit_pertanian", "produksi_padi_gkg"],
    "horizon": 4,
})
assert r.status_code == 200, r.text
mlr = r.json()
assert mlr["mqi"]["breakdown"][0]["info"]["definition"]
mid = mlr["model_id"]
base_x = mlr["forecast"][0]["x"]
shock_x = {k: v * 1.1 for k, v in base_x.items()}

s = client.post("/api/shock-simulation", json={"model_id": mid, "shock_values": shock_x})
assert s.status_code == 200, s.text
sh = s.json()
assert sh["period"] == mlr["forecast"][0]["period"]
assert abs(sh["baseline_forecast"] - mlr["forecast"][0]["y_hat"]) < 1e-6
print("Shock OK", sh["period"], "base", round(sh["baseline_forecast"],2), "shock", round(sh["shock_forecast"],2), "d%", round(sh["delta_pct"],2))

info = client.get("/api/mqi/info")
assert info.status_code == 200
assert "MAPE" in info.json()["indicators"]
print("MQI info OK")

# frontend contains new bits
html = client.get("/app/").text
assert "fcArimaSeries" in html
assert "runShockApi" in html
assert "runScatterApi" in html
assert "mqi-info" in html
print("STAGE-5 + FEEDBACK PASS")
