"""Smoke test MLR + MQI endpoint."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
xlsx = Path(__file__).resolve().parent.parent / "Sigma Trial 3 V2.xlsx"

with xlsx.open("rb") as f:
    up = client.post(
        "/api/upload",
        files={"file": ("Sigma Trial 3 V2.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
assert up.status_code == 200, up.text
dataset_id = up.json()["dataset_id"]
print("dataset_id:", dataset_id)

# Pertanian + MLR + minimal 1 indep
payload = {
    "dataset_id": dataset_id,
    "sector": "pertanian",
    "independent_vars": ["kredit_pertanian", "produksi_padi_gkg"],
    "horizon": 4,
    "missing_strategy": "exclude",
    "future_mode": "naive_growth",
}
r = client.post("/api/forecast/mlr", json=payload)
assert r.status_code == 200, r.text
body = r.json()

print("model_id:", body["model_id"])
print("n_obs:", body["n_obs"])
print("last_period:", body["last_period"])
print("forecast periods:", [f["period"] for f in body["forecast"]])
print("coefficients:")
for c in body["coefficients"]:
    print(
        f"  {c['variable']}: B={c['coefficient']:.4f} SE={c['std_error']:.4f} "
        f"t={c['t_stat']:.3f} p={c['p_value']:.4g} VIF={c['vif']}"
    )
print("raw_stats:", body["raw_stats"])
print("MQI:", body["mqi"]["score"], body["mqi"]["category"])
for b in body["mqi"]["breakdown"]:
    print(f"  {b['indicator']}: hasil={b['result']} skor={b['score']} bobot={b['weight_pct']}% tertimbang={b['weighted']}")

assert "coefficients" in body
assert len(body["coefficients"]) == 3  # intercept + 2 vars
assert body["coefficients"][0]["variable"] == "Intercept"
assert body["coefficients"][0]["vif"] is None
assert len(body["forecast"]) == 4
assert 0 <= body["mqi"]["score"] <= 100
assert body["mqi"]["category"] in {
    "Sangat Baik", "Baik", "Cukup", "Kurang", "Tidak Layak"
}

# Ubah variabel → MQI boleh berubah (bukan angka statis)
payload2 = {
    **payload,
    "independent_vars": ["kredit_pertanian"],
}
r2 = client.post("/api/forecast/mlr", json=payload2)
assert r2.status_code == 200, r2.text
body2 = r2.json()
print("MQI (1 var):", body2["mqi"]["score"], body2["mqi"]["category"])
print("MQI (2 var):", body["mqi"]["score"], body["mqi"]["category"])

# Error: no indep vars
r3 = client.post(
    "/api/forecast/mlr",
    json={**payload, "independent_vars": []},
)
assert r3.status_code == 422
print("empty indep rejected: OK")

print("MLR STAGE-2 PASS")
