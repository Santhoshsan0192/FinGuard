# FinGuard — Explainable AI-Driven Risk Scoring for Fraud Analyst Decision Support

> **Academic Final-Year Project & IEEE Research Paper Implementation**  
> **Architecture:** Batch-Processing Decision-Support System (strictly non-realtime)  
> **Core Principle:** Human-in-the-loop decision support — never autonomously blocks transactions or replaces fraud analysts.

FinGuard pairs an offline, leakage-safe Python/XGBoost machine learning pipeline (with probability calibration and SHAP explainability) with a Java 17 / Spring Boot REST API and a React 19 analyst workbench backed by MongoDB. It also includes an isolated **Shadow Mode** (`finguard_shadow`) for evaluating a 397-feature IEEE-CIS behavioural XGBoost prototype alongside the 23-feature production model without touching production data.

---

## Architecture

```mermaid
flowchart LR
    CSV["IEEE-CIS CSV Data"] --> ML["Python ML Batch Engine<br/>(Leakage-Safe Features, XGBoost,<br/>Platt Calibration, TreeSHAP)"]
    ML -->|"Non-destructive versioned writes<br/>(BATCH-YYYY-NNNN)"| MDB[("MongoDB: finguard<br/>(18 Secondary Indexes)")]

    PROTO["397-Feature Behavioural Prototype<br/>(ml/kaggle_prototype)"] -->|"Isolated shadow writes"| SMDB[("MongoDB: finguard_shadow<br/>(Read-only from API)")]

    MDB --> API["Spring Boot 3.2.5 API<br/>(Java 17, JWT + RBAC, Port 8080)"]
    SMDB -.->|"Read-only shadow endpoints"| API
    API --> UI["React 19 + Vite 8 + Tailwind v4<br/>(Analyst & Admin UI, Port 5173)"]
```

The backend never invokes Python or runs live inference; it serves pre-computed batch artifacts from MongoDB and persists analyst adjudication decisions with immutable audit history (`alert_history`).

---

## Key Features

- **Leakage-Safe Feature Engineering (`ml/features.py`):** Causal historical baselines, spend ratios, z-scores, velocity features, rolling 24h metrics, and cold-start population fallback verified by automated leakage tests.
- **Temporal Evaluation & Calibration (`ml/train.py`):** Chronological 75/25 train/test split with Platt sigmoid scaling (`CalibratedClassifierCV`) and evaluation against Logistic Regression and Random Forest baselines.
- **Explainable Risk Scoring (`ml/batch_scorer.py`):** Per-transaction TreeSHAP attributions (positive/negative risk drivers) and non-destructive batch versioning (`BATCH-YYYY-NNNN`).
- **Shadow Mode Evaluation (`ml/kaggle_prototype/`, `ShadowController`):** Benchmarks a 397-feature chronological IEEE-CIS behavioural XGBoost model in an isolated `finguard_shadow` MongoDB database with raw sigmoid probabilities (`NONE_RAW_MIRROR`) and strict production isolation.
- **Secure REST API (`backend/`):** Layered `Controller → Service → Repository` architecture with stateless JWT authentication, BCrypt password hashing, RBAC (`ROLE_ANALYST`, `ROLE_ADMIN`), configurable CORS allowlist, and `@RestControllerAdvice` error handling.
- **Analyst & Admin Workbench (`frontend/`):** React 19 dashboard with batch selector, calibrated risk distributions, real-timestamp risk trends, searchable/paginated alert queues, SHAP waterfall breakdowns, customer behavioural deviations, adjudication modals with persistent notes, shadow comparison view, and admin management views.

---

## Repository Structure

```text
FinGuard/
├── ml/                              # Python ML batch engine & prototype
│   ├── config.json                  # Risk thresholds, hyperparameters, calibration, Mongo URI
│   ├── data/                        # IEEE-CIS CSV files (train_transaction.csv, train_identity.csv)
│   ├── models/                      # finguard_xgb.json, finguard_calibrator.joblib, model_metadata.json
│   ├── data_loader.py               # Dataset ingestion
│   ├── features.py                  # Leakage-safe behavioural profiling & cold-start handling
│   ├── train.py                     # Temporal training & probability calibration
│   ├── batch_scorer.py              # Non-destructive batch scoring & TreeSHAP engine
│   ├── run_pipeline.py              # End-to-end training + scoring + MongoDB verification
│   ├── init_db_indexes.py           # Creates 18 secondary MongoDB indexes
│   ├── evaluation/                  # Baseline comparison, ablation, calibration & shadow harnesses
│   ├── kaggle_prototype/            # 397-feature behavioural XGBoost prototype & parity checker
│   └── tests/                       # Unit & integration tests (including leakage checks)
├── backend/                         # Spring Boot 3.2.5 REST API (Java 17)
│   ├── pom.xml                      # Maven dependencies (Web, Security, Data MongoDB, JJWT)
│   ├── benchmark_api.py             # Live endpoint latency benchmark script
│   └── src/
│       ├── main/java/com/finguard/  # config, controller, dto, exception, model, repository, security, service
│       ├── main/resources/          # application.properties
│       └── test/java/com/finguard/  # Integration, contract, security & regression tests
├── frontend/                        # React 19 + Vite 8 + Tailwind CSS v4 UI
│   ├── src/
│   │   ├── api/finguardApi.js       # Axios client with JWT interceptor
│   │   ├── context/AuthContext.jsx  # Authentication context
│   │   ├── components/              # Dashboard charts, SHAP view, alert tables, decision panel
│   │   └── pages/                   # Login, analyst/* (incl. ShadowDashboard), admin/*
│   └── tests/e2e/                   # Playwright E2E test suites
├── results/                         # Verified CSV & JSON benchmark outputs
│   └── shadow/                      # Shadow evaluation & persistence test reports
├── docs/                            # Architecture, security, pipeline & audit documentation
└── paper/                           # IEEE conference LaTeX source, BibTeX & TikZ figures
```

---

## Empirical Results

### 1. Temporal Baseline Comparison (`results/final_temporal_model_comparison.csv`)

Chronological split evaluation (550 test transactions: 510 legitimate, 40 fraud):

| Model | Precision | Recall | F1-Score | Accuracy | ROC-AUC | PR-AUC | TN / FP / FN / TP |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Logistic Regression | 0.8298 | **0.9750** | 0.8966 | 0.9836 | 0.9966 | 0.9659 | 502 / 8 / 1 / 39 |
| Random Forest | 0.9070 | **0.9750** | **0.9398** | **0.9909** | **0.9977** | **0.9685** | 506 / 4 / 1 / 39 |
| XGBoost (FinGuard) | **0.9231** | 0.9000 | 0.9114 | 0.9873 | 0.9975 | 0.9668 | 507 / 3 / 4 / 36 |

*Saved production artifact (`ml/models/model_metadata.json`, `XGBoost-v2.0-temporal`, 23 features, 1,650 train / 550 test):* Precision `0.8919`, Recall `0.8250`, F1 `0.8571`, Accuracy `0.9800`, ROC-AUC `0.9973`, PR-AUC `0.9626`, calibrated Brier `0.0118`, calibrated ECE `0.0129`.

### 2. Feature Ablation Study (`results/ablation_study.csv`)

| Experiment | Description | Features | Precision | Recall | F1-Score | ROC-AUC | PR-AUC |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Exp A | Transaction-only | 13 | 0.9211 | 0.8750 | 0.8974 | 0.9953 | 0.9441 |
| Exp B | + Behavioural | 18 | 0.9000 | 0.9000 | 0.9000 | 0.9972 | 0.9613 |
| Exp C | + Velocity | 23 | **0.9231** | **0.9000** | **0.9114** | 0.9975 | 0.9668 |
| Exp D | Full Extended Set | 38 | **0.9231** | **0.9000** | **0.9114** | **0.9978** | **0.9720** |

### 3. Probability Calibration (`results/calibration_validation.json`)

| Method | Brier Score | ECE | Log Loss | PR-AUC |
| :--- | :---: | :---: | :---: | :---: |
| Raw XGBoost Probabilities | 0.0108 | 0.0116 | 0.0377 | 0.9668 |
| Platt Sigmoid (3-Fold CV on Train) | 0.0118 | 0.0129 | 0.0438 | 0.9626 |
| Platt Sigmoid (5-Fold CV on Train) | 0.0122 | 0.0167 | 0.0457 | 0.9689 |
| Isotonic Regression (3-Fold CV on Train) | 0.0106 | 0.0104 | 0.0346 | 0.9561 |
| Platt Sigmoid (Chronological Holdout) | 0.0129 | 0.0100 | 0.0473 | 0.9643 |

### 4. Shadow Model Evaluation on Full IEEE-CIS Split (`results/shadow/shadow_model_comparison.csv`)

Chronological 80/20 IEEE-CIS evaluation (472,432 train / 118,108 validation rows; ~3.44% validation fraud rate):

| Model Key | Features | ROC-AUC | PR-AUC | Brier | F1 @ 0.50 | F1 @ 0.75 | High-Risk Alerts |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `kaggle_behavioural_397` | 397 | **0.9121** | **0.5376** | **0.0584** | **0.3979** | **0.5186** | 3,910 |
| `finguard_production_23_raw` | 23 | 0.6197 | 0.0470 | 0.1797 | 0.1043 | 0.1002 | 20,250 |
| `finguard_production_23_calibrated` | 23 | 0.6260 | 0.0509 | 0.1346 | 0.0974 | 0.0705 | 11,969 |

### 5. Live REST API Latency (`results/api_latency_benchmark.csv`)

25 requests per endpoint (100% success rate across all endpoints):

| Endpoint | Mean (ms) | Median (ms) | P95 (ms) | P99 (ms) |
| :--- | :---: | :---: | :---: | :---: |
| `GET /api/batches` | 17.33 | 16.04 | 28.97 | 29.04 |
| `GET /api/customers/{id}/explanation` | 20.64 | 16.33 | 30.49 | 31.34 |
| `GET /api/dashboard/risk-distribution` | 25.28 | 28.20 | 32.75 | 32.85 |
| `GET /api/alerts (page=0, size=20)` | 25.91 | 29.34 | 34.85 | 35.00 |
| `GET /api/customers/{id}` | 28.11 | 30.98 | 34.35 | 34.42 |
| `GET /api/alerts/{id}` | 29.33 | 30.60 | 33.79 | 34.41 |
| `GET /api/dashboard/summary` | 51.71 | 50.42 | 64.61 | 66.15 |
| `GET /api/dashboard/risk-trend` | 81.39 | 80.61 | 90.79 | 102.79 |

---

## REST API Overview

| Group | Base Path | Access | Endpoints |
| :--- | :--- | :--- | :--- |
| Health | `/` | Public | `GET /` |
| Auth | `/api/auth` | Public | `POST /login`, `GET /demo-token`, `GET /me` |
| Dashboard | `/api/dashboard` | `ANALYST`, `ADMIN` | `GET /summary`, `/risk-distribution`, `/risk-trend`, `/top-risk-drivers` |
| Alerts | `/api/alerts` | `ANALYST`, `ADMIN` | `GET /`, `GET /{id}`, `GET /{id}/history`, `PATCH /{id}/status`, `GET /stats` |
| Customers | `/api/customers` | `ANALYST`, `ADMIN` | `GET /`, `GET /{id}`, `GET /{id}/risk`, `GET /{id}/baseline`, `GET /{id}/transactions`, `GET /{id}/explanation` |
| Transactions | `/api/transactions` | `ANALYST`, `ADMIN` | `GET /{transactionId}`, `GET /{transactionId}/explanation` |
| Batches | `/api/batches` | `ANALYST`, `ADMIN` | `GET /`, `GET /latest`, `GET /{batchId}` |
| Models | `/api/models` | `ANALYST`, `ADMIN` | `GET /`, `GET /latest` |
| Shadow (read-only) | `/api/shadow` | `ANALYST`, `ADMIN` | `GET /status`, `/summary`, `/alerts`, `/alerts/{id}`, `/risk-distribution`, `/top-risk-drivers`, `/transactions/{txId}/explanation` |
| Users | `/api/users` | `ADMIN` | `GET /`, `PATCH /{id}/role`, `PATCH /{id}/status` |

---

## Configuration

Key environment variables supported by `backend/src/main/resources/application.properties`:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `MONGO_URI` | `mongodb://localhost:27017/finguard` | Production MongoDB connection |
| `SHADOW_MONGO_URI` | `mongodb://localhost:27017/finguard_shadow` | Isolated shadow MongoDB connection |
| `SHADOW_MONGO_DB` | `finguard_shadow` | Shadow database name |
| `SHADOW_MODE` | `persistent` | Shadow service mode |
| `JWT_SECRET` | *(local dev fallback, 256-bit+)* | Signing key for JWT tokens |
| `JWT_EXPIRATION_MS` | `86400000` | Token TTL in ms (24 hours) |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://localhost:3000,...` | Allowed frontend origins (no `*`) |

ML pipeline thresholds (`low_threshold: 40.0`, `high_threshold: 75.0`), calibration settings (`sigmoid`, `cv: 3`), XGBoost hyperparameters, and MongoDB target are configured in [`ml/config.json`](ml/config.json).

---

## Quickstart & Reproduction

### Prerequisites
- Python 3.11+ (with `ml/.venv`)
- Java 17+ & Maven
- Node.js 18+ & npm
- MongoDB running at `mongodb://localhost:27017`

### 1. Machine Learning Pipeline
```powershell
# Activate virtual environment
& "d:\Fraud Detection\ml\.venv\Scripts\activate"

# Initialize MongoDB secondary indexes (18 indexes)
python ml/init_db_indexes.py

# Run leakage & integration tests
python -m unittest discover -s ml/tests -p "test_*.py"

# Train temporally with Platt calibration
python ml/train.py --evaluation-mode temporal --feature-set core --calibrate

# Run baseline comparison, ablation, and calibration validation
python ml/evaluation/compare_models.py temporal
python ml/evaluation/ablation_study.py
python ml/evaluation/validate_calibration.py

# Execute end-to-end training + batch scoring + MongoDB persistence
python ml/run_pipeline.py --evaluation-mode temporal --feature-set core
```

### 2. Spring Boot Backend
```powershell
cd "d:\Fraud Detection\backend"
mvn test
mvn spring-boot:run
```
Runs at `http://localhost:8080`.

### 3. React Frontend Dashboard
```powershell
cd "d:\Fraud Detection\frontend"
npm install
npm run lint
npm run build
npm run dev
```
Runs at `http://localhost:5173`.

**Default demo accounts** (configured fallback hashes in `AuthController.java`; MongoDB `users` collection takes precedence when populated):
- **Analyst:** `analyst` / `analyst123`
- **Admin:** `admin` / `admin123`

### 4. End-to-End Tests (Playwright)
With MongoDB and the Spring Boot backend running:
```powershell
cd "d:\Fraud Detection\frontend"
npm run test:e2e
```

---

## Documentation & Research Paper

- **System & Research Docs:** [`docs/`](docs/) — includes [`architecture.md`](docs/architecture.md), [`data_pipeline.md`](docs/data_pipeline.md), [`feature_engineering.md`](docs/feature_engineering.md), [`model_training.md`](docs/model_training.md), [`evaluation.md`](docs/evaluation.md), [`explainability.md`](docs/explainability.md), [`security.md`](docs/security.md), [`batch_management.md`](docs/batch_management.md), [`limitations.md`](docs/limitations.md), [`reproducibility.md`](docs/reproducibility.md), [`journal_evidence_report.md`](docs/journal_evidence_report.md), and [`FINAL_VERIFICATION_REPORT.md`](docs/FINAL_VERIFICATION_REPORT.md).
- **IEEE Conference Paper:** [`paper/main.tex`](paper/main.tex) — build instructions in [`paper/README.md`](paper/README.md) and source mapping in [`paper/SOURCE_AUDIT.md`](paper/SOURCE_AUDIT.md).
- **Benchmark Outputs:** [`results/`](results/) and [`results/shadow/`](results/shadow/).
