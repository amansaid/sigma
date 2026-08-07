"""
ARIMA univariate — pmdarima.auto_arima (+ opsi order manual) + forecast + MQI tereduksi.

Dapat memproyeksikan PDRB target ATAU variabel independen sektor (series_key).
"""

from __future__ import annotations

import uuid
import warnings
from typing import Any

import numpy as np
import pandas as pd

from models.mlr_service import next_periods
from models.mqi_service import compute_mqi_arima

TRAINED_ARIMA: dict[str, dict[str, Any]] = {}


def _mape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    mask = y_true != 0
    if not mask.any():
        return float("nan")
    return float(np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])) * 100)


def _resolve_series_meta(sector_data: dict[str, Any], series_key: str | None) -> dict[str, Any]:
    """Ambil metadata variabel: target (default) atau independen."""
    target = sector_data["target"]
    if not series_key or series_key == target["key"]:
        return {**target, "is_target": True}
    for v in sector_data["independents"]:
        if v["key"] == series_key:
            return {**v, "is_target": False}
    allowed = [target["key"]] + [v["key"] for v in sector_data["independents"]]
    raise ValueError(f"series_key '{series_key}' tidak valid. Pilihan: {allowed}")


def _build_series(sector_data: dict[str, Any], series_key: str) -> pd.DataFrame:
    records = []
    for row in sector_data["rows"]:
        y = row["values"].get(series_key)
        if y is None:
            continue
        records.append(
            {
                "period": row["period"],
                "year": row["year"],
                "quarter": row["quarter"],
                "y": float(y),
            }
        )
    df = pd.DataFrame(records)
    if df.empty:
        raise ValueError(f"Tidak ada data valid untuk series '{series_key}'.")
    return df


def _fit_auto_arima(y: pd.Series, seasonal: bool = False):
    try:
        import pmdarima as pm
    except ImportError as exc:
        raise RuntimeError(
            "pmdarima belum terpasang. Jalankan: pip install pmdarima"
        ) from exc

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = pm.auto_arima(
            y,
            start_p=0,
            start_q=0,
            max_p=3,
            max_q=3,
            max_d=2,
            seasonal=seasonal,
            m=4 if seasonal else 1,
            stepwise=True,
            suppress_warnings=True,
            error_action="ignore",
            trace=False,
            information_criterion="aic",
        )
    return model


def _fit_manual_arima(y: pd.Series, order: tuple[int, int, int]):
    from statsmodels.tsa.arima.model import ARIMA

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = ARIMA(y, order=order).fit()
    return model


def _naive_aic(y: np.ndarray) -> float:
    n = len(y)
    if n < 2:
        return float("nan")
    resid = y - np.mean(y)
    sse = float(np.sum(resid**2))
    sigma2 = sse / n
    if sigma2 <= 0:
        return float("nan")
    return float(n * np.log(sigma2) + 2 * 1)


def run_arima(
    *,
    sector_data: dict[str, Any],
    horizon: int = 4,
    order: tuple[int, int, int] | None = None,
    auto: bool = True,
    seasonal: bool = False,
    alpha: float = 0.05,
    sector_key: str | None = None,
    series_key: str | None = None,
) -> dict[str, Any]:
    """
    Fit ARIMA pada satu series (PDRB target atau variabel independen).

    series_key=None → default ke target PDRB sektor.
    """
    if horizon < 1 or horizon > 8:
        raise ValueError("Horizon harus antara 1–8 kuartal.")

    series_meta = _resolve_series_meta(sector_data, series_key)
    key = series_meta["key"]
    df = _build_series(sector_data, key)
    if len(df) < 8:
        raise ValueError(
            f"Data historis terlalu sedikit untuk ARIMA ({len(df)} observasi). Minimal ~8 kuartal."
        )

    y = df["y"].astype(float)
    y_arr = y.values

    if auto or order is None:
        model = _fit_auto_arima(y, seasonal=seasonal)
        order_used = tuple(int(x) for x in model.order)  # type: ignore[assignment]
        aic = float(model.aic())
        try:
            bic = float(model.bic())
        except Exception:
            bic = None
        fitted_vals = np.asarray(model.predict_in_sample(), dtype=float)
        fc, conf = model.predict(n_periods=horizon, return_conf_int=True, alpha=alpha)
        forecast_mean = np.asarray(fc, dtype=float)
        conf_int = np.asarray(conf, dtype=float)
        backend = "pmdarima.auto_arima"
    else:
        order_used = (int(order[0]), int(order[1]), int(order[2]))
        model = _fit_manual_arima(y, order_used)
        aic = float(model.aic)
        bic = float(model.bic)
        fitted_vals = np.asarray(model.fittedvalues, dtype=float)
        if len(fitted_vals) < len(y_arr):
            pad = len(y_arr) - len(fitted_vals)
            fitted_vals = np.concatenate([np.full(pad, np.nan), fitted_vals])
        fc_res = model.get_forecast(steps=horizon)
        forecast_mean = np.asarray(fc_res.predicted_mean, dtype=float)
        ci = fc_res.conf_int(alpha=alpha)
        conf_int = np.asarray(ci.values if hasattr(ci, "values") else ci, dtype=float)
        backend = "statsmodels.ARIMA"

    mask = ~np.isnan(fitted_vals)
    mape = _mape(y_arr[mask], fitted_vals[mask])

    resid = y_arr[mask] - fitted_vals[mask]
    rmse = float(np.sqrt(np.mean(resid**2))) if mask.any() else float("nan")
    mean_abs = float(np.mean(np.abs(y_arr[mask]))) if mask.any() else float("nan")
    rmse_norm = (rmse / mean_abs) if mean_abs and mean_abs > 0 else float("nan")

    naive_aic = _naive_aic(y_arr)
    aic_rel = (aic / naive_aic) if naive_aic and not np.isnan(naive_aic) and naive_aic != 0 else None

    mqi = compute_mqi_arima(
        mape=None if np.isnan(mape) else mape,
        rmse_norm=None if np.isnan(rmse_norm) else rmse_norm,
        aic_relative=aic_rel,
    )

    last = df.iloc[-1]
    last_year, last_quarter = int(last["year"]), int(last["quarter"])
    periods = next_periods(last_year, last_quarter, horizon)

    forecast = []
    for i, p in enumerate(periods):
        item: dict[str, Any] = {
            "period": p["period"],
            "year": p["year"],
            "quarter": p["quarter"],
            "y_hat": float(forecast_mean[i]),
        }
        if conf_int is not None and i < len(conf_int):
            item["ci_lower"] = float(conf_int[i][0])
            item["ci_upper"] = float(conf_int[i][1])
        forecast.append(item)

    actual = []
    for i in range(len(df)):
        r = df.iloc[i]
        fitted_i = (
            None
            if i >= len(fitted_vals) or np.isnan(fitted_vals[i])
            else float(fitted_vals[i])
        )
        actual.append(
            {
                "period": r["period"],
                "year": int(r["year"]),
                "quarter": int(r["quarter"]),
                "y": float(r["y"]),
                "fitted": fitted_i,
            }
        )

    model_id = str(uuid.uuid4())
    TRAINED_ARIMA[model_id] = {
        "type": "arima",
        "model_id": model_id,
        "sector": sector_key,
        "series_key": key,
        "order": order_used,
        "horizon": horizon,
        "last_period": {
            "year": last_year,
            "quarter": last_quarter,
            "period": f"{last_year} Q{last_quarter}",
        },
        "baseline_forecast": forecast,
    }

    return {
        "model_id": model_id,
        "model_type": "arima",
        "sector": sector_key,
        "series": {
            "key": key,
            "label": series_meta["label"],
            "unit": series_meta["unit"],
            "is_target": series_meta["is_target"],
        },
        "target": sector_data["target"],
        "backend": backend,
        "auto": bool(auto or order is None),
        "order": {"p": order_used[0], "d": order_used[1], "q": order_used[2]},
        "seasonal": seasonal,
        "n_obs": len(df),
        "horizon": horizon,
        "alpha": alpha,
        "last_period": f"{last_year} Q{last_quarter}",
        "actual": actual,
        "forecast": forecast,
        "coefficients": None,
        "mqi": mqi,
        "raw_stats": {
            "mape": None if np.isnan(mape) else round(mape, 4),
            "rmse": None if np.isnan(rmse) else round(rmse, 4),
            "rmse_norm": None if np.isnan(rmse_norm) else round(rmse_norm, 6),
            "aic": round(aic, 4),
            "bic": None if bic is None else round(bic, 4),
            "aic_naive": None if np.isnan(naive_aic) else round(naive_aic, 4),
            "aic_relative": None if aic_rel is None else round(aic_rel, 6),
            "adj_r2": None,
            "durbin_watson": None,
            "f_pvalue": None,
            "max_vif": None,
        },
        "shock_available": False,
        "shock_note": (
            "Simulasi shock tidak tersedia untuk ARIMA karena model univariate "
            "tidak memiliki koefisien variabel independen yang bisa di-shock. "
            "Gunakan model MLR untuk shock simulation."
        ),
    }
