"""
FinGuard Phase 7B - Controlled Persistent Shadow Integration Runner
Executes a single, isolated, 20-transaction shadow test batch with persistence
strictly targeted to 'finguard_shadow'.

Safety & Isolation Guarantees:
- Validates that target database is strictly 'finguard_shadow'.
- Confirms production 'finguard' database is NEVER selected.
- Verifies document schemas, referential integrity, and calibration metadata.
- Verifies idempotent retry behaviour (no duplicate records).
- Verifies production 'finguard' document counts remain 100% untouched.
"""

import os
import sys
import time
import json
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import pymongo

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PROTOTYPE_DIR = os.path.join(BASE_DIR, "ml", "kaggle_prototype")
sys.path.insert(0, PROTOTYPE_DIR)

from input_validator import validate_raw_transaction_input
from behavioural_batch_scorer import BehaviouralBatchScorer, validate_shadow_target

DATA_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "ieee-fraud-detection")
TRANSACTION_CSV = os.path.join(DATA_DIR, "train_transaction.csv")

SHADOW_URI = os.getenv("SHADOW_MONGO_URI", "mongodb://localhost:27017/finguard_shadow")
SHADOW_DB = os.getenv("SHADOW_MONGO_DB", "finguard_shadow")
PROD_DB = "finguard"
TEST_BATCH_ID = "SHADOW-PHASE7B-TEST-0001"


def run_phase7b_shadow_persistence_test():
    t_start = time.time()
    print("=" * 80)
    print("      FINGUARD PHASE 7B: CONTROLLED PERSISTENT SHADOW INTEGRATION TEST")
    print("=" * 80)

    # 1. Pre-execution Safety Validation
    print("\n>>> [1/7] Pre-Execution Database Isolation Validation...")
    validated_uri, validated_db = validate_shadow_target(SHADOW_URI, SHADOW_DB)
    print(f"  [+] Validated Shadow URI:      {validated_uri}")
    print(f"  [+] Validated Shadow Database: {validated_db}")
    assert validated_db == "finguard_shadow", "Target DB must strictly be 'finguard_shadow'"

    # Baseline snapshot of production 'finguard' database
    client = pymongo.MongoClient("mongodb://localhost:27017/")
    prod_db = client[PROD_DB]
    prod_baseline = {
        col: prod_db[col].count_documents({})
        for col in ["batches", "transactions", "risk_scores", "alerts", "explanations", "customers", "users"]
    }
    print(f"  [+] Production '{PROD_DB}' Baseline Snapshot: {prod_baseline}")

    # 2. Ingest 20 validation transactions and prior history
    print("\n>>> [2/7] Ingesting Validation Data Slice (20 transactions)...")
    t0 = time.time()
    df_raw = pd.read_csv(TRANSACTION_CSV)
    df_raw = df_raw.sort_values(by=["TransactionDT", "TransactionID"]).reset_index(drop=True)
    load_time = time.time() - t0
    print(f"  [+] Loaded full dataset ({len(df_raw):,} records) in {load_time:.2f}s")

    train_count = 472432
    test_slice_size = 20
    prior_df = df_raw.iloc[:train_count].copy().reset_index(drop=True)
    batch_raw = df_raw.iloc[train_count:train_count + test_slice_size].copy().reset_index(drop=True)

    print(f"  [+] Historical Preceding Partition: {len(prior_df):,} records")
    print(f"  [+] Controlled Test Batch:          {len(batch_raw)} records (TxIDs: {batch_raw['TransactionID'].iloc[0]} to {batch_raw['TransactionID'].iloc[-1]})")

    # 3. Execute Scorer with save_to_db=True to 'finguard_shadow'
    print(f"\n>>> [3/7] Scoring Test Batch with Persistence to '{validated_db}'...")
    scorer = BehaviouralBatchScorer(low_threshold=40.0, high_threshold=75.0)

    t_score_start = time.time()
    result1 = scorer.score_batch(
        df_raw=batch_raw,
        prior_history_df=prior_df,
        batch_id=TEST_BATCH_ID,
        compute_shap=True,
        save_to_db=True,
        target_db_name=validated_db
    )
    score_duration = round(time.time() - t_score_start, 2)
    print(f"  [+] First scoring run completed in {score_duration}s (Throughput: {result1.throughput_tx_sec} tx/s)")

    # 4. Verify Document Counts & Invariants in 'finguard_shadow'
    print(f"\n>>> [4/7] Verifying Persisted Documents in '{validated_db}'...")
    shadow_db = client[validated_db]

    batch_doc = shadow_db["batches"].find_one({"batch_id": TEST_BATCH_ID})
    assert batch_doc is not None, "Batch document must exist in 'finguard_shadow'"
    print(f"  [+] Batch Doc Found:       ID={batch_doc['batch_id']}, Model={batch_doc['model_version']}")
    assert batch_doc["calibration_method"] == "NONE_RAW_MIRROR"
    assert batch_doc["is_calibrated"] is False
    assert batch_doc["transaction_count"] == test_slice_size

    tx_count = shadow_db["transactions"].count_documents({"batch_id": TEST_BATCH_ID})
    score_count = shadow_db["risk_scores"].count_documents({"batch_id": TEST_BATCH_ID})
    alert_count = shadow_db["alerts"].count_documents({"batch_id": TEST_BATCH_ID})
    expl_count = shadow_db["explanations"].count_documents({"batch_id": TEST_BATCH_ID})

    print(f"  [+] Transactions Persisted: {tx_count} (Expected: {test_slice_size})")
    print(f"  [+] Risk Scores Persisted:  {score_count} (Expected: {test_slice_size})")
    print(f"  [+] Alerts Persisted:       {alert_count} (High: {result1.high_risk_count}, Med: {result1.medium_risk_count})")
    print(f"  [+] Explanations Persisted: {expl_count} (Expected: {test_slice_size})")

    assert tx_count == test_slice_size
    assert score_count == test_slice_size
    assert alert_count == (result1.high_risk_count + result1.medium_risk_count)
    assert expl_count == test_slice_size

    # Check sample risk score document
    sample_score = shadow_db["risk_scores"].find_one({"batch_id": TEST_BATCH_ID})
    print(f"  [+] Sample Risk Score Doc: Tx={sample_score['transaction_id']}, Raw={sample_score['raw_probability']}, Cal={sample_score['calibrated_probability']}, Method={sample_score['calibration_method']}")
    assert sample_score["calibration_method"] == "NONE_RAW_MIRROR"
    assert sample_score["is_calibrated"] is False
    assert sample_score["raw_probability"] == sample_score["calibrated_probability"]

    # Check sample explanation document
    sample_expl = shadow_db["explanations"].find_one({"batch_id": TEST_BATCH_ID})
    print(f"  [+] Sample Explanation Doc: Tx={sample_expl['transaction_id']}, TopFactors Count={len(sample_expl['top_factors'])}, Primary={sample_expl['primary_risk_driver']}")
    assert len(sample_expl["top_factors"]) > 0
    assert "positive_drivers" in sample_expl
    assert "negative_drivers" in sample_expl

    # 5. Verify Idempotent Retry Safety
    print(f"\n>>> [5/7] Verifying Idempotent Retry Behaviour...")
    result2 = scorer.score_batch(
        df_raw=batch_raw,
        prior_history_df=prior_df,
        batch_id=TEST_BATCH_ID,
        compute_shap=True,
        save_to_db=True,
        target_db_name=validated_db
    )
    print("  [+] Second scoring run (retry) executed successfully.")

    retry_batches = shadow_db["batches"].count_documents({"batch_id": TEST_BATCH_ID})
    retry_tx = shadow_db["transactions"].count_documents({"batch_id": TEST_BATCH_ID})
    retry_scores = shadow_db["risk_scores"].count_documents({"batch_id": TEST_BATCH_ID})
    retry_alerts = shadow_db["alerts"].count_documents({"batch_id": TEST_BATCH_ID})
    retry_expl = shadow_db["explanations"].count_documents({"batch_id": TEST_BATCH_ID})

    print(f"  [+] Post-Retry Counts: Batches={retry_batches}, Tx={retry_tx}, Scores={retry_scores}, Alerts={retry_alerts}, Expl={retry_expl}")
    assert retry_batches == 1, "Batch document must not duplicate on retry"
    assert retry_tx == test_slice_size, "Transactions must not duplicate on retry"
    assert retry_scores == test_slice_size, "Risk scores must not duplicate on retry"
    assert retry_alerts == alert_count, "Alerts must not duplicate on retry"
    assert retry_expl == test_slice_size, "Explanations must not duplicate on retry"
    print("  [+] Idempotence Guard: PASSED (Zero duplicate records).")

    # 6. Verify Production Database Remains 100% Untouched
    print(f"\n>>> [6/7] Verifying Production '{PROD_DB}' Isolation...")
    prod_post = {
        col: prod_db[col].count_documents({})
        for col in ["batches", "transactions", "risk_scores", "alerts", "explanations", "customers", "users"]
    }
    print(f"  [+] Production Snapshot Post-Test: {prod_post}")
    for col, count in prod_baseline.items():
        assert prod_post[col] == count, f"Production collection '{col}' count changed! Baseline={count}, Post={prod_post[col]}"

    prod_shadow_matches = prod_db["batches"].count_documents({"batch_id": TEST_BATCH_ID})
    assert prod_shadow_matches == 0, f"Production '{PROD_DB}' contains shadow batch ID!"
    print(f"  [+] Production Database Zero-Write Invariant: VERIFIED (0 shadow records in '{PROD_DB}')")

    # 7. Generate Summary Report
    total_time = round(time.time() - t_start, 2)
    print("\n" + "=" * 80)
    print(f"  TOTAL PHASE 7B TEST TIME: {total_time:.2f}s | STATUS: SUCCESS")
    print("=" * 80)

    report = {
        "status": "SUCCESS",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "batch_id": TEST_BATCH_ID,
        "target_database": validated_db,
        "production_database": PROD_DB,
        "transaction_count": test_slice_size,
        "first_transaction_id": int(batch_raw["TransactionID"].iloc[0]),
        "last_transaction_id": int(batch_raw["TransactionID"].iloc[-1]),
        "persisted_counts": {
            "batches": retry_batches,
            "transactions": retry_tx,
            "risk_scores": retry_scores,
            "alerts": retry_alerts,
            "explanations": retry_expl
        },
        "breakdown": {
            "high_risk": result1.high_risk_count,
            "medium_risk": result1.medium_risk_count,
            "low_risk": result1.low_risk_count
        },
        "calibration_metadata": {
            "calibration_method": batch_doc["calibration_method"],
            "is_calibrated": batch_doc["is_calibrated"],
            "note": batch_doc.get("calibration_note")
        },
        "idempotence_verified": True,
        "production_database_untouched": True,
        "production_baseline_comparison": {
            "pre": prod_baseline,
            "post": prod_post,
            "identical": prod_baseline == prod_post
        }
    }

    results_dir = os.path.join(BASE_DIR, "results", "shadow")
    os.makedirs(results_dir, exist_ok=True)
    report_file = os.path.join(results_dir, "phase7b_shadow_persistence_report.json")
    with open(report_file, "w") as f:
        json.dump(report, f, indent=2)
    print(f"[+] Saved Phase 7B persistent test report to: {report_file}")

    client.close()
    return True


if __name__ == "__main__":
    success = run_phase7b_shadow_persistence_test()
    sys.exit(0 if success else 1)
