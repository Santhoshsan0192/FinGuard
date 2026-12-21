"""
FinGuard Phase 8B — Unit Tests for Controlled Ablation Feature Pipeline,
Numerical Parity, Leakage Boundaries, Feature Ordering, and ID Alignment.
"""

import os
import sys
import unittest
from typing import Any
import numpy as np
import pandas as pd

TEST_DIR = os.path.dirname(__file__)
ML_DIR = os.path.abspath(os.path.join(TEST_DIR, ".."))
EVAL_DIR = os.path.join(ML_DIR, "evaluation")
if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)
if EVAL_DIR not in sys.path:
    sys.path.insert(0, EVAL_DIR)

from features import engineer_features_leakage_safe, CORE_23_FEATURES, EXTENDED_FEATURES
from evaluation.phase8b_fast_features import (
    build_finguard_causal_features,
    extract_kaggle_features_leakage_safe,
    load_kaggle_feature_columns,
    _compute_pop_stats,
)


def _make_sample_finguard_df():
    return pd.DataFrame([
        {
            "TransactionID": 1001, "TransactionDT": 100000, "TransactionAmt": 50.0,
            "ProductCD": "W", "card1": 1111, "card2": 200.0, "card4": "visa", "card6": "debit",
            "addr1": 300.0, "dist1": 10.0, "C1": 1.0, "C2": 1.0, "C4": 0.0, "D1": 5.0, "D2": 2.0,
            "DeviceType": "desktop", "customer_id": "CUST_A", "isFraud": 0,
        },
        {
            "TransactionID": 1002, "TransactionDT": 101800, "TransactionAmt": 75.0,
            "ProductCD": "H", "card1": 1111, "card2": 200.0, "card4": "visa", "card6": "debit",
            "addr1": 300.0, "dist1": np.nan, "C1": 2.0, "C2": 1.0, "C4": 1.0, "D1": 6.0, "D2": np.nan,
            "DeviceType": "desktop", "customer_id": "CUST_A", "isFraud": 0,
        },
        {
            "TransactionID": 1003, "TransactionDT": 103600, "TransactionAmt": 200.0,
            "ProductCD": "C", "card1": 2222, "card2": 300.0, "card4": "mastercard", "card6": "credit",
            "addr1": 400.0, "dist1": 50.0, "C1": 3.0, "C2": 2.0, "C4": 0.0, "D1": 0.0, "D2": 0.0,
            "DeviceType": np.nan, "customer_id": "CUST_B", "isFraud": 1,
        },
        {
            "TransactionID": 1004, "TransactionDT": 110000, "TransactionAmt": 120.0,
            "ProductCD": "W", "card1": 1111, "card2": 200.0, "card4": "mastercard", "card6": "debit",
            "addr1": 300.0, "dist1": 250.0, "C1": 4.0, "C2": 3.0, "C4": 0.0, "D1": 10.0, "D2": 8.0,
            "DeviceType": "mobile", "customer_id": "CUST_A", "isFraud": 0,
        },
        {
            "TransactionID": 1005, "TransactionDT": 190000, "TransactionAmt": 60.0,
            "ProductCD": "W", "card1": 1111, "card2": 200.0, "card4": "visa", "card6": "debit",
            "addr1": 300.0, "dist1": 260.0, "C1": 5.0, "C2": 3.0, "C4": 0.0, "D1": 12.0, "D2": 9.0,
            "DeviceType": "desktop", "customer_id": "CUST_A", "isFraud": 0,
        },
        {
            "TransactionID": 1006, "TransactionDT": 200000, "TransactionAmt": 15.0,
            "ProductCD": "S", "card1": 2222, "card2": 300.0, "card4": "mastercard", "card6": "credit",
            "addr1": 400.0, "dist1": 60.0, "C1": 1.0, "C2": 1.0, "C4": 0.0, "D1": 1.0, "D2": 1.0,
            "DeviceType": "mobile", "customer_id": "CUST_B", "isFraud": 0,
        },
        {
            "TransactionID": 1007, "TransactionDT": 200000, "TransactionAmt": 99.0,
            "ProductCD": "W", "card1": 1111, "card2": 200.0, "card4": "visa", "card6": "debit",
            "addr1": 300.0, "dist1": 265.0, "C1": 6.0, "C2": 4.0, "C4": 0.0, "D1": 15.0, "D2": 10.0,
            "DeviceType": np.nan, "customer_id": "CUST_A", "isFraud": 1,
        },
    ])


def _make_sample_kaggle_df():
    fc = load_kaggle_feature_columns()
    cols_392 = fc["baseline"]
    n = 8
    rng = np.random.RandomState(42)
    data: dict[str, Any] = {c: rng.rand(n) for c in cols_392}
    data["TransactionID"] = np.arange(5001, 5001 + n)
    data["TransactionDT"] = np.array([100, 200, 300, 400, 500, 600, 700, 800])
    data["TransactionAmt"] = np.array([10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
    data["ProductCD"] = ["W", "H", "W", "C", "W", "R", "S", "H"]
    data["card1"] = [100, 100, 200, 100, 100, 200, 100, 300]
    data["card2"] = [10.0, 10.0, 20.0, 10.0, 10.0, 20.0, np.nan, 30.0]
    data["card3"] = [150.0] * n
    data["card4"] = ["visa", "visa", "mastercard", "visa", "visa", "mastercard", "visa", "discover"]
    data["card5"] = [226.0] * n
    data["card6"] = ["debit", "debit", "credit", "debit", "debit", "credit", "debit", "credit"]
    data["P_emaildomain"] = ["gmail.com", "yahoo.com", "gmail.com", "aol.com", "gmail.com", "yahoo.com", "zzz_unseen_domain.com", np.nan]
    data["R_emaildomain"] = [np.nan] * n
    for mcol in ["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9"]:
        data[mcol] = ["T", "F", "T", np.nan, "T", "F", "T", "F"]
    return pd.DataFrame(data)


class TestPhase8BAblation(unittest.TestCase):
    def test_fast_features_parity_extended_and_core(self):
        df = _make_sample_finguard_df()
        pop_stats = _compute_pop_stats(df.iloc[:4])

        # Reference ml/features.py:engineer_features_leakage_safe
        ref_ext, _, ref_cols_ext = engineer_features_leakage_safe(
            df.copy(), pop_stats=pop_stats, feature_set="extended"
        )
        fast_ext, fast_cols_ext = build_finguard_causal_features(
            df.copy(), pop_stats=pop_stats, return_feature_set="extended"
        )

        self.assertEqual(fast_cols_ext, ref_cols_ext)
        self.assertEqual(fast_cols_ext, EXTENDED_FEATURES)
        self.assertEqual(len(fast_cols_ext), 38)
        for col in fast_cols_ext:
            np.testing.assert_allclose(
                fast_ext[col].to_numpy(dtype=np.float64),
                ref_ext[col].to_numpy(dtype=np.float64),
                rtol=1e-6,
                atol=1e-6,
                err_msg=f"Parity mismatch in extended feature '{col}'",
            )

        ref_core, _, ref_cols_core = engineer_features_leakage_safe(
            df.copy(), pop_stats=pop_stats, feature_set="core"
        )
        fast_core, fast_cols_core = build_finguard_causal_features(
            df.copy(), pop_stats=pop_stats, return_feature_set="core"
        )
        self.assertEqual(fast_cols_core, CORE_23_FEATURES)
        self.assertEqual(len(fast_cols_core), 23)
        for col in fast_cols_core:
            np.testing.assert_allclose(
                fast_core[col].to_numpy(dtype=np.float64),
                ref_core[col].to_numpy(dtype=np.float64),
                rtol=1e-6,
                atol=1e-6,
                err_msg=f"Parity mismatch in core feature '{col}'",
            )

    def test_fast_features_out_of_order_alignment(self):
        df = _make_sample_finguard_df()
        pop_stats = _compute_pop_stats(df)
        ref_sorted, _ = build_finguard_causal_features(df, pop_stats=pop_stats, return_feature_set="extended")

        shuffled_idx = [4, 1, 6, 0, 5, 2, 3]
        df_shuf = df.iloc[shuffled_idx].reset_index(drop=True)
        out_shuf, _ = build_finguard_causal_features(df_shuf, pop_stats=pop_stats, return_feature_set="extended")

        for col in EXTENDED_FEATURES:
            np.testing.assert_allclose(
                out_shuf[col].to_numpy(dtype=np.float64),
                ref_sorted.iloc[shuffled_idx][col].to_numpy(dtype=np.float64),
                rtol=1e-6,
                atol=1e-6,
                err_msg=f"Out-of-order alignment mismatch for '{col}'",
            )

    def test_no_future_leakage_finguard_features(self):
        df_base = _make_sample_finguard_df()
        pop_stats = _compute_pop_stats(df_base.iloc[:4])
        base_out, _ = build_finguard_causal_features(df_base, pop_stats=pop_stats, return_feature_set="extended")

        df_mut = df_base.copy()
        # Mutate the last 3 rows drastically (amounts, devices, cards, distances)
        df_mut.loc[4:, "TransactionAmt"] = 999999.0
        df_mut.loc[4:, "DeviceType"] = "mobile"
        df_mut.loc[4:, "card4"] = "discover"
        df_mut.loc[4:, "dist1"] = 50000.0
        mut_out, _ = build_finguard_causal_features(df_mut, pop_stats=pop_stats, return_feature_set="extended")

        # Rows 0..3 MUST be bit-for-bit identical
        for col in EXTENDED_FEATURES:
            np.testing.assert_array_equal(
                base_out.iloc[:4][col].to_numpy(),
                mut_out.iloc[:4][col].to_numpy(),
                err_msg=f"Future leakage detected in FinGuard feature '{col}'",
            )

    def test_no_future_leakage_and_cat_isolation_kaggle_features(self):
        df_base = _make_sample_kaggle_df()
        X_base, cols_392, cols_397, diag = extract_kaggle_features_leakage_safe(df_base, train_cutoff_idx=5)

        self.assertEqual(len(cols_392), 392)
        self.assertEqual(len(cols_397), 397)
        self.assertEqual(list(X_base.columns), cols_397)
        self.assertNotIn("isFraud", cols_397)
        self.assertNotIn("TransactionID", cols_397)
        self.assertNotIn("isFraud", EXTENDED_FEATURES)
        self.assertNotIn("TransactionID", EXTENDED_FEATURES)

        # Unseen category in val ('zzz_unseen_domain.com' at row 6) must map to -1
        self.assertIn("zzz_unseen_domain.com", diag["P_emaildomain"]["unseen_val_categories"])
        self.assertEqual(int(X_base.loc[6, "P_emaildomain"]), -1)
        # Missing email at row 7 must also map to -1
        self.assertEqual(int(X_base.loc[7, "P_emaildomain"]), -1)

        # Mutate validation rows (5..7) heavily — training rows (0..4) MUST be identical
        df_mut = df_base.copy()
        df_mut.loc[5:, "TransactionAmt"] = 500000.0
        df_mut.loc[5:, "P_emaildomain"] = "aaa_new_first_alpha_domain.com"
        X_mut, _, _, _ = extract_kaggle_features_leakage_safe(df_mut, train_cutoff_idx=5)

        # Check all training rows 0..4 exact equality (including NaNs)
        for col in cols_397:
            a = X_base.iloc[:5][col].to_numpy()
            b = X_mut.iloc[:5][col].to_numpy()
            np.testing.assert_array_equal(
                np.isnan(a), np.isnan(b), err_msg=f"NaN leakage in Kaggle feature '{col}'"
            )
            mask = ~np.isnan(a)
            np.testing.assert_array_equal(
                a[mask], b[mask], err_msg=f"Future leakage detected in Kaggle feature '{col}'"
            )


if __name__ == "__main__":
    unittest.main()
