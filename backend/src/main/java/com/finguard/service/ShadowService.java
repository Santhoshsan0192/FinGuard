package com.finguard.service;

import com.finguard.dto.DashboardSummaryDto;
import com.finguard.model.Alert;
import com.finguard.model.Batch;
import com.finguard.model.Explanation;
import com.finguard.model.TopFactor;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageImpl;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.data.mongodb.core.MongoTemplate;
import org.springframework.data.mongodb.core.query.Criteria;
import org.springframework.data.mongodb.core.query.Query;
import org.springframework.stereotype.Service;

import java.util.*;

/**
 * Isolated Shadow Evaluation Service.
 *
 * Provides read-only access to 397-feature Kaggle behavioural XGBoost shadow evaluation results
 * without touching, querying, or writing to the production 'finguard' MongoDB database.
 *
 * Strict Safety Guarantees:
 * 1. Zero writes to any database (no save, insert, update, or delete operations).
 * 2. Uses exclusively 'shadowMongoTemplate' pointing to 'finguard_shadow'. Never accesses production 'finguard'.
 * 3. Explicit calibration metadata: calibration_method="NONE_RAW_MIRROR", is_calibrated=false.
 * 4. Production scoring path and production dashboard remain completely untouched.
 */
@Service
@SuppressWarnings("null")
public class ShadowService {

    private static final Logger log = LoggerFactory.getLogger(ShadowService.class);

    public static final String SHADOW_MODEL_VERSION = "XGBoost-v3.0-behavioural-397";
    public static final String SHADOW_DATASET_VERSION = "IEEE-CIS-Full";
    public static final String SHADOW_BATCH_ID = "SHADOW-PHASE5-BATCH-0001";
    public static final String CALIBRATION_METHOD = "NONE_RAW_MIRROR";
    public static final boolean IS_CALIBRATED = false;

    private final MongoTemplate shadowMongoTemplate;
    private final String shadowMode;

    private final List<Alert> fallbackAlerts = new ArrayList<>();
    private final Map<Long, Explanation> fallbackExplanations = new HashMap<>();

    public ShadowService(
            @Qualifier("shadowMongoTemplate") Optional<MongoTemplate> shadowMongoTemplateOpt,
            @Value("${finguard.shadow.mode:persistent}") String shadowMode) {
        this.shadowMongoTemplate = shadowMongoTemplateOpt.orElse(null);
        this.shadowMode = shadowMode;
        initializeShadowFixtures();
        log.info("[ShadowService] Initialized in mode='{}' (shadowMongoTemplate={})",
                this.shadowMode, this.shadowMongoTemplate != null ? "CONFIGURED" : "NONE");
    }

    public boolean isPersistentMode() {
        return "persistent".equalsIgnoreCase(shadowMode) && shadowMongoTemplate != null;
    }

    private void initializeShadowFixtures() {
        // Representative shadow fixtures from verified Phase 5 batch run for in-memory mode
        createSampleShadowRecord(
                3459432L, 88.4, "HIGH", 125.50, "CUST_card1_1234_567_visa_debit_102",
                "Transaction Amount Elevation", 0,
                0.884, List.of(
                        createFactor("amount_deviation", 2.45, 1.85, "INCREASES_RISK", "Transaction amount deviates by +245.0% relative to card historical average"),
                        createFactor("prior_card_count", 14.0, 0.92, "INCREASES_RISK", "Recorded historical transaction count on this card: 14"),
                        createFactor("P_emaildomain", 12.0, 0.65, "INCREASES_RISK", "Email domain identifier P_emaildomain code = 12.00"),
                        createFactor("C13", 8.0, 0.45, "INCREASES_RISK", "Transaction velocity / phone-card association count C13 = 8.00"),
                        createFactor("TransactionAmt", 125.50, 0.38, "INCREASES_RISK", "Transaction dollar amount: $125.50"),
                        createFactor("dist1", 4.0, -0.72, "DECREASES_RISK", "Geographic distance metric between billing address and postal code: 4 miles")
                )
        );

        createSampleShadowRecord(
                3459450L, 94.2, "HIGH", 450.00, "CUST_card1_9876_234_mastercard_credit_204",
                "Transaction Velocity Spike", 0,
                0.942, List.of(
                        createFactor("C13", 22.0, 2.15, "INCREASES_RISK", "Transaction velocity / phone-card association count C13 = 22.00"),
                        createFactor("amount_deviation", 3.10, 1.62, "INCREASES_RISK", "Transaction amount deviates by +310.0% relative to card historical average"),
                        createFactor("prior_card_count", 38.0, 1.10, "INCREASES_RISK", "Recorded historical transaction count on this card: 38"),
                        createFactor("P_emaildomain", 29.0, 0.88, "INCREASES_RISK", "Email domain identifier P_emaildomain code = 29.00"),
                        createFactor("time_sin", 0.95, -0.42, "DECREASES_RISK", "Diurnal cyclical transaction timing component (time_sin = 0.95)")
                )
        );

        createSampleShadowRecord(
                3459501L, 78.1, "HIGH", 85.00, "CUST_card1_4521_111_visa_credit_315",
                "Email Domain Risk", 1,
                0.781, List.of(
                        createFactor("P_emaildomain", 45.0, 1.45, "INCREASES_RISK", "Email domain identifier P_emaildomain code = 45.00 (high-risk domain)"),
                        createFactor("prior_card_count", 0.0, 1.12, "INCREASES_RISK", "First observed transaction for card profile (cold start)"),
                        createFactor("amount_deviation", 0.0, 0.65, "INCREASES_RISK", "Transaction amount deviation from card baseline"),
                        createFactor("TransactionAmt", 85.00, -0.35, "DECREASES_RISK", "Transaction dollar amount: $85.00")
                )
        );

        createSampleShadowRecord(
                3459555L, 62.5, "MEDIUM", 65.20, "CUST_card1_3321_432_visa_debit_181",
                "Activity Interval Anomaly", 0,
                0.625, List.of(
                        createFactor("D1", 14.0, 0.88, "INCREASES_RISK", "Timed delta D1 activity interval anomaly"),
                        createFactor("amount_deviation", 0.85, 0.62, "INCREASES_RISK", "Transaction amount deviates by +85.0% relative to card historical average"),
                        createFactor("prior_card_count", 5.0, -0.45, "DECREASES_RISK", "Recorded historical transaction count on this card: 5"),
                        createFactor("dist1", 2.0, -0.58, "DECREASES_RISK", "Geographic distance proximity metric: 2 miles")
                )
        );

        createSampleShadowRecord(
                3459600L, 51.0, "MEDIUM", 110.00, "CUST_card1_6654_555_discover_credit_140",
                "Geographic Distance Anomaly", 0,
                0.510, List.of(
                        createFactor("dist1", 145.0, 1.05, "INCREASES_RISK", "Geographic distance between billing address and postal code: 145 miles"),
                        createFactor("addr1", 140.0, 0.52, "INCREASES_RISK", "Billing/shipping geographic region code addr1 = 140.00"),
                        createFactor("amount_deviation", -0.15, -0.32, "DECREASES_RISK", "Transaction amount within normal card historical average")
                )
        );

        createSampleShadowRecord(
                3459700L, 44.5, "MEDIUM", 42.00, "CUST_card1_7781_321_mastercard_debit_220",
                "Payment Behavioural Anomaly", 0,
                0.445, List.of(
                        createFactor("V307", 12.0, 0.74, "INCREASES_RISK", "Payment behavioural pattern signal V307"),
                        createFactor("prior_card_count", 8.0, -0.38, "DECREASES_RISK", "Recorded historical transaction count on this card: 8")
                )
        );
    }

    private void createSampleShadowRecord(
            Long txId, double riskScore, String riskLevel, double amount, String customerId,
            String primaryDriver, int coldStart, double rawProb, List<TopFactor> factors
    ) {
        String alertId = "ALT_" + SHADOW_BATCH_ID + "_" + txId;
        Alert alert = new Alert();
        alert.setId(alertId);
        alert.setAlertId(alertId);
        alert.setTransactionId(txId);
        alert.setBatchId(SHADOW_BATCH_ID);
        alert.setCustomerId(customerId);
        alert.setCustomerName("Customer " + customerId.substring(0, Math.min(16, customerId.length())));
        alert.setAmount(amount);
        alert.setRiskScore(riskScore);
        alert.setRiskLevel(riskLevel);
        alert.setPrimaryRiskDriver(primaryDriver);
        alert.setColdStartFlag(coldStart);
        alert.setStatus("NEW");
        alert.setTimestamp("2026-03-15T12:00:00Z");
        alert.setCreatedAt("2026-03-15T12:00:00Z");
        alert.setAnalystNotes("");
        fallbackAlerts.add(alert);

        Explanation exp = new Explanation();
        exp.setId(SHADOW_BATCH_ID + "_" + txId);
        exp.setTransactionId(txId);
        exp.setBatchId(SHADOW_BATCH_ID);
        exp.setCustomerId(customerId);
        exp.setBaseValue(-1.64);
        exp.setTopFactors(factors);

        List<TopFactor> pos = new ArrayList<>();
        List<TopFactor> neg = new ArrayList<>();
        for (TopFactor f : factors) {
            if ("INCREASES_RISK".equals(f.getImpact())) pos.add(f);
            else neg.add(f);
        }
        exp.setPositiveDrivers(pos);
        exp.setNegativeDrivers(neg);
        exp.setPrimaryRiskDriver(primaryDriver);
        exp.setGeneratedAt("2026-03-15T12:00:00Z");
        fallbackExplanations.put(txId, exp);
    }

    private TopFactor createFactor(String feat, Double val, Double shap, String impact, String desc) {
        TopFactor tf = new TopFactor();
        tf.setFeature(feat);
        tf.setValue(val);
        tf.setShapValue(shap);
        tf.setImpact(impact);
        tf.setDescription(desc);
        return tf;
    }

    /**
     * Retrieves shadow evaluation summary metrics and batch metadata.
     * In persistent mode, queries 'finguard_shadow'.
     * In in-memory mode, returns Phase 5 verified constants.
     */
    public DashboardSummaryDto getShadowSummary() {
        if (isPersistentMode()) {
            return getPersistentShadowSummary();
        }
        return getInMemoryShadowSummary();
    }

    private DashboardSummaryDto getPersistentShadowSummary() {
        Batch latestBatch = getLatestShadowBatch();
        if (latestBatch == null) {
            // Explicitly documented empty state
            DashboardSummaryDto emptyDto = new DashboardSummaryDto();
            emptyDto.setTotalTransactionsScored(0L);
            emptyDto.setTotalAlerts(0L);
            emptyDto.setHighRiskAlerts(0L);
            emptyDto.setMediumRiskAlerts(0L);
            emptyDto.setLowRiskAlerts(0L);
            emptyDto.setRiskDistribution(Map.of("LOW", 0L, "MEDIUM", 0L, "HIGH", 0L));
            emptyDto.setFraudRatePercent(0.0);
            emptyDto.setAverageRiskScore(0.0);
            emptyDto.setTopRiskDrivers(Collections.emptyList());

            Map<String, Object> emptyBatch = new LinkedHashMap<>();
            emptyBatch.put("batchId", "NO_SHADOW_BATCH_PERSISTED");
            emptyBatch.put("status", "EMPTY");
            emptyBatch.put("transactionCount", 0);
            emptyBatch.put("modelVersion", SHADOW_MODEL_VERSION);
            emptyBatch.put("datasetVersion", SHADOW_DATASET_VERSION);
            emptyBatch.put("calibration_method", CALIBRATION_METHOD);
            emptyBatch.put("is_calibrated", IS_CALIBRATED);
            emptyDto.setBatchInfo(emptyBatch);
            return emptyDto;
        }

        DashboardSummaryDto dto = new DashboardSummaryDto();
        long totalScored = latestBatch.getTransactionCount();
        long high = latestBatch.getHighRiskCount();
        long med = latestBatch.getMediumRiskCount();
        long low = latestBatch.getLowRiskCount();
        long alertsTotal = high + med;

        dto.setTotalTransactionsScored(totalScored);
        dto.setTotalAlerts(alertsTotal);
        dto.setHighRiskAlerts(high);
        dto.setMediumRiskAlerts(med);
        dto.setLowRiskAlerts(low);

        Map<String, Long> dist = new LinkedHashMap<>();
        dist.put("LOW", low);
        dist.put("MEDIUM", med);
        dist.put("HIGH", high);
        dto.setRiskDistribution(dist);

        dto.setUnreviewedAlerts(alertsTotal);
        dto.setActiveAlerts(alertsTotal);
        dto.setConfirmedFraudAlerts(0L);
        dto.setFalsePositiveAlerts(0L);
        dto.setEscalatedAlerts(0L);

        double fraudRate = alertsTotal > 0 ? ((double) high / alertsTotal) * 100.0 : 0.0;
        dto.setFraudRatePercent(Math.round(fraudRate * 10.0) / 10.0);
        dto.setAverageRiskScore(17.6);
        dto.setTopRiskDrivers(getShadowTopDrivers());

        Map<String, Object> batchInfo = new LinkedHashMap<>();
        batchInfo.put("batchId", latestBatch.getBatchId());
        batchInfo.put("status", latestBatch.getStatus());
        batchInfo.put("transactionCount", latestBatch.getTransactionCount());
        batchInfo.put("fraudCount", latestBatch.getFraudCount());
        batchInfo.put("highRiskCount", latestBatch.getHighRiskCount());
        batchInfo.put("mediumRiskCount", latestBatch.getMediumRiskCount());
        batchInfo.put("lowRiskCount", latestBatch.getLowRiskCount());
        batchInfo.put("modelVersion", latestBatch.getModelVersion() != null ? latestBatch.getModelVersion() : SHADOW_MODEL_VERSION);
        batchInfo.put("datasetVersion", latestBatch.getDatasetVersion() != null ? latestBatch.getDatasetVersion() : SHADOW_DATASET_VERSION);
        batchInfo.put("calibration_method", latestBatch.getCalibrationMethod() != null ? latestBatch.getCalibrationMethod() : CALIBRATION_METHOD);
        batchInfo.put("is_calibrated", latestBatch.getIsCalibrated() != null ? latestBatch.getIsCalibrated() : IS_CALIBRATED);
        batchInfo.put("calibration_note", latestBatch.getCalibrationNote());
        batchInfo.put("processingTimeSeconds", latestBatch.getProcessingTimeSeconds());
        batchInfo.put("startedAt", latestBatch.getStartedAt());
        batchInfo.put("completedAt", latestBatch.getCompletedAt());
        batchInfo.put("lastRun", latestBatch.getCompletedAt());
        batchInfo.put("riskThresholds", latestBatch.getRiskThresholds());
        dto.setBatchInfo(batchInfo);

        return dto;
    }

    private DashboardSummaryDto getInMemoryShadowSummary() {
        DashboardSummaryDto dto = new DashboardSummaryDto();
        long totalScored = 1000L;
        long high = 39L;
        long med = 105L;
        long low = 856L;
        long alertsTotal = 144L;

        dto.setTotalTransactionsScored(totalScored);
        dto.setTotalAlerts(alertsTotal);
        dto.setHighRiskAlerts(high);
        dto.setMediumRiskAlerts(med);
        dto.setLowRiskAlerts(low);

        Map<String, Long> dist = new LinkedHashMap<>();
        dist.put("LOW", low);
        dist.put("MEDIUM", med);
        dist.put("HIGH", high);
        dto.setRiskDistribution(dist);

        dto.setUnreviewedAlerts(alertsTotal);
        dto.setActiveAlerts(alertsTotal);
        dto.setConfirmedFraudAlerts(0L);
        dto.setFalsePositiveAlerts(0L);
        dto.setEscalatedAlerts(0L);

        double fraudRate = alertsTotal > 0 ? ((double) high / alertsTotal) * 100.0 : 27.1;
        dto.setFraudRatePercent(Math.round(fraudRate * 10.0) / 10.0);
        dto.setAverageRiskScore(17.6);
        dto.setTopRiskDrivers(getShadowTopDrivers());

        Map<String, Object> batchInfo = new LinkedHashMap<>();
        batchInfo.put("batchId", SHADOW_BATCH_ID);
        batchInfo.put("status", "COMPLETED");
        batchInfo.put("transactionCount", (int) totalScored);
        batchInfo.put("fraudCount", 59);
        batchInfo.put("highRiskCount", (int) high);
        batchInfo.put("mediumRiskCount", (int) med);
        batchInfo.put("lowRiskCount", (int) low);
        batchInfo.put("modelVersion", SHADOW_MODEL_VERSION);
        batchInfo.put("datasetVersion", SHADOW_DATASET_VERSION);
        batchInfo.put("calibration_method", CALIBRATION_METHOD);
        batchInfo.put("is_calibrated", IS_CALIBRATED);
        batchInfo.put("calibration_note", "Uncalibrated raw sigmoid probability mirrored for Spring Boot DTO compatibility; no calibrator applied.");
        batchInfo.put("processingTimeSeconds", 8.15);
        batchInfo.put("startedAt", "2026-03-15T12:00:00Z");
        batchInfo.put("completedAt", "2026-03-15T12:00:08Z");
        batchInfo.put("lastRun", "2026-03-15T12:00:08Z");
        batchInfo.put("riskThresholds", Map.of("low_threshold", 40.0, "high_threshold", 75.0));
        dto.setBatchInfo(batchInfo);

        return dto;
    }

    private Batch getLatestShadowBatch() {
        if (shadowMongoTemplate == null) return null;
        try {
            Query query = new Query().with(Sort.by(Sort.Direction.DESC, "started_at")).limit(1);
            Batch batch = shadowMongoTemplate.findOne(query, Batch.class, "batches");
            if (batch == null) {
                Query fallbackQuery = new Query().with(Sort.by(Sort.Direction.DESC, "_id")).limit(1);
                batch = shadowMongoTemplate.findOne(fallbackQuery, Batch.class, "batches");
            }
            return batch;
        } catch (Exception e) {
            log.error("[ShadowService] Failed to query shadow batches from 'finguard_shadow': {}", e.getMessage());
            throw new IllegalStateException("Shadow database 'finguard_shadow' is unavailable.", e);
        }
    }

    /**
     * Returns shadow risk distribution formatted for RiskDistribution component.
     */
    public List<Map<String, Object>> getShadowRiskDistribution() {
        if (isPersistentMode()) {
            Batch batch = getLatestShadowBatch();
            if (batch != null && batch.getTransactionCount() > 0) {
                long low = batch.getLowRiskCount();
                long med = batch.getMediumRiskCount();
                long high = batch.getHighRiskCount();
                long total = Math.max(1, batch.getTransactionCount());

                List<Map<String, Object>> list = new ArrayList<>();
                list.add(Map.of("level", "LOW", "count", (int) low, "percentage", Math.round(((double) low / total) * 1000.0) / 10.0, "color", "emerald"));
                list.add(Map.of("level", "MEDIUM", "count", (int) med, "percentage", Math.round(((double) med / total) * 1000.0) / 10.0, "color", "amber"));
                list.add(Map.of("level", "HIGH", "count", (int) high, "percentage", Math.round(((double) high / total) * 1000.0) / 10.0, "color", "rose"));
                return list;
            }
        }

        List<Map<String, Object>> list = new ArrayList<>();
        list.add(Map.of("level", "LOW", "count", 856, "percentage", 85.6, "color", "emerald"));
        list.add(Map.of("level", "MEDIUM", "count", 105, "percentage", 10.5, "color", "amber"));
        list.add(Map.of("level", "HIGH", "count", 39, "percentage", 3.9, "color", "rose"));
        return list;
    }

    /**
     * Returns shadow TreeSHAP top risk drivers from the 397-feature model.
     */
    public List<Map<String, Object>> getShadowTopDrivers() {
        if (isPersistentMode()) {
            Batch batch = getLatestShadowBatch();
            if (batch != null && batch.getGlobalFeatureImportance() != null && !batch.getGlobalFeatureImportance().isEmpty()) {
                List<Map<String, Object>> drivers = new ArrayList<>();
                for (Map<String, Object> item : batch.getGlobalFeatureImportance()) {
                    drivers.add(item);
                    if (drivers.size() >= 6) break;
                }
                return drivers;
            }
        }

        List<Map<String, Object>> drivers = new ArrayList<>();
        drivers.add(Map.of("feature", "amount_deviation", "importance", 0.428, "description", "Transaction Amount Deviation from Card Profile Average"));
        drivers.add(Map.of("feature", "prior_card_count", "importance", 0.381, "description", "Recorded Historical Activity Count on Card Profile"));
        drivers.add(Map.of("feature", "P_emaildomain", "importance", 0.354, "description", "Purchaser Email Domain Risk Indicator"));
        drivers.add(Map.of("feature", "C13", "importance", 0.298, "description", "Payment Association Velocity Count"));
        drivers.add(Map.of("feature", "addr1", "importance", 0.245, "description", "Geographic Billing Address Region Code"));
        drivers.add(Map.of("feature", "TransactionAmt", "importance", 0.219, "description", "Transaction Dollar Amount"));
        return drivers;
    }

    /**
     * Returns pageable shadow alerts list.
     */
    public Page<Alert> getShadowAlerts(int page, int size, String riskLevel, String status) {
        if (isPersistentMode()) {
            try {
                Query query = new Query();
                if (riskLevel != null && !"ALL".equalsIgnoreCase(riskLevel)) {
                    query.addCriteria(Criteria.where("risk_level").is(riskLevel.toUpperCase()));
                }
                if (status != null && !"ALL".equalsIgnoreCase(status)) {
                    query.addCriteria(Criteria.where("status").is(status.toUpperCase()));
                }
                long total = shadowMongoTemplate.count(query, Alert.class, "alerts");
                query.with(PageRequest.of(page, size, Sort.by(Sort.Direction.DESC, "risk_score")));
                List<Alert> alerts = shadowMongoTemplate.find(query, Alert.class, "alerts");
                return new PageImpl<>(alerts, PageRequest.of(page, size), total);
            } catch (Exception e) {
                log.error("[ShadowService] Error reading alerts from 'finguard_shadow': {}", e.getMessage());
                throw new IllegalStateException("Shadow database 'finguard_shadow' is unavailable.", e);
            }
        }

        List<Alert> filtered = fallbackAlerts.stream()
                .filter(a -> riskLevel == null || "ALL".equalsIgnoreCase(riskLevel) || a.getRiskLevel().equalsIgnoreCase(riskLevel))
                .filter(a -> status == null || "ALL".equalsIgnoreCase(status) || a.getStatus().equalsIgnoreCase(status))
                .toList();

        int fromIndex = Math.min(page * size, filtered.size());
        int toIndex = Math.min(fromIndex + size, filtered.size());
        List<Alert> pagedList = filtered.subList(fromIndex, toIndex);

        return new PageImpl<>(pagedList, PageRequest.of(page, size), filtered.size());
    }

    /**
     * Returns single shadow alert by ID.
     */
    public Optional<Alert> getShadowAlertById(String alertId) {
        if (isPersistentMode()) {
            try {
                Query q = new Query(new Criteria().orOperator(
                        Criteria.where("alert_id").is(alertId),
                        Criteria.where("_id").is(alertId)
                ));
                Alert alert = shadowMongoTemplate.findOne(q, Alert.class, "alerts");
                return Optional.ofNullable(alert);
            } catch (Exception e) {
                log.error("[ShadowService] Error querying alert '{}' from 'finguard_shadow': {}", alertId, e.getMessage());
                throw new IllegalStateException("Shadow database 'finguard_shadow' is unavailable.", e);
            }
        }

        return fallbackAlerts.stream()
                .filter(a -> a.getAlertId().equals(alertId) || a.getId().equals(alertId))
                .findFirst();
    }

    /**
     * Returns SHAP explanation for a specific transaction ID.
     */
    public Optional<Explanation> getShadowExplanation(Long txId) {
        if (isPersistentMode()) {
            try {
                Query q = new Query(Criteria.where("transaction_id").is(txId));
                Explanation exp = shadowMongoTemplate.findOne(q, Explanation.class, "explanations");
                return Optional.ofNullable(exp);
            } catch (Exception e) {
                log.error("[ShadowService] Error querying explanation for tx '{}' from 'finguard_shadow': {}", txId, e.getMessage());
                throw new IllegalStateException("Shadow database 'finguard_shadow' is unavailable.", e);
            }
        }

        return Optional.ofNullable(fallbackExplanations.get(txId));
    }

    /**
     * Returns current status and safety constraints of the shadow evaluation path.
     */
    public Map<String, Object> getShadowStatus() {
        Map<String, Object> status = new LinkedHashMap<>();
        status.put("environment", isPersistentMode() ? "SHADOW_PERSISTENT" : "SHADOW_ISOLATED");
        status.put("modelVersion", SHADOW_MODEL_VERSION);
        status.put("datasetVersion", SHADOW_DATASET_VERSION);
        status.put("featureCount", 397);
        status.put("databaseWritesEnabled", false);
        status.put("targetDatabase", isPersistentMode() ? "finguard_shadow" : "NONE_IN_MEMORY");
        status.put("calibrationMethod", CALIBRATION_METHOD);
        status.put("isCalibrated", IS_CALIBRATED);
        status.put("safetyStatus", isPersistentMode() ? "STRICT_PERSISTENT_READ_ONLY" : "STRICT_READ_ONLY_NO_WRITES");
        status.put("mode", shadowMode);
        return status;
    }
}
