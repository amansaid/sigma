"""
Saran otomatis kombinasi variabel independen MLR terbaik (exhaustive / stepwise).
Kriteria utama: skor MQI, lalu Adj R², lalu MAPE lebih rendah.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.stattools import durbin_watson

from models.mlr_service import (
    MissingStrategy,
    _build_dataframe,
    _compute_vif,
    _handle_missing,
    _label_map,
    _mape,
)
from models.mqi_service import compute_mqi_mlr


def _rank_key(ev: dict[str, Any]) -> tuple:
    mape = ev.get("mape")
    mape_score = -(mape if mape is not None else 999)
    return (
        ev.get("mqi_score") or 0,
        ev.get("adj_r2") or -1,
        mape_score,
        ev.get("n_significant") or 0,
        -(ev.get("n_vars") or 0),
    )


def _eval_combo(
    df: pd.DataFrame,
    target_key: str,
    indep_keys: list[str],
    labels: dict[str, str],
    missing_strategy: MissingStrategy,
) -> dict[str, Any] | None:
    cols = [target_key] + indep_keys
    try:
        train_df, _ = _handle_missing(df[cols + ["period", "year", "quarter"]].copy(), cols, missing_strategy)
    except ValueError:
        return None
    if len(train_df) < max(5, len(indep_keys) + 2):
        return None
    y = train_df[target_key].astype(float)
    X = train_df[indep_keys].astype(float)
    if X.nunique().min() < 2:
        return None
    X_const = sm.add_constant(X, has_constant="add")
    try:
        model = sm.OLS(y, X_const).fit()
    except Exception:
        return None

    mape = _mape(y.values, model.fittedvalues.values)
    dw = float(durbin_watson(model.resid))
    vif_map = _compute_vif(X_const, indep_keys)
    max_vif = float(np.nanmax(list(vif_map.values()))) if vif_map else None
    pvalues = [float(model.pvalues[k]) for k in indep_keys]
    adj_r2 = float(model.rsquared_adj)
    f_pvalue = float(model.f_pvalue) if model.f_pvalue is not None else None
    mqi = compute_mqi_mlr(
        mape=None if np.isnan(mape) else mape,
        adj_r2=adj_r2,
        pvalues_indep=pvalues,
        max_vif=max_vif if max_vif is not None and not np.isnan(max_vif) else None,
        durbin_watson=dw,
        f_pvalue=f_pvalue,
    )
    n_sig = sum(1 for p in pvalues if p < 0.05)
    return {
        "variables": indep_keys,
        "variable_labels": [labels.get(k, k) for k in indep_keys],
        "n_vars": len(indep_keys),
        "n_obs": int(model.nobs),
        "mqi_score": mqi["score"],
        "mqi_category": mqi["category"],
        "adj_r2": round(adj_r2, 6),
        "mape": None if np.isnan(mape) else round(mape, 4),
        "max_vif": None if max_vif is None or np.isnan(max_vif) else round(max_vif, 4),
        "durbin_watson": round(dw, 4),
        "f_pvalue": f_pvalue,
        "n_significant": n_sig,
        "aic": round(float(model.aic), 4),
    }


def suggest_best_variables(
    *,
    sector_data: dict[str, Any],
    missing_strategy: MissingStrategy = "exclude",
    max_vars: int | None = None,
    top_n: int = 5,
    sector_key: str | None = None,
) -> dict[str, Any]:
    candidates = [v["key"] for v in sector_data["independents"]]
    if not candidates:
        raise ValueError("Sektor tidak memiliki variabel independen.")

    labels = _label_map(sector_data)
    target_key = sector_data["target"]["key"]
    df = _build_dataframe(sector_data, candidates)

    usable = []
    for k in candidates:
        series = df[k]
        if series.notna().sum() >= 8 and series.nunique(dropna=True) >= 2:
            usable.append(k)
    if not usable:
        raise ValueError("Tidak ada variabel independen yang layak (data terlalu sedikit/konstan).")

    limit = max_vars if max_vars is not None else len(usable)
    limit = max(1, min(limit, len(usable)))

    results: list[dict[str, Any]] = []
    method = "exhaustive"

    if len(usable) <= 8:
        for r in range(1, limit + 1):
            for combo in combinations(usable, r):
                ev = _eval_combo(df, target_key, list(combo), labels, missing_strategy)
                if ev:
                    results.append(ev)
    else:
        method = "forward_stepwise"
        selected: list[str] = []
        remaining = usable[:]
        best_overall: dict[str, Any] | None = None
        while remaining and len(selected) < limit:
            trial_best = None
            for cand in remaining:
                combo = selected + [cand]
                ev = _eval_combo(df, target_key, combo, labels, missing_strategy)
                if not ev:
                    continue
                if trial_best is None or _rank_key(ev) > _rank_key(trial_best):
                    trial_best = ev
            if trial_best is None:
                break
            if best_overall is not None and _rank_key(trial_best) < _rank_key(best_overall):
                break
            results.append(trial_best)
            if best_overall is None or _rank_key(trial_best) > _rank_key(best_overall):
                best_overall = trial_best
            selected = trial_best["variables"][:]
            remaining = [k for k in usable if k not in selected]

    if not results:
        raise ValueError("Tidak ada kombinasi model yang berhasil dievaluasi.")

    results.sort(key=_rank_key, reverse=True)
    seen = set()
    unique = []
    for r in results:
        key = frozenset(r["variables"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(r)

    top = unique[: max(1, top_n)]
    best = top[0]
    return {
        "sector": sector_key,
        "method": method,
        "candidates": usable,
        "n_combinations_evaluated": len(results),
        "recommended": {
            "variables": best["variables"],
            "variable_labels": best["variable_labels"],
            "mqi_score": best["mqi_score"],
            "mqi_category": best["mqi_category"],
            "adj_r2": best["adj_r2"],
            "mape": best["mape"],
            "reason": (
                f"Kombinasi dengan MQI tertinggi ({best['mqi_score']}, {best['mqi_category']}) "
                f"di antara {len(unique)} kombinasi unik. Tie-break: Adj R² lalu MAPE."
            ),
        },
        "top": top,
    }
