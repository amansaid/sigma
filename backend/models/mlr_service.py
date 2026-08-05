"""
Multiple Linear Regression (MLR) — statsmodels.OLS + VIF + Durbin-Watson + forecast.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.stats.stattools import durbin_watson

from models.mqi_service import compute_mqi_mlr

MissingStrategy = Literal["exclude", "interpolate"]
FutureMode = Literal["naive_growth", "manual"]

# In-memory trained models (untuk shock simulation tahap 5)
TRAINED_MODELS: dict[str, dict[str, Any]] = {}


def next_periods(last_year: int, last_quarter: int, n: int) -> list[dict[str, Any]]:
    """Hitung n kuartal ke depan dari periode terakhir."""
    y, q = last_year, last_quarter
    out = []
    for _ in range(n):
        q += 1
        if q > 4:
            q = 1
            y += 1
        out.append({"year": y, "quarter": q, "period": f"{y} Q{q}"})
    return out


def _build_dataframe(sector_data: dict[str, Any], indep_keys: list[str]) -> pd.DataFrame:
    target_key = sector_data["target"]["key"]
    records = []
    for row in sector_data["rows"]:
        rec = {
            "period": row["period"],
            "year": row["year"],
            "quarter": row["quarter"],
            target_key: row["values"].get(target_key),
        }
        for k in indep_keys:
            rec[k] = row["values"].get(k)
        records.append(rec)
    return pd.DataFrame(records)


def _handle_missing(
    df: pd.DataFrame,
    cols: list[str],
    strategy: MissingStrategy,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Exclude atau interpolasi linear pada kolom yang dipakai."""
    work = df.copy()
    n_before = len(work)
    missing_mask = work[cols].isna().any(axis=1)
    n_missing_rows = int(missing_mask.sum())

    if strategy == "interpolate":
        for c in cols:
            work[c] = work[c].interpolate(method="linear", limit_direction="both")
        # Sisa NaN di ujung → tetap exclude
        work = work.dropna(subset=cols).reset_index(drop=True)
        note = (
            f"Interpolasi linear diterapkan; {n_before - len(work)} baris masih "
            f"diexclude karena NaN tersisa."
        )
    else:
        work = work.dropna(subset=cols).reset_index(drop=True)
        note = f"Exclude {n_missing_rows} baris dengan missing value pada variabel yang dipakai."

    if len(work) < 5:
        raise ValueError(
            f"Data training terlalu sedikit setelah penanganan missing ({len(work)} baris). "
            "Pilih variabel lain, ubah strategi missing, atau perkaya data."
        )
    return work, {
        "strategy": strategy,
        "n_before": n_before,
        "n_after": len(work),
        "n_dropped": n_before - len(work),
        "note": note,
    }


def _mape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    mask = y_true != 0
    if not mask.any():
        return float("nan")
    return float(np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])) * 100)


def _compute_vif(exog_with_const: pd.DataFrame, indep_keys: list[str]) -> dict[str, float]:
    """VIF per variabel independen (bukan intercept)."""
    vif_map: dict[str, float] = {}
    if len(indep_keys) == 1:
        # VIF tidak terdefinisi bermakna untuk 1 prediktor → set 1.0
        vif_map[indep_keys[0]] = 1.0
        return vif_map

    cols = list(exog_with_const.columns)
    for key in indep_keys:
        idx = cols.index(key)
        try:
            vif_map[key] = float(variance_inflation_factor(exog_with_const.values, idx))
        except Exception:
            vif_map[key] = float("nan")
    return vif_map


def _naive_growth_project(
    series: pd.Series,
    horizon: int,
) -> list[float]:
    """Proyeksi naive: pertumbuhan kuartalan rata-rata historis (qoq)."""
    s = series.dropna().astype(float)
    if len(s) < 2:
        last = float(s.iloc[-1]) if len(s) else 0.0
        return [last] * horizon

    growths = s.pct_change().dropna()
    # Filter inf/-inf
    growths = growths.replace([np.inf, -np.inf], np.nan).dropna()
    avg_g = float(growths.mean()) if len(growths) else 0.0
    # Batasi pertumbuhan ekstrem
    avg_g = float(np.clip(avg_g, -0.5, 0.5))

    last = float(s.iloc[-1])
    out = []
    cur = last
    for _ in range(horizon):
        cur = cur * (1.0 + avg_g)
        out.append(cur)
    return out


def _label_map(sector_data: dict[str, Any]) -> dict[str, str]:
    m = {sector_data["target"]["key"]: sector_data["target"]["label"]}
    for v in sector_data["independents"]:
        m[v["key"]] = v["label"]
    return m


def run_mlr(
    *,
    sector_data: dict[str, Any],
    independent_vars: list[str],
    horizon: int = 4,
    missing_strategy: MissingStrategy = "exclude",
    future_mode: FutureMode = "naive_growth",
    future_input: dict[str, list[float]] | None = None,
    sector_key: str | None = None,
) -> dict[str, Any]:
    """
    Fit OLS, hitung koefisien/VIF/MQI, forecast n kuartal.

    future_input (jika future_mode=manual):
      { var_key: [v_t+1, v_t+2, ..., v_t+horizon] }
    """
    if not independent_vars:
        raise ValueError("Minimal 1 variabel independen harus dipilih untuk MLR.")
    if horizon < 1 or horizon > 8:
        raise ValueError("Horizon harus antara 1–8 kuartal.")

    valid_keys = {v["key"] for v in sector_data["independents"]}
    unknown = [k for k in independent_vars if k not in valid_keys]
    if unknown:
        raise ValueError(f"Variabel independen tidak valid: {unknown}. Pilihan: {sorted(valid_keys)}")

    # Unik + pertahankan urutan
    indep_keys = list(dict.fromkeys(independent_vars))
    target_key = sector_data["target"]["key"]
    labels = _label_map(sector_data)

    df = _build_dataframe(sector_data, indep_keys)
    cols = [target_key] + indep_keys
    train_df, missing_info = _handle_missing(df, cols, missing_strategy)

    y = train_df[target_key].astype(float)
    X = train_df[indep_keys].astype(float)
    X_const = sm.add_constant(X, has_constant="add")

    model = sm.OLS(y, X_const).fit()
    fitted = model.fittedvalues
    mape = _mape(y.values, fitted.values)
    dw = float(durbin_watson(model.resid))
    vif_map = _compute_vif(X_const, indep_keys)
    max_vif = float(np.nanmax(list(vif_map.values()))) if vif_map else None

    # Koefisien table
    coefficients = []
    # Intercept
    coefficients.append(
        {
            "variable": "Intercept",
            "variable_key": "const",
            "coefficient": float(model.params.get("const", model.params.iloc[0])),
            "std_error": float(model.bse.get("const", model.bse.iloc[0])),
            "t_stat": float(model.tvalues.get("const", model.tvalues.iloc[0])),
            "p_value": float(model.pvalues.get("const", model.pvalues.iloc[0])),
            "vif": None,
        }
    )
    pvalues_indep: list[float] = []
    for key in indep_keys:
        pv = float(model.pvalues[key])
        pvalues_indep.append(pv)
        coefficients.append(
            {
                "variable": labels.get(key, key),
                "variable_key": key,
                "coefficient": float(model.params[key]),
                "std_error": float(model.bse[key]),
                "t_stat": float(model.tvalues[key]),
                "p_value": pv,
                "vif": None if np.isnan(vif_map.get(key, np.nan)) else round(vif_map[key], 4),
            }
        )

    adj_r2 = float(model.rsquared_adj)
    f_pvalue = float(model.f_pvalue) if model.f_pvalue is not None else None

    mqi = compute_mqi_mlr(
        mape=mape if not np.isnan(mape) else None,
        adj_r2=adj_r2,
        pvalues_indep=pvalues_indep,
        max_vif=max_vif if max_vif is not None and not np.isnan(max_vif) else None,
        durbin_watson=dw,
        f_pvalue=f_pvalue,
    )

    # Future X
    last_row = train_df.iloc[-1]
    last_year = int(last_row["year"])
    last_quarter = int(last_row["quarter"])
    periods = next_periods(last_year, last_quarter, horizon)

    future_x: dict[str, list[float]] = {}
    if future_mode == "manual":
        if not future_input:
            raise ValueError("future_mode=manual membutuhkan future_input.")
        for key in indep_keys:
            vals = future_input.get(key)
            if vals is None or len(vals) < horizon:
                raise ValueError(
                    f"future_input['{key}'] harus berisi minimal {horizon} nilai."
                )
            future_x[key] = [float(v) for v in vals[:horizon]]
    else:
        for key in indep_keys:
            # Gunakan seluruh series historis mentah (setelah missing handling pada train)
            future_x[key] = _naive_growth_project(train_df[key], horizon)

    intercept = float(model.params["const"])
    coefs = {k: float(model.params[k]) for k in indep_keys}

    forecast = []
    for i, p in enumerate(periods):
        x_row = {k: future_x[k][i] for k in indep_keys}
        yhat = intercept + sum(coefs[k] * x_row[k] for k in indep_keys)
        forecast.append(
            {
                "period": p["period"],
                "year": p["year"],
                "quarter": p["quarter"],
                "y_hat": float(yhat),
                "x": x_row,
            }
        )

    # Actual + fitted series for chart
    fitted_arr = np.asarray(fitted, dtype=float)
    actual = []
    for i, (_, r) in enumerate(train_df.iterrows()):
        fit_i = float(fitted_arr[i]) if i < len(fitted_arr) and not np.isnan(fitted_arr[i]) else None
        actual.append(
            {
                "period": r["period"],
                "year": int(r["year"]),
                "quarter": int(r["quarter"]),
                "y": float(r[target_key]),
                "fitted": fit_i,
            }
        )

    model_id = str(uuid.uuid4())
    TRAINED_MODELS[model_id] = {
        "type": "mlr",
        "model_id": model_id,
        "sector": sector_key,
        "target_key": target_key,
        "independent_vars": indep_keys,
        "intercept": intercept,
        "coefficients": coefs,
        "labels": labels,
        "last_period": {
            "year": last_year,
            "quarter": last_quarter,
            "period": f"{last_year} Q{last_quarter}",
        },
        "baseline_forecast": forecast,
        "future_x_baseline": future_x,
        "horizon": horizon,
        "unit": sector_data["target"]["unit"],
    }

    return {
        "model_id": model_id,
        "model_type": "mlr",
        "sector": sector_key,
        "target": sector_data["target"],
        "independent_vars": [
            {"key": k, "label": labels.get(k, k)} for k in indep_keys
        ],
        "n_obs": int(model.nobs),
        "missing_handling": missing_info,
        "future_mode": future_mode,
        "horizon": horizon,
        "last_period": f"{last_year} Q{last_quarter}",
        "actual": actual,
        "forecast": forecast,
        "coefficients": coefficients,
        "mqi": mqi,
        "raw_stats": {
            "mape": None if np.isnan(mape) else round(mape, 4),
            "adj_r2": round(adj_r2, 6),
            "r2": round(float(model.rsquared), 6),
            "durbin_watson": round(dw, 4),
            "f_statistic": round(float(model.fvalue), 4) if model.fvalue is not None else None,
            "f_pvalue": f_pvalue,
            "max_vif": None if max_vif is None or np.isnan(max_vif) else round(max_vif, 4),
            "aic": round(float(model.aic), 4),
            "bic": round(float(model.bic), 4),
        },
    }


def predict_with_coefs(
    intercept: float,
    coefficients: dict[str, float],
    x_values: dict[str, float],
) -> float:
    """Hitung Y dari koefisien tersimpan (untuk shock, tanpa retrain)."""
    return float(intercept + sum(coefficients[k] * float(x_values[k]) for k in coefficients))
