"""Smoke test ARIMA endpoint."""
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

# Auto ARIMA — pertanian, tanpa independent_vars
r = client.post(
    "/api/forecast/arima",
    json={"dataset_id": dataset_id, "sector": "pertanian", "horizon": 4, "auto": True},
)
assert r.status_code == 200, r.text
body = r.json()
print("order:", body["order"])
print("backend:", body["backend"])
print("n_obs:", body["n_obs"])
print("forecast:", [(f["period"], round(f["y_hat"], 2), round(f.get("ci_lower", 0), 2), round(f.get("ci_upper", 0), 2)) for f in body["forecast"]])
print("raw_stats:", body["raw_stats"])
print("MQI:", body["mqi"]["score"], body["mqi"]["category"], body["mqi"]["scheme"])
print("note:", body["mqi"]["note"][:80] if body["mqi"]["note"] else None)
assert body["coefficients"] is None
assert body["shock_available"] is False
assert len(body["forecast"]) == 4
assert body["mqi"]["scheme"] == "arima_reduced"
assert "MAPE" in [b["indicator"] for b in body["mqi"]["breakdown"]]

# Manual order override
r2 = client.post(
    "/api/forecast/arima",
    json={
        "dataset_id": dataset_id,
        "sector": "akmamin",
        "horizon": 2,
        "auto": False,
        "order": [1, 1, 1],
    },
)
assert r2.status_code == 200, r2.text
body2 = r2.json()
print("manual order:", body2["order"], "MQI:", body2["mqi"]["score"])
assert body2["order"] == {"p": 1, "d": 1, "q": 1}
assert len(body2["forecast"]) == 2

# Horizon change
r3 = client.post(
    "/api/forecast/arima",
    json={"dataset_id": dataset_id, "sector": "konstruksi", "horizon": 6, "auto": True},
)
assert r3.status_code == 200, r3.text
assert len(r3.json()["forecast"]) == 6
print("horizon 6 OK")

print("ARIMA STAGE-3 PASS")
