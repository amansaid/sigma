"""
Model Quality Index (MQI) — rumus wajib section 5.

MLR: MAPE 35%, Adj R² 25%, p-value 15%, VIF 10%, DW 10%, F-stat 5%.
ARIMA (bobot tereduksi): MAPE 70% + indikator time-series (RMSE-norm / AIC relatif).
"""

from __future__ import annotations

from typing import Any

# Informasi edukatif untuk non-ekonom (ditampilkan di UI)
MQI_INDICATOR_INFO: dict[str, dict[str, str]] = {
    "MAPE": {
        "definition": "Mengukur rata-rata persentase kesalahan antara hasil proyeksi dan data aktual.",
        "ideal": "<5% sangat baik; 5–10% baik; 10–20% cukup; >20% kurang",
    },
    "Adjusted R²": {
        "definition": "Mengukur kemampuan model menjelaskan variasi PDRB dengan mempertimbangkan jumlah variabel yang digunakan.",
        "ideal": ">0.8 sangat baik; 0.7–0.8 baik; 0.6–0.7 cukup; <0.6 kurang",
    },
    "p-value Variabel": {
        "definition": "Mengukur apakah setiap indikator memiliki pengaruh yang signifikan terhadap PDRB.",
        "ideal": "<0.05 signifikan; 0.05–0.10 marginal; >0.10 tidak signifikan",
    },
    "VIF": {
        "definition": "Mengukur tingkat hubungan antar variabel independen (multikolinearitas).",
        "ideal": "<5 sangat baik; 5–10 perlu perhatian; >10 tidak layak",
    },
    "Durbin-Watson": {
        "definition": "Mengukur apakah residual saling berkorelasi antar waktu (autokorelasi).",
        "ideal": "1.5–2.5 baik (ideal sekitar 2.0)",
    },
    "F-Statistic": {
        "definition": "Menguji apakah seluruh variabel independen secara bersama-sama berpengaruh terhadap PDRB.",
        "ideal": "p-value < 0.05 (model secara keseluruhan signifikan)",
    },
    "RMSE-normalized": {
        "definition": "Mengukur besarnya kesalahan prediksi relatif terhadap rata-rata nilai aktual (khusus ARIMA).",
        "ideal": "<0.05 sangat baik; <0.10 baik; <0.20 cukup; ≥0.20 kurang",
    },
    "AIC relatif": {
        "definition": "Membandingkan kualitas model ARIMA terhadap model naive (semakin kecil relatif semakin baik).",
        "ideal": "<0.85 sangat baik; <0.95 baik; <1.05 cukup; ≥1.05 kurang",
    },
}


def _score_mape(mape: float | None) -> int | None:
    if mape is None:
        return None
    if mape < 5:
        return 100
    if mape <= 10:
        return 80
    if mape <= 20:
        return 60
    return 30


def _score_adj_r2(adj_r2: float | None) -> int | None:
    if adj_r2 is None:
        return None
    if adj_r2 > 0.80:
        return 100
    if adj_r2 >= 0.70:
        return 85
    if adj_r2 >= 0.60:
        return 60
    return 40


def _score_pvalues(pvalues: list[float] | None) -> int | None:
    """p-value variabel independen saja (tanpa intercept)."""
    if not pvalues:
        return None
    n_mid = sum(1 for p in pvalues if 0.05 <= p <= 0.10)
    n_high = sum(1 for p in pvalues if p > 0.10)
    if all(p < 0.05 for p in pvalues):
        return 100
    if n_high > 1:
        return 40
    if n_mid >= 1 or n_high == 1:
        # Spesifikasi: "Ada 1 variabel dengan p-value 0.05–0.10" → 80
        # Jika ada tepat 1 variabel > 0.10, perlakukan sebagai sinyal lemah → 80
        # Jika >1 variabel > 0.10 → 40 (sudah di atas)
        return 80
    return 80


def _score_vif(max_vif: float | None) -> int | None:
    if max_vif is None:
        return None
    if max_vif < 5:
        return 100
    if max_vif <= 10:
        return 70
    return 30


def _score_durbin_watson(dw: float | None) -> int | None:
    if dw is None:
        return None
    if 1.5 <= dw <= 2.5:
        return 100
    if (1.2 <= dw < 1.5) or (2.5 < dw <= 2.8):
        return 70
    return 30


def _score_f_pvalue(f_pvalue: float | None) -> int | None:
    if f_pvalue is None:
        return None
    if f_pvalue < 0.01:
        return 100
    if f_pvalue <= 0.05:
        return 80
    return 30


def _category(score: float) -> dict[str, str]:
    if score >= 90:
        return {
            "category": "Sangat Baik",
            "color": "#166534",  # hijau tua
            "color_token": "grn",
            "recommendation": "Model sangat layak digunakan untuk forecasting dan monitoring PDRB",
        }
    if score >= 80:
        return {
            "category": "Baik",
            "color": "#22c55e",
            "color_token": "grn",
            "recommendation": "Model layak digunakan, namun tetap perlu dipantau ketika ada data baru",
        }
    if score >= 70:
        return {
            "category": "Cukup",
            "color": "#f59e0b",
            "color_token": "amb",
            "recommendation": "Model masih dapat digunakan, tapi sebaiknya dievaluasi/dibandingkan dengan model alternatif",
        }
    if score >= 60:
        return {
            "category": "Kurang",
            "color": "#f97316",
            "color_token": "amb",
            "recommendation": "Perlu perbaikan, misalnya penambahan variabel atau transformasi data",
        }
    return {
        "category": "Tidak Layak",
        "color": "#ef4444",
        "color_token": "red",
        "recommendation": "Model sebaiknya tidak digunakan sebagai dasar proyeksi sebelum diperbaiki",
    }


def _fmt_result(indicator: str, raw: Any) -> str:
    if raw is None:
        return "—"
    if indicator == "MAPE":
        return f"{raw:.2f}%"
    if indicator == "Adjusted R²":
        return f"{raw:.4f}"
    if indicator == "p-value Variabel":
        if isinstance(raw, list):
            worst = max(raw) if raw else None
            return f"worst={worst:.4f}" if worst is not None else "—"
        return str(raw)
    if indicator == "VIF":
        return f"max={raw:.2f}"
    if indicator == "Durbin-Watson":
        return f"{raw:.3f}"
    if indicator == "F-Statistic":
        return f"p={raw:.4g}"
    if indicator == "RMSE-normalized":
        return f"{raw:.4f}"
    if indicator == "AIC relatif":
        return f"{raw:.2f}"
    return str(raw)


def compute_mqi_mlr(
    *,
    mape: float | None,
    adj_r2: float | None,
    pvalues_indep: list[float],
    max_vif: float | None,
    durbin_watson: float | None,
    f_pvalue: float | None,
) -> dict[str, Any]:
    """MQI untuk MLR sesuai bobot section 5."""
    weights = {
        "MAPE": 0.35,
        "Adjusted R²": 0.25,
        "p-value Variabel": 0.15,
        "VIF": 0.10,
        "Durbin-Watson": 0.10,
        "F-Statistic": 0.05,
    }
    scores = {
        "MAPE": _score_mape(mape),
        "Adjusted R²": _score_adj_r2(adj_r2),
        "p-value Variabel": _score_pvalues(pvalues_indep),
        "VIF": _score_vif(max_vif),
        "Durbin-Watson": _score_durbin_watson(durbin_watson),
        "F-Statistic": _score_f_pvalue(f_pvalue),
    }
    raws = {
        "MAPE": mape,
        "Adjusted R²": adj_r2,
        "p-value Variabel": pvalues_indep,
        "VIF": max_vif,
        "Durbin-Watson": durbin_watson,
        "F-Statistic": f_pvalue,
    }

    breakdown = []
    total = 0.0
    weight_used = 0.0
    for name, w in weights.items():
        sc = scores[name]
        if sc is None:
            continue
        weighted = sc * w
        total += weighted
        weight_used += w
        breakdown.append(
            {
                "indicator": name,
                "result": _fmt_result(name, raws[name]),
                "raw": raws[name] if not isinstance(raws[name], list) else {
                    "values": raws[name],
                    "worst": max(raws[name]) if raws[name] else None,
                },
                "score": sc,
                "weight": w,
                "weight_pct": round(w * 100),
                "weighted": round(weighted, 2),
                "info": MQI_INDICATOR_INFO.get(name),
            }
        )

    # Normalisasi jika ada indikator None (seharusnya jarang untuk MLR lengkap)
    score = round(total / weight_used, 2) if weight_used > 0 else 0.0
    cat = _category(score)
    return {
        "score": score,
        "category": cat["category"],
        "color": cat["color"],
        "color_token": cat["color_token"],
        "recommendation": cat["recommendation"],
        "scheme": "mlr",
        "breakdown": breakdown,
        "note": None,
    }


def _score_rmse_norm(rmse_norm: float | None) -> int | None:
    """RMSE / mean(|y|) — semakin kecil semakin baik (skema kualitatif ARIMA)."""
    if rmse_norm is None:
        return None
    if rmse_norm < 0.05:
        return 100
    if rmse_norm < 0.10:
        return 80
    if rmse_norm < 0.20:
        return 60
    return 30


def _score_aic_relative(aic_rel: float | None) -> int | None:
    """
    AIC relatif vs model naive (random walk / mean).
    aic_rel = AIC_model / AIC_naive; <1 lebih baik.
    """
    if aic_rel is None:
        return None
    if aic_rel < 0.85:
        return 100
    if aic_rel < 0.95:
        return 80
    if aic_rel < 1.05:
        return 60
    return 30


def compute_mqi_arima(
    *,
    mape: float | None,
    rmse_norm: float | None,
    aic_relative: float | None,
) -> dict[str, Any]:
    """
    MQI ARIMA — bobot tereduksi karena p-value/VIF/F tidak relevan.

    Asumsi eksplisit:
    - MAPE 70%
    - RMSE-normalized 20%
    - AIC relatif vs naive 10%
    """
    weights = {
        "MAPE": 0.70,
        "RMSE-normalized": 0.20,
        "AIC relatif": 0.10,
    }
    scores = {
        "MAPE": _score_mape(mape),
        "RMSE-normalized": _score_rmse_norm(rmse_norm),
        "AIC relatif": _score_aic_relative(aic_relative),
    }
    raws = {
        "MAPE": mape,
        "RMSE-normalized": rmse_norm,
        "AIC relatif": aic_relative,
    }

    breakdown = []
    total = 0.0
    weight_used = 0.0
    for name, w in weights.items():
        sc = scores[name]
        if sc is None:
            continue
        weighted = sc * w
        total += weighted
        weight_used += w
        breakdown.append(
            {
                "indicator": name,
                "result": _fmt_result(name, raws[name]),
                "raw": raws[name],
                "score": sc,
                "weight": w,
                "weight_pct": round(w * 100),
                "weighted": round(weighted, 2),
                "info": MQI_INDICATOR_INFO.get(name),
            }
        )

    score = round(total / weight_used, 2) if weight_used > 0 else 0.0
    cat = _category(score)
    return {
        "score": score,
        "category": cat["category"],
        "color": cat["color"],
        "color_token": cat["color_token"],
        "recommendation": cat["recommendation"],
        "scheme": "arima_reduced",
        "breakdown": breakdown,
        "note": (
            "MQI ARIMA memakai bobot tereduksi: MAPE 70%, RMSE-normalized 20%, "
            "AIC relatif 10%. Indikator p-value variabel, VIF, dan F-Statistic "
            "tidak relevan untuk model univariate ARIMA."
        ),
    }
