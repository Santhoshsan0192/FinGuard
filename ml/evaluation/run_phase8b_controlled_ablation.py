"""
FinGuard Phase 8B — Controlled Feature Ablation and Fair Model Evaluation

Guarantees:
1. ZERO modifications to ml/models/finguard_xgb.json or ml/models/finguard_calibrator.joblib
   (SHA-256 verified before and after).
2. ZERO writes or connections to MongoDB (including finguard_shadow).
3. ZERO overwrites of existing results/ files; all outputs saved strictly under results/phase8b/.
4. Identical locked chronological split (472,432 train / 118,108 val) and identical
   TransactionIDs & ground-truth labels across every configuration.
5. ZERO validation-label leakage: no training, hyperparameter selection, early stopping,
   feature selection, or calibration fitting uses validation labels.
"""

import os
import sys
import json
import time
import hashlib
import gc
import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
import shap
from sklearn.linear_model import LogisticRegression
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import (
    roc_auc_score,
    average_precision_score,
    brier_score_loss,
    log_loss,
    precision_score,
    recall_score,
    f1_score,
    accuracy_score,
    confusion_matrix,
)

EVAL_DIR = os.path.dirname(__file__)
ML_DIR = os.path.abspath(os.path.join(EVAL_DIR, ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(ML_DIR, ".."))

if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)
if EVAL_DIR not in sys.path:
    sys.path.insert(0, EVAL_DIR)

from features import CORE_23_FEATURES, EXTENDED_FEATURES
from evaluation.phase8b_fast_features import (
    build_finguard_causal_features,
    extract_kaggle_features_leakage_safe,
    derive_finguard_customer_id,
    _compute_pop_stats,
)

DATA_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "ieee-fraud-detection")
TRANSACTION_CSV = os.path.join(DATA_DIR, "train_transaction.csv")
IDENTITY_CSV = os.path.join(DATA_DIR, "train_identity.csv")

KAGGLE_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "finguard_results")
KAGGLE_PREDS_CSV = os.path.join(KAGGLE_DIR, "validation_predictions.csv")
KAGGLE_BASELINE_MODEL = os.path.join(KAGGLE_DIR, "baseline_xgboost.json")
KAGGLE_BEHAVIOURAL_MODEL = os.path.join(ML_DIR, "kaggle_prototype", "behavioural_xgboost.json")

PROD_MODEL = os.path.join(ML_DIR, "models", "finguard_xgb.json")
PROD_CALIBRATOR = os.path.join(ML_DIR, "models", "finguard_calibrator.joblib")

OUT_DIR = os.path.join(PROJECT_ROOT, "results", "phase8b")
ARTIFACTS_DIR = os.path.join(OUT_DIR, "artifacts")

TRAIN_COUNT = 472432
VAL_COUNT = 118108
# Strictly chronological internal calibration sub-split inside the 472,432 training partition
CAL_FIT_COUNT = int(TRAIN_COUNT * 0.80)  # 377,945 rows (first 80% of training)
CAL_HOLDOUT_COUNT = TRAIN_COUNT - CAL_FIT_COUNT  # 94,487 rows (last 20% of training)

CONTROLLED_HP = {
    "n_estimators": 300,
    "max_depth": 6,
    "learning_rate": 0.05,
    "subsample": 0.85,
    "colsample_bytree": 0.85,
    "reg_lambda": 2.0,
    "tree_method": "hist",
    "objective": "binary:logistic",
    "eval_metric": "aucpr",
    "random_state": 42,
    "n_jobs": -1,
}

LEGACY_A_HP = {
    "n_estimators": 100,
    "max_depth": 4,
    "learning_rate": 0.06,
    "subsample": 0.85,
    "colsample_bytree": 0.85,
    "reg_lambda": 2.0,
    "scale_pos_weight": 4.0,
    "tree_method": "hist",
    "objective": "binary:logistic",
    "eval_metric": "logloss",
    "random_state": 42,
    "n_jobs": -1,
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def calculate_ece(y_true, y_prob, n_bins=10):
    bin_boundaries = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        lo, hi = bin_boundaries[i], bin_boundaries[i + 1]
        if i < n_bins - 1:
            mask = (y_prob >= lo) & (y_prob < hi)
        else:
            mask = (y_prob >= lo) & (y_prob <= hi)
        prop = float(np.mean(mask))
        if prop > 0:
            ece += abs(float(np.mean(y_prob[mask])) - float(np.mean(y_true[mask]))) * prop
    return float(ece)


def safe_logit(p):
    p_clip = np.clip(p, 1e-6, 1.0 - 1e-6)
    return np.log(p_clip / (1.0 - p_clip))


class LogitPlattCalibrator:
    """Leakage-safe Platt scaling fit strictly on out-of-time training holdout logits."""

    def __init__(self):
        self.lr = LogisticRegression(C=1e6, solver="lbfgs", max_iter=500)

    def fit(self, probs, y):
        self.lr.fit(safe_logit(probs).reshape(-1, 1), y)
        return self

    def predict(self, probs):
        return self.lr.predict_proba(safe_logit(probs).reshape(-1, 1))[:, 1]


def metrics_at_threshold(y_true, y_prob, threshold):
    y_pred = (y_prob >= threshold).astype(np.int32)
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1])
    fpr = float(fp / (tn + fp)) if (tn + fp) > 0 else 0.0
    return {
        "threshold": round(float(threshold), 6),
        "alert_count": tp + fp,
        "alert_rate_pct": round(float((tp + fp) / len(y_true) * 100.0), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "true_negatives": tn,
        "false_positives": fp,
        "false_negatives": fn,
        "true_positives": tp,
        "false_positive_rate": round(fpr, 4),
    }


def evaluate_probabilities(y_true, y_prob):
    p_clip = np.clip(y_prob, 1e-6, 1.0 - 1e-6)
    return {
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 5),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 5),
        "brier_score": round(float(brier_score_loss(y_true, y_prob)), 5),
        "log_loss": round(float(log_loss(y_true, p_clip)), 5),
        "ece_10bin": round(float(calculate_ece(y_true, y_prob, n_bins=10)), 5),
        "mean_predicted_prob": round(float(np.mean(y_prob)), 5),
        "threshold_0_50": metrics_at_threshold(y_true, y_prob, 0.50),
        "threshold_0_75": metrics_at_threshold(y_true, y_prob, 0.75),
    }


def matched_alert_volume_metrics(y_true, y_prob):
    """Compare models at identical top-K alert volumes (rank-based, invariant to calibration)."""
    n = len(y_true)
    order = np.argsort(-y_prob, kind="mergesort")
    y_sorted = y_true[order]
    total_fraud = int(np.sum(y_true))
    out = {}
    for label, frac in [("top_1pct", 0.01), ("top_3_44pct_prevalence", total_fraud / n), ("top_5pct", 0.05), ("top_10pct", 0.10)]:
        k = max(1, round(n * frac))
        tp = int(np.sum(y_sorted[:k]))
        fp = k - tp
        fn = total_fraud - tp
        tn = (n - total_fraud) - fp
        thresh = float(y_prob[order[k - 1]])
        prec = tp / k
        rec = tp / total_fraud
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        fpr = fp / (tn + fp)
        out[label] = {
            "alert_count": k,
            "threshold_cutoff": round(thresh, 6),
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1_score": round(f1, 4),
            "true_positives": tp,
            "false_positives": fp,
            "false_positive_rate": round(fpr, 4),
        }
    return out


def matched_recall_metrics(y_true, y_prob):
    """Post-hoc diagnostic operating points at matched recall targets (50%, 70%)."""
    n = len(y_true)
    order = np.argsort(-y_prob, kind="mergesort")
    y_sorted = y_true[order]
    cum_tp = np.cumsum(y_sorted)
    total_fraud = int(cum_tp[-1])
    out = {}
    for label, target in [("recall_50pct", 0.50), ("recall_70pct", 0.70)]:
        target_tp = int(np.ceil(total_fraud * target))
        idx = int(np.searchsorted(cum_tp, target_tp))
        k = idx + 1
        tp = int(cum_tp[idx])
        fp = k - tp
        tn = (n - total_fraud) - fp
        prec = tp / k
        rec = tp / total_fraud
        fpr = fp / (tn + fp)
        out[label] = {
            "target_recall": target,
            "achieved_recall": round(rec, 4),
            "alert_count": k,
            "alert_rate_pct": round(k / n * 100.0, 4),
            "threshold_cutoff": round(float(y_prob[order[idx]]), 6),
            "precision": round(prec, 4),
            "false_positives": fp,
            "false_positive_rate": round(fpr, 4),
        }
    return out


def paired_bootstrap_deltas(y_true, probs_a, probs_b, n_boot=400, seed=42):
    """Paired bootstrap 95% confidence interval for (Model B - Model A) on ROC-AUC and PR-AUC."""
    rng = np.random.RandomState(seed)
    n = len(y_true)
    # Stratified paired indices preserve exact fraud count per replicate
    pos_idx = np.where(y_true == 1)[0]
    neg_idx = np.where(y_true == 0)[0]
    n_pos, n_neg = len(pos_idx), len(neg_idx)

    roc_deltas = np.empty(n_boot, dtype=np.float64)
    pr_deltas = np.empty(n_boot, dtype=np.float64)
    for b in range(n_boot):
        s_pos = rng.choice(pos_idx, size=n_pos, replace=True)
        s_neg = rng.choice(neg_idx, size=n_neg, replace=True)
        idx = np.concatenate([s_pos, s_neg])
        yb = y_true[idx]
        pa = probs_a[idx]
        pb = probs_b[idx]
        roc_deltas[b] = roc_auc_score(yb, pb) - roc_auc_score(yb, pa)
        pr_deltas[b] = average_precision_score(yb, pb) - average_precision_score(yb, pa)

    return {
        "n_bootstrap": n_boot,
        "roc_auc_delta_mean": round(float(np.mean(roc_deltas)), 5),
        "roc_auc_delta_ci95": [round(float(np.percentile(roc_deltas, 2.5)), 5), round(float(np.percentile(roc_deltas, 97.5)), 5)],
        "pr_auc_delta_mean": round(float(np.mean(pr_deltas)), 5),
        "pr_auc_delta_ci95": [round(float(np.percentile(pr_deltas, 2.5)), 5), round(float(np.percentile(pr_deltas, 97.5)), 5)],
        "pr_auc_ci_excludes_zero": bool(np.percentile(pr_deltas, 2.5) > 0 or np.percentile(pr_deltas, 97.5) < 0),
        "roc_auc_ci_excludes_zero": bool(np.percentile(roc_deltas, 2.5) > 0 or np.percentile(roc_deltas, 97.5) < 0),
    }


def benchmark_inference_and_shap(booster, X_val_df, feature_names, infer_batch=1000, shap_batch=200, repeats=3):
    """
    Standardized CPU latency benchmark:
    - Identical hardware, batch size, warm-up excluded, median of `repeats` runs.
    - Uses native xgb.Booster + xgb.DMatrix and shap.TreeExplainer uniformly.
    """
    X_inf = X_val_df.iloc[:infer_batch][feature_names]
    dmat_inf = xgb.DMatrix(X_inf, feature_names=feature_names)
    # Warm-up
    _ = booster.predict(dmat_inf)
    inf_times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        _ = booster.predict(dmat_inf)
        inf_times.append(time.perf_counter() - t0)
    med_inf = float(np.median(inf_times))

    # Full 118k batch single timing for reference
    dmat_full = xgb.DMatrix(X_val_df[feature_names], feature_names=feature_names)
    t0 = time.perf_counter()
    _ = booster.predict(dmat_full)
    full_inf_sec = time.perf_counter() - t0

    # TreeSHAP timing (200-row batch, warm-up excluded)
    explainer = shap.TreeExplainer(booster)
    X_shap = X_val_df.iloc[:shap_batch][feature_names]
    dmat_shap = xgb.DMatrix(X_shap, feature_names=feature_names)
    _ = explainer.shap_values(dmat_shap)
    shap_times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        _ = explainer.shap_values(dmat_shap)
        shap_times.append(time.perf_counter() - t0)
    med_shap = float(np.median(shap_times))

    return {
        "infer_batch_size": infer_batch,
        "infer_median_ms_batch": round(med_inf * 1000.0, 3),
        "infer_ms_per_tx": round((med_inf / infer_batch) * 1000.0, 5),
        "infer_throughput_tx_sec_1k_batch": round(infer_batch / med_inf, 1),
        "infer_full_118k_sec": round(full_inf_sec, 3),
        "infer_throughput_tx_sec_118k": round(len(X_val_df) / full_inf_sec, 1),
        "shap_batch_size": shap_batch,
        "shap_median_sec_batch": round(med_shap, 4),
        "shap_ms_per_tx": round((med_shap / shap_batch) * 1000.0, 4),
        "repeats": repeats,
    }


def train_and_eval_config(name, feature_names, X_train, y_train, X_val, y_val, hp, artifact_prefix):
    print(f"\n>>> Training [{name}] ({len(feature_names)} features, {len(X_train):,} rows)...")
    t0 = time.perf_counter()
    model = xgb.XGBClassifier(**hp)
    # STRICT ZERO-LEAKAGE: NO eval_set touching validation!
    model.fit(X_train[feature_names], y_train, verbose=False)
    train_sec = time.perf_counter() - t0

    model_path = os.path.join(ARTIFACTS_DIR, f"{artifact_prefix}_full472k.json")
    model.save_model(model_path)

    booster = model.get_booster()
    dval = xgb.DMatrix(X_val[feature_names], feature_names=feature_names)
    raw_probs_val = booster.predict(dval).astype(np.float64)

    metrics_raw = evaluate_probabilities(y_val, raw_probs_val)
    matched_vol = matched_alert_volume_metrics(y_val, raw_probs_val)
    matched_rec = matched_recall_metrics(y_val, raw_probs_val)
    latency = benchmark_inference_and_shap(booster, X_val, feature_names)

    print(
        f"  [+] Done in {train_sec:.2f}s | ROC-AUC={metrics_raw['roc_auc']:.5f} | "
        f"PR-AUC={metrics_raw['pr_auc']:.5f} | Brier(raw)={metrics_raw['brier_score']:.5f} | "
        f"FP@0.50={metrics_raw['threshold_0_50']['false_positives']:,} | SHAP={latency['shap_ms_per_tx']:.3f} ms/tx"
    )

    return {
        "name": name,
        "feature_count": len(feature_names),
        "train_rows": len(X_train),
        "val_rows": len(X_val),
        "train_time_sec": round(train_sec, 2),
        "hyperparameters": hp,
        "early_stopping_used": False,
        "validation_labels_used_in_training": False,
        "model_artifact": os.path.relpath(model_path, PROJECT_ROOT),
        "raw_metrics": metrics_raw,
        "matched_alert_volume": matched_vol,
        "matched_recall_diagnostic": matched_rec,
        "latency": latency,
    }, raw_probs_val


def run_temporal_calibration_study(name, feature_names, X_train, y_train, X_val, y_val, hp, artifact_prefix):
    """
    Strictly leakage-safe temporal calibration:
    - Fits base model on train_fit [0, 377,945) (first 80% of training).
    - Generates out-of-time raw probabilities on train_cal [377,945, 472,432) (last 20% of training).
    - Fits Platt Scaling (logit LogisticRegression) and IsotonicRegression ONLY on train_cal.
    - Evaluates raw, Platt, and Isotonic separately on the final locked 118,108 validation set.
    """
    print(f"  [*] Temporal calibration study for [{name}] (fit={CAL_FIT_COUNT:,} / cal={CAL_HOLDOUT_COUNT:,} / val={len(y_val):,})...")
    X_fit = X_train.iloc[:CAL_FIT_COUNT][feature_names]
    y_fit = y_train[:CAL_FIT_COUNT]
    X_cal = X_train.iloc[CAL_FIT_COUNT:][feature_names]
    y_cal = y_train[CAL_FIT_COUNT:]

    t0 = time.perf_counter()
    model_cal = xgb.XGBClassifier(**hp)
    model_cal.fit(X_fit, y_fit, verbose=False)
    fit_sec = time.perf_counter() - t0

    booster_cal = model_cal.get_booster()
    cal_raw = booster_cal.predict(xgb.DMatrix(X_cal, feature_names=feature_names)).astype(np.float64)
    val_raw = booster_cal.predict(xgb.DMatrix(X_val[feature_names], feature_names=feature_names)).astype(np.float64)

    # Fit calibrators STRICTLY on train_cal (never on val!)
    platt = LogitPlattCalibrator().fit(cal_raw, y_cal)
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(cal_raw, y_cal)

    val_platt = platt.predict(val_raw)
    val_iso = iso.predict(val_raw)

    # Save artifacts strictly under results/phase8b/artifacts/
    base_cal_path = os.path.join(ARTIFACTS_DIR, f"{artifact_prefix}_cal_base378k.json")
    platt_path = os.path.join(ARTIFACTS_DIR, f"{artifact_prefix}_platt_calibrator.joblib")
    iso_path = os.path.join(ARTIFACTS_DIR, f"{artifact_prefix}_isotonic_calibrator.joblib")
    model_cal.save_model(base_cal_path)
    joblib.dump(platt, platt_path)
    joblib.dump(iso, iso_path)

    res = {
        "fit_rows": CAL_FIT_COUNT,
        "cal_rows": CAL_HOLDOUT_COUNT,
        "cal_fraud_count": int(np.sum(y_cal)),
        "cal_fraud_rate_pct": round(float(np.mean(y_cal) * 100.0), 4),
        "fit_time_sec": round(fit_sec, 2),
        "base_model_artifact": os.path.relpath(base_cal_path, PROJECT_ROOT),
        "platt_artifact": os.path.relpath(platt_path, PROJECT_ROOT),
        "isotonic_artifact": os.path.relpath(iso_path, PROJECT_ROOT),
        "raw": evaluate_probabilities(y_val, val_raw),
        "platt_sigmoid_on_logit": evaluate_probabilities(y_val, val_platt),
        "isotonic": evaluate_probabilities(y_val, val_iso),
    }
    print(
        f"      raw Brier={res['raw']['brier_score']:.5f} (ECE={res['raw']['ece_10bin']:.5f}) -> "
        f"Platt Brier={res['platt_sigmoid_on_logit']['brier_score']:.5f} (ECE={res['platt_sigmoid_on_logit']['ece_10bin']:.5f}) | "
        f"Isotonic Brier={res['isotonic']['brier_score']:.5f} (ECE={res['isotonic']['ece_10bin']:.5f})"
    )
    return res


def main():
    t_start = time.perf_counter()
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(ARTIFACTS_DIR, exist_ok=True)

    print("=" * 80)
    print("FINGUARD PHASE 8B — CONTROLLED FEATURE ABLATION & FAIR MODEL EVALUATION")
    print("=" * 80)

    # 0. Record production artifact checksums BEFORE run
    prod_hashes_before = {
        "finguard_xgb.json": sha256_file(PROD_MODEL),
        "finguard_calibrator.joblib": sha256_file(PROD_CALIBRATOR),
    }
    print("[0] Recorded production artifact SHA-256 checksums before execution.")

    # 1. Load full IEEE-CIS dataset and lock exact chronological split
    print("\n[1] Loading IEEE-CIS dataset & verifying locked Phase 4C chronological split...")
    df_raw = pd.read_csv(TRANSACTION_CSV)
    df_id = pd.read_csv(IDENTITY_CSV, usecols=["TransactionID", "DeviceType"])
    df_raw = df_raw.sort_values(by=["TransactionDT", "TransactionID"]).reset_index(drop=True)
    assert len(df_raw) == TRAIN_COUNT + VAL_COUNT, f"Expected {TRAIN_COUNT+VAL_COUNT}, got {len(df_raw)}"

    # Merge DeviceType strictly by TransactionID
    df_merged_dev = pd.merge(
        df_raw[["TransactionID"]], df_id, on="TransactionID", how="left"
    )
    assert len(df_merged_dev) == len(df_raw)
    assert (df_merged_dev["TransactionID"].values == df_raw["TransactionID"].values).all()
    df_raw["DeviceType"] = df_merged_dev["DeviceType"].values
    del df_id, df_merged_dev

    tx_ids_all = df_raw["TransactionID"].to_numpy(dtype=np.int64)
    dt_all = df_raw["TransactionDT"].to_numpy(dtype=np.int64)
    y_all = df_raw["isFraud"].to_numpy(dtype=np.int32)

    train_dt_min, train_dt_max = int(dt_all[:TRAIN_COUNT].min()), int(dt_all[:TRAIN_COUNT].max())
    val_dt_min, val_dt_max = int(dt_all[TRAIN_COUNT:].min()), int(dt_all[TRAIN_COUNT:].max())
    assert train_dt_max <= val_dt_min, "Temporal split violation!"
    boundary_ties = int(np.sum(dt_all[:TRAIN_COUNT] == val_dt_min))
    assert boundary_ties == 0, f"Found {boundary_ties} boundary ties!"

    cal_fit_dt_max = int(dt_all[CAL_FIT_COUNT - 1])
    cal_hold_dt_min = int(dt_all[CAL_FIT_COUNT])
    assert cal_fit_dt_max <= cal_hold_dt_min, "Internal calibration temporal split violation!"

    y_train = y_all[:TRAIN_COUNT]
    y_val = y_all[TRAIN_COUNT:]
    val_tx_ids = tx_ids_all[TRAIN_COUNT:]

    train_fraud = int(np.sum(y_train))
    val_fraud = int(np.sum(y_val))
    neg_pos_ratio = float((len(y_train) - train_fraud) / train_fraud)

    # Cross-check against Phase 4C validation_predictions.csv
    val_preds_match = False
    if os.path.exists(KAGGLE_PREDS_CSV):
        vp = pd.read_csv(KAGGLE_PREDS_CSV)
        val_preds_match = bool(len(vp) == VAL_COUNT and (vp["actual_isFraud"].to_numpy() == y_val).all())
        assert val_preds_match, "Mismatch vs validation_predictions.csv!"

    split_info = {
        "total_rows": len(df_raw),
        "train_rows": TRAIN_COUNT,
        "train_fraud_count": train_fraud,
        "train_fraud_rate_pct": round(train_fraud / TRAIN_COUNT * 100.0, 4),
        "train_neg_pos_ratio": round(neg_pos_ratio, 7),
        "train_dt_range": [train_dt_min, train_dt_max],
        "train_id_range": [int(tx_ids_all[0]), int(tx_ids_all[TRAIN_COUNT - 1])],
        "cal_fit_rows": CAL_FIT_COUNT,
        "cal_fit_dt_range": [int(dt_all[0]), cal_fit_dt_max],
        "cal_holdout_rows": CAL_HOLDOUT_COUNT,
        "cal_holdout_dt_range": [cal_hold_dt_min, train_dt_max],
        "cal_holdout_fraud_count": int(np.sum(y_train[CAL_FIT_COUNT:])),
        "val_rows": VAL_COUNT,
        "val_fraud_count": val_fraud,
        "val_fraud_rate_pct": round(val_fraud / VAL_COUNT * 100.0, 4),
        "val_dt_range": [val_dt_min, val_dt_max],
        "val_id_range": [int(val_tx_ids[0]), int(val_tx_ids[-1])],
        "strict_temporal_boundary_verified": True,
        "boundary_dt_ties": boundary_ties,
        "val_labels_match_phase4c_csv": val_preds_match,
    }
    print(f"  [+] Train: {TRAIN_COUNT:,} rows ({train_fraud:,} fraud, {split_info['train_fraud_rate_pct']}%) | neg/pos={neg_pos_ratio:.4f}")
    print(f"  [+] Val:   {VAL_COUNT:,} rows ({val_fraud:,} fraud, {split_info['val_fraud_rate_pct']}%) | IDs {val_tx_ids[0]}..{val_tx_ids[-1]}")
    print(f"  [+] Phase 4C label match verified: {val_preds_match}")

    # Set controlled scale_pos_weight strictly from training partition
    controlled_hp = dict(CONTROLLED_HP)
    controlled_hp["scale_pos_weight"] = round(neg_pos_ratio, 7)

    # 2. Extract FinGuard causal features (Configs A=23 and B=38)
    print("\n[2] Extracting FinGuard causal features (Config A: 23, Config B: 38) across 590,540 rows...")
    fg_cols = [
        "TransactionID", "TransactionDT", "TransactionAmt", "ProductCD",
        "card1", "card2", "card4", "card6", "addr1", "dist1",
        "C1", "C2", "C4", "D1", "D2", "DeviceType",
    ]
    df_fg = df_raw[fg_cols].copy()
    df_fg["customer_id"] = derive_finguard_customer_id(df_fg)
    # Pop stats computed STRICTLY from training partition
    pop_stats_train = _compute_pop_stats(df_fg.iloc[:TRAIN_COUNT])
    t0 = time.perf_counter()
    X_fg_all, cols_38 = build_finguard_causal_features(df_fg, pop_stats=pop_stats_train, return_feature_set="extended")
    fg_feat_sec = time.perf_counter() - t0
    cols_23 = list(CORE_23_FEATURES)
    print(f"  [+] Extracted 38 causal FinGuard features in {fg_feat_sec:.2f}s ({len(df_fg)/fg_feat_sec:,.0f} tx/s)")
    print(f"  [+] Unique customer profiles: {df_fg['customer_id'].nunique():,}")
    X_fg_train = X_fg_all.iloc[:TRAIN_COUNT].reset_index(drop=True)
    X_fg_val = X_fg_all.iloc[TRAIN_COUNT:].reset_index(drop=True)
    del df_fg, X_fg_all
    gc.collect()

    # 3. Run Config A (23), Config A legacy HP (23), Config B (38)
    results_models = {}
    val_probs_map = {}
    calibration_results = {}

    res_a, probs_a = train_and_eval_config(
        "Config A — Core 23 (Controlled HP)", cols_23,
        X_fg_train, y_train, X_fg_val, y_val, controlled_hp, "config_a_core23"
    )
    results_models["config_a_core23"] = res_a
    val_probs_map["config_a_core23"] = probs_a
    calibration_results["config_a_core23"] = run_temporal_calibration_study(
        "Config A — Core 23", cols_23,
        X_fg_train, y_train, X_fg_val, y_val, controlled_hp, "config_a_core23"
    )

    res_a_leg, probs_a_leg = train_and_eval_config(
        "Config A (Legacy HP) — Core 23 (Prod Config HP)", cols_23,
        X_fg_train, y_train, X_fg_val, y_val, LEGACY_A_HP, "config_a_core23_legacy_hp"
    )
    results_models["config_a_core23_legacy_hp"] = res_a_leg
    val_probs_map["config_a_core23_legacy_hp"] = probs_a_leg

    res_b, probs_b = train_and_eval_config(
        "Config B — Core 23 + 15 Extended Behavioural (38)", cols_38,
        X_fg_train, y_train, X_fg_val, y_val, controlled_hp, "config_b_extended38"
    )
    results_models["config_b_extended38"] = res_b
    val_probs_map["config_b_extended38"] = probs_b
    calibration_results["config_b_extended38"] = run_temporal_calibration_study(
        "Config B — Extended 38", cols_38,
        X_fg_train, y_train, X_fg_val, y_val, controlled_hp, "config_b_extended38"
    )

    # Free FinGuard matrices before allocating 397-col float32 matrix
    # (keep small 1k slice for untouched prod ref model re-scoring)
    X_fg_val_core23_ref = X_fg_val[cols_23].copy()
    del X_fg_train, X_fg_val
    gc.collect()

    # 4. Extract Kaggle 397 features (leakage-safe train-fit categorical encoding)
    print("\n[3] Extracting Kaggle IEEE-CIS features (Config C0: 392, Config C: 397, train-fit cat codes)...")
    t0 = time.perf_counter()
    X_kg_all, cols_392, cols_397, cat_diagnostics = extract_kaggle_features_leakage_safe(
        df_raw, train_cutoff_idx=TRAIN_COUNT
    )
    kg_feat_sec = time.perf_counter() - t0
    print(f"  [+] Extracted 397 features in {kg_feat_sec:.2f}s ({len(df_raw)/kg_feat_sec:,.0f} tx/s)")
    unseen_summary = {k: v["unseen_val_count"] for k, v in cat_diagnostics.items() if v["unseen_val_count"] > 0}
    print(f"  [+] Unseen validation categories (mapped to -1): {unseen_summary if unseen_summary else 'NONE'}")

    del df_raw
    gc.collect()

    X_kg_train = X_kg_all.iloc[:TRAIN_COUNT].reset_index(drop=True)
    X_kg_val = X_kg_all.iloc[TRAIN_COUNT:].reset_index(drop=True)
    del X_kg_all
    gc.collect()

    # Config C0 — 392 baseline (matched control isolating the 5 Kaggle behavioural features)
    res_c0, probs_c0 = train_and_eval_config(
        "Config C0 — IEEE-CIS Baseline 392 (Controlled HP)", cols_392,
        X_kg_train, y_train, X_kg_val, y_val, controlled_hp, "config_c0_baseline392"
    )
    results_models["config_c0_baseline392"] = res_c0
    val_probs_map["config_c0_baseline392"] = probs_c0
    calibration_results["config_c0_baseline392"] = run_temporal_calibration_study(
        "Config C0 — Baseline 392", cols_392,
        X_kg_train, y_train, X_kg_val, y_val, controlled_hp, "config_c0_baseline392"
    )

    # Config C — 397 behavioural
    res_c, probs_c = train_and_eval_config(
        "Config C — Full Kaggle Behavioural 397 (Controlled HP)", cols_397,
        X_kg_train, y_train, X_kg_val, y_val, controlled_hp, "config_c_behavioural397"
    )
    results_models["config_c_behavioural397"] = res_c
    val_probs_map["config_c_behavioural397"] = probs_c
    calibration_results["config_c_behavioural397"] = run_temporal_calibration_study(
        "Config C — Behavioural 397", cols_397,
        X_kg_train, y_train, X_kg_val, y_val, controlled_hp, "config_c_behavioural397"
    )

    # 5. Re-score untouched existing reference artifacts (NOT controlled peers!)
    print("\n[4] Re-scoring untouched existing reference artifacts for traceability (non-controlled)...")
    reference_models = {}

    b_prod23 = xgb.Booster()
    b_prod23.load_model(PROD_MODEL)
    p_prod23_raw = b_prod23.predict(xgb.DMatrix(X_fg_val_core23_ref, feature_names=cols_23)).astype(np.float64)
    reference_models["ref_prod_23_raw_1650train"] = {
        "note": "Untouched production model (trained on 1,650 synthetic rows, 100 trees, depth 4, scale_pos_weight=4.0). NOT controlled.",
        "raw_metrics": evaluate_probabilities(y_val, p_prod23_raw),
        "matched_alert_volume": matched_alert_volume_metrics(y_val, p_prod23_raw),
    }

    if os.path.exists(KAGGLE_BASELINE_MODEL):
        b_kg392 = xgb.Booster()
        b_kg392.load_model(KAGGLE_BASELINE_MODEL)
        p_kg392 = b_kg392.predict(xgb.DMatrix(X_kg_val[cols_392], feature_names=cols_392)).astype(np.float64)
        reference_models["ref_kaggle_392_val_early_stop"] = {
            "note": "Untouched Kaggle artifact (686 trees, best_iter=645, lr=0.30, early-stopped on validation PR-AUC). NOT leak-free controlled.",
            "raw_metrics": evaluate_probabilities(y_val, p_kg392),
            "matched_alert_volume": matched_alert_volume_metrics(y_val, p_kg392),
        }

    if os.path.exists(KAGGLE_BEHAVIOURAL_MODEL):
        b_kg397 = xgb.Booster()
        b_kg397.load_model(KAGGLE_BEHAVIOURAL_MODEL)
        p_kg397 = b_kg397.predict(xgb.DMatrix(X_kg_val[cols_397], feature_names=cols_397)).astype(np.float64)
        reference_models["ref_kaggle_397_val_early_stop"] = {
            "note": "Untouched Phase 3/4C artifact (700 trees, best_iter=699, lr=0.30, early-stopped on validation PR-AUC). NOT leak-free controlled.",
            "raw_metrics": evaluate_probabilities(y_val, p_kg397),
            "matched_alert_volume": matched_alert_volume_metrics(y_val, p_kg397),
        }

    del X_fg_val_core23_ref, X_kg_train, X_kg_val
    gc.collect()

    # 6. Paired stratified bootstrap deltas on locked 118,108 validation set
    print("\n[5] Computing paired stratified bootstrap 95% CIs (400 replicates)...")
    bootstrap_deltas = {
        "B38_minus_A23": paired_bootstrap_deltas(y_val, probs_a, probs_b, n_boot=400, seed=42),
        "C397_minus_C0_392": paired_bootstrap_deltas(y_val, probs_c0, probs_c, n_boot=400, seed=42),
        "C397_minus_B38": paired_bootstrap_deltas(y_val, probs_b, probs_c, n_boot=400, seed=42),
        "C397_minus_A23": paired_bootstrap_deltas(y_val, probs_a, probs_c, n_boot=400, seed=42),
        "A23_controlled_minus_legacy_hp": paired_bootstrap_deltas(y_val, probs_a_leg, probs_a, n_boot=400, seed=42),
    }
    for k, d in bootstrap_deltas.items():
        print(
            f"  [+] {k:<32} dROC={d['roc_auc_delta_mean']:+.5f} {d['roc_auc_delta_ci95']} | "
            f"dPR={d['pr_auc_delta_mean']:+.5f} {d['pr_auc_delta_ci95']}"
        )

    # 7. Verify production artifact checksums AFTER run
    prod_hashes_after = {
        "finguard_xgb.json": sha256_file(PROD_MODEL),
        "finguard_calibrator.joblib": sha256_file(PROD_CALIBRATOR),
    }
    assert prod_hashes_before == prod_hashes_after, "CRITICAL: Production artifact checksum changed!"

    total_sec = time.perf_counter() - t_start

    # 8. Persist structured JSON & CSV outputs
    feature_lists_payload = {
        "config_a_core23": cols_23,
        "config_b_extended38_added": [c for c in cols_38 if c not in cols_23],
        "config_b_extended38": cols_38,
        "config_c0_baseline392": cols_392,
        "config_c_behavioural397_added": [c for c in cols_397 if c not in cols_392],
        "config_c_behavioural397": cols_397,
        "categorical_encoding_diagnostics": cat_diagnostics,
    }
    with open(os.path.join(OUT_DIR, "phase8b_feature_lists.json"), "w") as f:
        json.dump(feature_lists_payload, f, indent=2)

    with open(os.path.join(OUT_DIR, "phase8b_bootstrap_deltas.json"), "w") as f:
        json.dump(bootstrap_deltas, f, indent=2)

    matched_payload = {
        k: {
            "matched_alert_volume": v["matched_alert_volume"],
            "matched_recall_diagnostic": v["matched_recall_diagnostic"],
        }
        for k, v in results_models.items()
    }
    with open(os.path.join(OUT_DIR, "phase8b_matched_operating_points.json"), "w") as f:
        json.dump(matched_payload, f, indent=2)

    full_metrics = {
        "experiment": "FinGuard Phase 8B — Controlled Feature Ablation and Fair Model Evaluation",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "total_runtime_sec": round(total_sec, 2),
        "feature_extraction_sec": {
            "finguard_38_causal": round(fg_feat_sec, 2),
            "kaggle_397_leakfree": round(kg_feat_sec, 2),
        },
        "split": split_info,
        "controlled_models": results_models,
        "temporal_calibration_study": calibration_results,
        "bootstrap_deltas": bootstrap_deltas,
        "reference_non_controlled_models": reference_models,
        "safety_verification": {
            "production_artifacts_unchanged": True,
            "sha256_before": prod_hashes_before,
            "sha256_after": prod_hashes_after,
            "mongodb_writes": 0,
            "production_routes_modified": False,
        },
    }
    with open(os.path.join(OUT_DIR, "phase8b_metrics.json"), "w") as f:
        json.dump(full_metrics, f, indent=2)

    # Flat CSV summary of controlled + reference models
    csv_rows = []
    for key, m in results_models.items():
        rm = m["raw_metrics"]
        t50 = rm["threshold_0_50"]
        t75 = rm["threshold_0_75"]
        lat = m["latency"]
        csv_rows.append({
            "model_key": key,
            "type": "controlled_full472k",
            "features": m["feature_count"],
            "train_rows": m["train_rows"],
            "val_rows": m["val_rows"],
            "n_estimators": m["hyperparameters"]["n_estimators"],
            "max_depth": m["hyperparameters"]["max_depth"],
            "learning_rate": m["hyperparameters"]["learning_rate"],
            "scale_pos_weight": m["hyperparameters"]["scale_pos_weight"],
            "roc_auc": rm["roc_auc"],
            "pr_auc": rm["pr_auc"],
            "brier_raw": rm["brier_score"],
            "ece_raw": rm["ece_10bin"],
            "log_loss_raw": rm["log_loss"],
            "prec_050": t50["precision"],
            "rec_050": t50["recall"],
            "f1_050": t50["f1_score"],
            "fp_050": t50["false_positives"],
            "fpr_050": t50["false_positive_rate"],
            "prec_075": t75["precision"],
            "rec_075": t75["recall"],
            "f1_075": t75["f1_score"],
            "fp_075": t75["false_positives"],
            "fpr_075": t75["false_positive_rate"],
            "infer_tx_sec_1k": lat["infer_throughput_tx_sec_1k_batch"],
            "shap_ms_per_tx": lat["shap_ms_per_tx"],
            "train_sec": m["train_time_sec"],
        })
    for key, m in reference_models.items():
        rm = m["raw_metrics"]
        t50 = rm["threshold_0_50"]
        t75 = rm["threshold_0_75"]
        csv_rows.append({
            "model_key": key,
            "type": "reference_non_controlled",
            "features": "",
            "train_rows": "",
            "val_rows": VAL_COUNT,
            "n_estimators": "",
            "max_depth": "",
            "learning_rate": "",
            "scale_pos_weight": "",
            "roc_auc": rm["roc_auc"],
            "pr_auc": rm["pr_auc"],
            "brier_raw": rm["brier_score"],
            "ece_raw": rm["ece_10bin"],
            "log_loss_raw": rm["log_loss"],
            "prec_050": t50["precision"],
            "rec_050": t50["recall"],
            "f1_050": t50["f1_score"],
            "fp_050": t50["false_positives"],
            "fpr_050": t50["false_positive_rate"],
            "prec_075": t75["precision"],
            "rec_075": t75["recall"],
            "f1_075": t75["f1_score"],
            "fp_075": t75["false_positives"],
            "fpr_075": t75["false_positive_rate"],
            "infer_tx_sec_1k": "",
            "shap_ms_per_tx": "",
            "train_sec": "",
        })
    pd.DataFrame(csv_rows).to_csv(os.path.join(OUT_DIR, "phase8b_metrics.csv"), index=False)

    # Calibration CSV
    cal_rows = []
    for key, c in calibration_results.items():
        for variant in ["raw", "platt_sigmoid_on_logit", "isotonic"]:
            vm = c[variant]
            cal_rows.append({
                "model_key": key,
                "calibration_method": variant,
                "fit_rows": c["fit_rows"],
                "cal_rows": c["cal_rows"],
                "roc_auc": vm["roc_auc"],
                "pr_auc": vm["pr_auc"],
                "brier_score": vm["brier_score"],
                "ece_10bin": vm["ece_10bin"],
                "log_loss": vm["log_loss"],
                "prec_050": vm["threshold_0_50"]["precision"],
                "rec_050": vm["threshold_0_50"]["recall"],
                "fp_050": vm["threshold_0_50"]["false_positives"],
                "prec_075": vm["threshold_0_75"]["precision"],
                "rec_075": vm["threshold_0_75"]["recall"],
                "fp_075": vm["threshold_0_75"]["false_positives"],
            })
    pd.DataFrame(cal_rows).to_csv(os.path.join(OUT_DIR, "phase8b_calibration_metrics.csv"), index=False)

    print(f"\n[DONE] Phase 8B completed in {total_sec:.2f}s. Artifacts saved under {OUT_DIR}")


if __name__ == "__main__":
    main()
