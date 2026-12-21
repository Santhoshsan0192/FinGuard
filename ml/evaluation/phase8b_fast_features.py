"""
FinGuard Phase 8B — Fast, Exact, Leakage-Safe Feature Engineering Utilities

Provides:
1. build_finguard_causal_features():
   Exact mathematical equivalent of ml/features.py:engineer_features_leakage_safe()
   using O(1)-amortized rolling deques and plain Python dicts so the full 590,540-row
   IEEE-CIS dataset runs in seconds while preserving 100% parity with CORE_23_FEATURES
   and EXTENDED_FEATURES (38 features).
   Parity is verified directly by ml/tests/test_phase8b_ablation.py.

2. extract_kaggle_features_leakage_safe():
   Leakage-safe version of ml/kaggle_prototype/kaggle_feature_pipeline.py that fits
   categorical code vocabularies strictly on the training partition and maps unseen
   validation categories to -1 (preserving exact 392- and 397-feature orderings,
   card_key construction, causal prior_card_count / prior_amount_mean / amount_deviation,
   cyclical diurnal time_sin / time_cos, and inf -> np.nan handling).
"""

from collections import deque, Counter
import os
import sys
import json
import numpy as np
import pandas as pd

EVAL_DIR = os.path.dirname(__file__)
ML_DIR = os.path.abspath(os.path.join(EVAL_DIR, ".."))
if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)

from features import (
    CORE_23_FEATURES,
    EXTENDED_FEATURES,
    PRODUCT_CD_MAP,
    CARD4_MAP,
    CARD6_MAP,
    DEVICE_TYPE_MAP,
)

KAGGLE_DIR = os.path.join(ML_DIR, "kaggle_prototype")
FEATURE_COLUMNS_FILE = os.path.join(KAGGLE_DIR, "feature_columns.json")

KAGGLE_CATEGORICAL_COLS = [
    "ProductCD", "card4", "card6", "P_emaildomain", "R_emaildomain",
    "M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9"
]


def load_kaggle_feature_columns():
    """Returns dict with 'baseline' (392) and 'behavioural' (397) feature lists."""
    with open(FEATURE_COLUMNS_FILE, "r") as f:
        return json.load(f)


def derive_finguard_customer_id(df):
    """
    Canonical FinGuard IEEE-CIS customer identifier matching
    ml/evaluation/shadow_evaluation_harness.py lines 234-240.
    """
    return (
        df["card1"].astype(str) + "_" +
        df["card2"].fillna(0).astype(int).astype(str) + "_" +
        df["card4"].fillna("unknown").astype(str) + "_" +
        df["card6"].fillna("unknown").astype(str) + "_" +
        df["addr1"].fillna(0).astype(int).astype(str)
    )


def _compute_pop_stats(ref_df):
    mean_amt = float(ref_df["TransactionAmt"].mean()) if "TransactionAmt" in ref_df.columns else 135.0
    std_amt = (
        float(ref_df["TransactionAmt"].std())
        if "TransactionAmt" in ref_df.columns and len(ref_df) > 1
        else 100.0
    )
    if np.isnan(std_amt) or std_amt == 0:
        std_amt = mean_amt * 0.5
    median_amt = float(ref_df["TransactionAmt"].median()) if "TransactionAmt" in ref_df.columns else 68.0
    return {
        "mean_amt": mean_amt,
        "std_amt": std_amt,
        "median_amt": median_amt,
        "min_hour": 8,
        "max_hour": 22,
        "primary_device": "desktop",
        "primary_card": "visa",
    }


def build_finguard_causal_features(df, pop_stats, return_feature_set="extended"):
    """
    Strictly causal sequential feature extraction across a chronologically ordered
    DataFrame (sorted by (TransactionDT, TransactionID)).

    Produces exact numerical parity with ml/features.py:engineer_features_leakage_safe()
    for both CORE_23_FEATURES and EXTENDED_FEATURES (38 features).

    NOTE: Caller MUST pass pop_stats computed strictly from the training partition
    (never from validation).
    """
    n = len(df)
    if n == 0:
        raise ValueError("Input DataFrame is empty.")

    # Verify/establish strict chronological order for causal processing
    dt_vals = df["TransactionDT"].to_numpy(dtype=np.int64)
    tx_ids = df["TransactionID"].to_numpy(dtype=np.int64)

    order = np.lexsort((tx_ids, dt_vals))
    is_already_sorted = bool((order == np.arange(n)).all())
    if not is_already_sorted:
        df_proc = df.iloc[order].reset_index(drop=True)
        dt_vals = df_proc["TransactionDT"].to_numpy(dtype=np.int64)
        tx_ids = df_proc["TransactionID"].to_numpy(dtype=np.int64)
    else:
        df_proc = df

    amt_vals = df_proc["TransactionAmt"].to_numpy(dtype=np.float64)
    hour_vals = ((dt_vals // 3600) % 24).astype(np.int32)
    dow_vals = ((dt_vals // 86400) % 7).astype(np.int32)

    # Numeric raw columns (filled to 0.0 matching engineer_features_leakage_safe line 310)
    c1_vals = df_proc["C1"].fillna(0.0).to_numpy(dtype=np.float64)
    c2_vals = df_proc["C2"].fillna(0.0).to_numpy(dtype=np.float64)
    c4_vals = df_proc["C4"].fillna(0.0).to_numpy(dtype=np.float64)
    d1_vals = df_proc["D1"].fillna(0.0).to_numpy(dtype=np.float64)
    d2_vals = df_proc["D2"].fillna(0.0).to_numpy(dtype=np.float64)
    dist1_raw = df_proc["dist1"].to_numpy(dtype=np.float64)
    dist1_filled = np.where(np.isnan(dist1_raw), 0.0, dist1_raw)

    # Deterministic categorical encodings matching ml/features.py lines 60-67
    prod_enc = (
        df_proc["ProductCD"].astype(str).str.strip()
        .map(PRODUCT_CD_MAP).fillna(-1).to_numpy(dtype=np.int32)
    )
    card4_str_raw = df_proc["card4"].astype(object).tolist()
    card4_enc = (
        df_proc["card4"].astype(str).str.strip().str.lower()
        .map(CARD4_MAP).fillna(-1).to_numpy(dtype=np.int32)
    )
    card6_enc = (
        df_proc["card6"].astype(str).str.strip().str.lower()
        .map(CARD6_MAP).fillna(-1).to_numpy(dtype=np.int32)
    )
    if "DeviceType" in df_proc.columns:
        dev_str_raw = df_proc["DeviceType"].astype(object).tolist()
        dev_enc = (
            df_proc["DeviceType"].astype(str).str.strip().str.lower()
            .map(DEVICE_TYPE_MAP).fillna(-1).to_numpy(dtype=np.int32)
        )
    else:
        dev_str_raw = ["unknown"] * n
        dev_enc = np.full(n, -1, dtype=np.int32)

    cids = df_proc["customer_id"].astype(str).tolist()

    # Pre-allocate output arrays (float64 for exact parity before XGBoost float32 cast)
    baseline_avg_amt = np.empty(n, dtype=np.float64)
    amt_to_baseline_ratio = np.empty(n, dtype=np.float64)
    amt_zscore = np.empty(n, dtype=np.float64)
    velocity_hours_since_last_tx = np.empty(n, dtype=np.float64)
    velocity_rapid_tx_flag = np.empty(n, dtype=np.float64)
    is_off_hours = np.empty(n, dtype=np.float64)
    tx_freq_24h = np.empty(n, dtype=np.float64)
    amt_sum_24h = np.empty(n, dtype=np.float64)
    spend_24h_to_baseline_ratio = np.empty(n, dtype=np.float64)
    device_anomaly_flag = np.empty(n, dtype=np.float64)

    transactions_1h = np.empty(n, dtype=np.float64)
    transactions_6h = np.empty(n, dtype=np.float64)
    amount_1h = np.empty(n, dtype=np.float64)
    amount_6h = np.empty(n, dtype=np.float64)
    time_since_last_transaction = np.empty(n, dtype=np.float64)
    device_change_count = np.empty(n, dtype=np.float64)
    new_device_flag = np.empty(n, dtype=np.float64)
    new_card_flag = np.empty(n, dtype=np.float64)
    location_change_flag = np.empty(n, dtype=np.float64)
    night_transaction_flag = np.empty(n, dtype=np.float64)
    weekend_transaction_flag = np.empty(n, dtype=np.float64)
    customer_transaction_count = np.empty(n, dtype=np.float64)
    cold_start_customer_flag = np.empty(n, dtype=np.float64)

    pop_mean = float(pop_stats["mean_amt"])
    pop_std = float(pop_stats["std_amt"])
    pop_min_h = int(pop_stats["min_hour"])
    pop_max_h = int(pop_stats["max_hour"])

    # Per-customer causal state dict
    # Each entry: [count, sum_amt, sum_amt_sq, last_dt, last_dist, last_dev,
    #              dev_change_cnt, dev_counter, card_counter, hour_counts(24-list),
    #              q1h, sum1h, q6h, sum6h, q24h, sum24h]
    state_map = {}

    for i in range(n):
        cid = cids[i]
        curr_amt = float(amt_vals[i])
        curr_dt = int(dt_vals[i])
        curr_hour = int(hour_vals[i])
        curr_dow = int(dow_vals[i])
        curr_dist = float(dist1_filled[i])

        d_raw = dev_str_raw[i]
        curr_dev = "nan" if (d_raw is None or (isinstance(d_raw, float) and np.isnan(d_raw))) else str(d_raw)
        c_raw = card4_str_raw[i]
        curr_card = "nan" if (c_raw is None or (isinstance(c_raw, float) and np.isnan(c_raw))) else str(c_raw)

        st = state_map.get(cid)
        if st is None:
            # Cold start (0 prior transactions)
            cold_start = 1
            cust_tx_count = 0
            base_avg = pop_mean
            base_std = pop_std
            min_hour = pop_min_h
            max_hour = pop_max_h
            dev_anomaly = 0
            new_dev = 1
            new_card = 1
            dev_change_cnt = 0
            vel_hours = 999.0
            vel_rapid = 0
            loc_change = 0

            tx_f1 = 1
            amt_s1 = round(curr_amt, 2)
            tx_f6 = 1
            amt_s6 = round(curr_amt, 2)
            tx_f24 = 1
            amt_s24 = round(curr_amt, 2)

            hour_counts = [0] * 24
            hour_counts[curr_hour] = 1
            dev_counter = Counter()
            if curr_dev not in ("unknown", "nan"):
                dev_counter[curr_dev] = 1
            card_counter = Counter()
            if curr_card not in ("unknown", "nan"):
                card_counter[curr_card] = 1

            state_map[cid] = [
                1, curr_amt, curr_amt * curr_amt, curr_dt, curr_dist, curr_dev,
                0, dev_counter, card_counter, hour_counts,
                deque([(curr_dt, curr_amt)]), curr_amt,
                deque([(curr_dt, curr_amt)]), curr_amt,
                deque([(curr_dt, curr_amt)]), curr_amt,
            ]
        else:
            (
                cnt, sum_amt, sum_sq, last_dt, last_dist, last_dev,
                dev_change_cnt, dev_counter, card_counter, hour_counts,
                q1h, sum1h, q6h, sum6h, q24h, sum24h
            ) = st

            cold_start = 0
            cust_tx_count = cnt
            base_avg = sum_amt / cnt
            if cnt > 1:
                var = (sum_sq / cnt) - (base_avg * base_avg)
                base_std = float(np.sqrt(max(0.0, var)))
            else:
                base_std = base_avg * 0.2
            if base_std == 0.0:
                base_std = 1.0

            # Exact linear-interpolated np.percentile(hist_hours, 10 / 90) from 24-bin histogram
            if cnt == 1:
                # Single element: both percentiles equal that element
                for h_idx in range(24):
                    if hour_counts[h_idx]:
                        min_hour = h_idx
                        max_hour = h_idx
                        break
            else:
                def _pct_from_hist(q):
                    pos = (cnt - 1) * q
                    lo = int(pos)
                    hi = lo + 1 if pos > lo else lo
                    frac = pos - lo
                    cum = 0
                    val_lo = 0
                    val_hi = 0
                    found_lo = False
                    for h_idx in range(24):
                        c_h = hour_counts[h_idx]
                        if c_h == 0:
                            continue
                        nxt = cum + c_h
                        if not found_lo and nxt > lo:
                            val_lo = h_idx
                            found_lo = True
                        if nxt > hi:
                            val_hi = h_idx
                            break
                        cum = nxt
                    return int(val_lo + frac * (val_hi - val_lo))

                min_hour = _pct_from_hist(0.10)
                max_hour = _pct_from_hist(0.90)

            # Primary device & card (matches ml/features.py max(set(...), key=count))
            if dev_counter:
                primary_dev = dev_counter.most_common(1)[0][0]
            else:
                primary_dev = "unknown"

            dev_anomaly = 1 if (primary_dev != "unknown" and curr_dev != primary_dev) else 0
            new_dev = 1 if (curr_dev not in ("unknown", "nan") and curr_dev not in dev_counter) else 0
            new_card = 1 if (curr_card not in ("unknown", "nan") and curr_card not in card_counter) else 0

            vel_hours = round((curr_dt - last_dt) / 3600.0, 2)
            vel_rapid = 1 if vel_hours < 0.25 else 0
            loc_change = 1 if abs(curr_dist - last_dist) > 100.0 else 0

            # Causal rolling windows BEFORE appending current tx
            cutoff_1h = curr_dt - 3600
            while q1h and q1h[0][0] < cutoff_1h:
                _, old_a = q1h.popleft()
                sum1h -= old_a
            tx_f1 = len(q1h) + 1
            amt_s1 = round(sum1h + curr_amt, 2)

            cutoff_6h = curr_dt - 21600
            while q6h and q6h[0][0] < cutoff_6h:
                _, old_a = q6h.popleft()
                sum6h -= old_a
            tx_f6 = len(q6h) + 1
            amt_s6 = round(sum6h + curr_amt, 2)

            cutoff_24h = curr_dt - 86400
            while q24h and q24h[0][0] < cutoff_24h:
                _, old_a = q24h.popleft()
                sum24h -= old_a
            tx_f24 = len(q24h) + 1
            amt_s24 = round(sum24h + curr_amt, 2)

            # Advance customer state causally
            st[0] = cnt + 1
            st[1] = sum_amt + curr_amt
            st[2] = sum_sq + curr_amt * curr_amt
            st[3] = curr_dt
            st[4] = curr_dist
            if curr_dev != last_dev:
                st[6] = dev_change_cnt + 1
            st[5] = curr_dev
            if curr_dev not in ("unknown", "nan"):
                dev_counter[curr_dev] += 1
            if curr_card not in ("unknown", "nan"):
                card_counter[curr_card] += 1
            hour_counts[curr_hour] += 1
            q1h.append((curr_dt, curr_amt))
            st[11] = sum1h + curr_amt
            q6h.append((curr_dt, curr_amt))
            st[13] = sum6h + curr_amt
            q24h.append((curr_dt, curr_amt))
            st[15] = sum24h + curr_amt

        # Store features matching exact rounding in ml/features.py lines 208-263
        baseline_avg_amt[i] = round(base_avg, 2)
        amt_to_baseline_ratio[i] = round(curr_amt / (base_avg + 1e-5), 4)
        amt_zscore[i] = round((curr_amt - base_avg) / (base_std + 1.0), 4)
        velocity_hours_since_last_tx[i] = vel_hours
        velocity_rapid_tx_flag[i] = vel_rapid
        is_off_hours[i] = 1 if (curr_hour < min_hour or curr_hour > max_hour or curr_hour in (1, 2, 3, 4)) else 0
        tx_freq_24h[i] = tx_f24
        amt_sum_24h[i] = amt_s24
        spend_24h_to_baseline_ratio[i] = round(amt_s24 / (base_avg + 1e-5), 2)
        device_anomaly_flag[i] = dev_anomaly

        transactions_1h[i] = tx_f1
        transactions_6h[i] = tx_f6
        amount_1h[i] = amt_s1
        amount_6h[i] = amt_s6
        time_since_last_transaction[i] = round(vel_hours * 3600.0, 2)
        device_change_count[i] = dev_change_cnt
        new_device_flag[i] = new_dev
        new_card_flag[i] = new_card
        location_change_flag[i] = loc_change
        night_transaction_flag[i] = 1 if curr_hour in (0, 1, 2, 3, 4, 5) else 0
        weekend_transaction_flag[i] = 1 if curr_dow in (5, 6) else 0
        customer_transaction_count[i] = cust_tx_count
        cold_start_customer_flag[i] = cold_start

    data = {
        "TransactionAmt": amt_vals,
        "amt_to_baseline_ratio": amt_to_baseline_ratio,
        "amt_zscore": amt_zscore,
        "velocity_hours_since_last_tx": velocity_hours_since_last_tx,
        "velocity_rapid_tx_flag": velocity_rapid_tx_flag,
        "is_off_hours": is_off_hours,
        "tx_freq_24h": tx_freq_24h,
        "amt_sum_24h": amt_sum_24h,
        "spend_24h_to_baseline_ratio": spend_24h_to_baseline_ratio,
        "device_anomaly_flag": device_anomaly_flag,
        "hour_of_day": hour_vals.astype(np.float64),
        "day_of_week": dow_vals.astype(np.float64),
        "baseline_avg_amt": baseline_avg_amt,
        "C1": c1_vals,
        "C2": c2_vals,
        "C4": c4_vals,
        "D1": d1_vals,
        "D2": d2_vals,
        "dist1": dist1_filled,
        "ProductCD_enc": prod_enc.astype(np.float64),
        "card4_enc": card4_enc.astype(np.float64),
        "card6_enc": card6_enc.astype(np.float64),
        "DeviceType_enc": dev_enc.astype(np.float64),
        "transactions_1h": transactions_1h,
        "transactions_6h": transactions_6h,
        "transactions_24h": tx_freq_24h,
        "amount_1h": amount_1h,
        "amount_6h": amount_6h,
        "amount_24h": amt_sum_24h,
        "time_since_last_transaction": time_since_last_transaction,
        "device_change_count": device_change_count,
        "new_device_flag": new_device_flag,
        "new_card_flag": new_card_flag,
        "location_change_flag": location_change_flag,
        "night_transaction_flag": night_transaction_flag,
        "weekend_transaction_flag": weekend_transaction_flag,
        "customer_transaction_count": customer_transaction_count,
        "cold_start_customer_flag": cold_start_customer_flag,
    }

    feature_cols = EXTENDED_FEATURES if return_feature_set == "extended" else CORE_23_FEATURES
    df_out = pd.DataFrame({c: data[c] for c in feature_cols})

    if not is_already_sorted:
        inv_order = np.argsort(order)
        df_out = df_out.iloc[inv_order].reset_index(drop=True)

    return df_out, feature_cols


def construct_kaggle_card_key(df):
    """Exact string composite card key matching ml/kaggle_prototype/kaggle_feature_pipeline.py."""
    return (
        df["card1"].fillna("nan").astype(str) + "_" +
        df["card2"].fillna("nan").astype(str) + "_" +
        df["card3"].fillna("nan").astype(str) + "_" +
        df["card4"].fillna("nan").astype(str) + "_" +
        df["card5"].fillna("nan").astype(str) + "_" +
        df["card6"].fillna("nan").astype(str)
    )


def extract_kaggle_features_leakage_safe(df_full, train_cutoff_idx):
    """
    Leakage-safe extraction of the exact 397 Kaggle behavioural features (and 392 baseline subset):
    - Sorts strictly by (TransactionDT, TransactionID)
    - Constructs causal prior_card_count, prior_amount_mean, amount_deviation
    - Computes cyclical time_sin, time_cos
    - Fits categorical code vocabularies STRICTLY on df_full.iloc[:train_cutoff_idx]
      (mapping unseen categories in validation to -1 so validation category strings
       cannot shift integer codes in training or validation)
    - Replaces inf/-inf with np.nan
    - Returns float32 DataFrame ordered strictly to feature_columns.json['behavioural'],
      plus diagnostics dict on unseen categories in validation.
    """
    fc = load_kaggle_feature_columns()
    cols_392 = fc["baseline"]
    cols_397 = fc["behavioural"]

    df = df_full.copy()
    sort_cols = ["TransactionDT"]
    if "TransactionID" in df.columns:
        sort_cols.append("TransactionID")
    df = df.sort_values(by=sort_cols).reset_index(drop=True)

    # Check categorical vocab leakage difference vs global cat.codes
    cat_diagnostics = {}
    for col in KAGGLE_CATEGORICAL_COLS:
        if col in df.columns:
            train_series = df[col].iloc[:train_cutoff_idx]
            val_series = df[col].iloc[train_cutoff_idx:]
            # Match pandas sorted unique non-null categories (same order as .astype('category').cat.codes)
            train_cats = sorted(train_series.dropna().unique().tolist())
            val_cats = set(val_series.dropna().unique().tolist())
            unseen = sorted(list(val_cats - set(train_cats)))
            cat_map = {v: i for i, v in enumerate(train_cats)}
            # Missing values -> -1 (matching pandas .cat.codes convention)
            df[col] = df[col].map(cat_map).fillna(-1).astype(np.int32)
            cat_diagnostics[col] = {
                "train_unique_categories": len(train_cats),
                "unseen_val_categories": unseen,
                "unseen_val_count": len(unseen),
            }

    # Causal behavioural features
    card_key = construct_kaggle_card_key(df)
    prior_count = df.groupby(card_key, sort=False).cumcount()
    cum_amt = df.groupby(card_key, sort=False)["TransactionAmt"].cumsum() - df["TransactionAmt"]
    prior_amount_mean = cum_amt / prior_count.replace(0, np.nan)
    amount_deviation = (df["TransactionAmt"] - prior_amount_mean) / np.abs(prior_amount_mean)

    time_norm = (df["TransactionDT"] % 86400) / 86400.0
    time_sin = np.sin(2.0 * np.pi * time_norm)
    time_cos = np.cos(2.0 * np.pi * time_norm)

    extra = pd.DataFrame({
        "prior_card_count": prior_count.to_numpy(dtype=np.float32),
        "prior_amount_mean": prior_amount_mean.to_numpy(dtype=np.float32),
        "amount_deviation": amount_deviation.to_numpy(dtype=np.float32),
        "time_sin": time_sin.to_numpy(dtype=np.float32),
        "time_cos": time_cos.to_numpy(dtype=np.float32),
    }, index=df.index)

    base_mat = df[cols_392].apply(pd.to_numeric, errors="coerce").astype(np.float32)
    X_397 = pd.concat([base_mat, extra], axis=1)[cols_397]
    X_397 = X_397.replace([np.inf, -np.inf], np.nan)

    return X_397, cols_392, cols_397, cat_diagnostics
