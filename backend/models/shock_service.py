"""
Shock Simulation — prediksi ulang Q+1 memakai koefisien MLR tersimpan (tanpa retrain).
"""

from __future__ import annotations

from typing import Any

from models.mlr_service import TRAINED_MODELS, next_periods, predict_with_coefs


def run_shock_simulation(
    *,
    model_id: str,
    shock_values: dict[str, float],
) -> dict[str, Any]:
    """
    Hitung PDRB shock untuk periode forecast pertama (last_period + 1 kuartal).

    PDRB_shock = Intercept + Σ (Coef_i × Nilai_shock_i)
    """
    stored = TRAINED_MODELS.get(model_id)
    if not stored:
        raise ValueError(
            f"model_id '{model_id}' tidak ditemukan. Jalankan MLR terlebih dahulu."
        )
    if stored.get("type") != "mlr":
        raise ValueError("Shock simulation hanya tersedia untuk model MLR.")

    indep = stored["independent_vars"]
    intercept = float(stored["intercept"])
    coefs = stored["coefficients"]
    baseline_fc = stored["baseline_forecast"]
    if not baseline_fc:
        raise ValueError("Model tidak memiliki baseline forecast.")

    # Periode yang bisa di-shock = kuartal berikutnya setelah last data
    last = stored["last_period"]
    shock_period = next_periods(last["year"], last["quarter"], 1)[0]
    baseline_row = baseline_fc[0]
    baseline_y = float(baseline_row["y_hat"])
    baseline_x = dict(baseline_row.get("x") or {})

    # Isi nilai shock: default = baseline X jika tidak dikirim
    x_shock: dict[str, float] = {}
    for k in indep:
        if k in shock_values and shock_values[k] is not None:
            x_shock[k] = float(shock_values[k])
        elif k in baseline_x:
            x_shock[k] = float(baseline_x[k])
        else:
            raise ValueError(f"Nilai shock untuk '{k}' tidak tersedia.")

    unknown = [k for k in shock_values if k not in indep]
    if unknown:
        raise ValueError(f"Variabel shock tidak dikenal: {unknown}. Diizinkan: {indep}")

    shock_y = predict_with_coefs(intercept, coefs, x_shock)
    delta = shock_y - baseline_y
    delta_pct = (delta / baseline_y * 100.0) if baseline_y != 0 else None

    return {
        "model_id": model_id,
        "sector": stored.get("sector"),
        "period": shock_period["period"],
        "unit": stored.get("unit"),
        "independent_vars": [
            {"key": k, "label": stored["labels"].get(k, k)} for k in indep
        ],
        "baseline_x": baseline_x,
        "shock_x": x_shock,
        "baseline_forecast": baseline_y,
        "shock_forecast": shock_y,
        "delta": delta,
        "delta_pct": delta_pct,
        "coefficients": {
            "intercept": intercept,
            "betas": coefs,
        },
    }
