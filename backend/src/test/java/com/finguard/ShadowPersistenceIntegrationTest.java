package com.finguard;

import com.finguard.security.JwtTokenProvider;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.servlet.MockMvc;

import java.util.List;

import static org.hamcrest.Matchers.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/**
 * Phase 7B Integration Test: Verifies Spring Boot read-only access to
 * persisted shadow evaluation records in 'finguard_shadow'.
 */
@SpringBootTest
@AutoConfigureMockMvc
@TestPropertySource(properties = {
        "finguard.shadow.mode=persistent",
        "finguard.shadow.mongodb.database=finguard_shadow"
})
@SuppressWarnings("null")
public class ShadowPersistenceIntegrationTest {

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private JwtTokenProvider tokenProvider;

    private String analystToken;

    @BeforeEach
    public void setUp() {
        analystToken = "Bearer " + tokenProvider.generateToken("analyst", List.of("ROLE_ANALYST"));
    }

    @Test
    @DisplayName("Shadow Persistence: GET /api/shadow/status reflects persistent mode and target finguard_shadow")
    public void testPersistentShadowStatus() throws Exception {
        mockMvc.perform(get("/api/shadow/status")
                .header("Authorization", analystToken)
                .contentType(MediaType.APPLICATION_JSON))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.environment", is("SHADOW_PERSISTENT")))
                .andExpect(jsonPath("$.targetDatabase", is("finguard_shadow")))
                .andExpect(jsonPath("$.databaseWritesEnabled", is(false)))
                .andExpect(jsonPath("$.calibrationMethod", is("NONE_RAW_MIRROR")))
                .andExpect(jsonPath("$.isCalibrated", is(false)))
                .andExpect(jsonPath("$.safetyStatus", is("STRICT_PERSISTENT_READ_ONLY")));
    }

    @Test
    @DisplayName("Shadow Persistence: GET /api/shadow/summary reads persisted batch metadata from finguard_shadow")
    public void testPersistentShadowSummary() throws Exception {
        mockMvc.perform(get("/api/shadow/summary")
                .header("Authorization", analystToken)
                .contentType(MediaType.APPLICATION_JSON))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.totalTransactionsScored", is(20)))
                .andExpect(jsonPath("$.totalAlerts", is(2)))
                .andExpect(jsonPath("$.batchInfo.batchId", is("SHADOW-PHASE7B-TEST-0001")))
                .andExpect(jsonPath("$.batchInfo.modelVersion", is("XGBoost-v3.0-behavioural-397")))
                .andExpect(jsonPath("$.batchInfo.calibration_method", is("NONE_RAW_MIRROR")))
                .andExpect(jsonPath("$.batchInfo.is_calibrated", is(false)));
    }

    @Test
    @DisplayName("Shadow Persistence: GET /api/shadow/alerts queries persisted alerts in finguard_shadow")
    public void testPersistentShadowAlerts() throws Exception {
        mockMvc.perform(get("/api/shadow/alerts")
                .header("Authorization", analystToken)
                .contentType(MediaType.APPLICATION_JSON))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.totalElements", is(2)))
                .andExpect(jsonPath("$.content", hasSize(2)))
                .andExpect(jsonPath("$.content[0].batchId", is("SHADOW-PHASE7B-TEST-0001")))
                .andExpect(jsonPath("$.content[0].status", is("NEW")));
    }

    @Test
    @DisplayName("Shadow Persistence: GET /api/shadow/risk-distribution reconciles with persisted 20 transactions")
    public void testPersistentShadowRiskDistribution() throws Exception {
        mockMvc.perform(get("/api/shadow/risk-distribution")
                .header("Authorization", analystToken)
                .contentType(MediaType.APPLICATION_JSON))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$", hasSize(3)))
                .andExpect(jsonPath("$[0].level", is("LOW")))
                .andExpect(jsonPath("$[0].count", is(18)))
                .andExpect(jsonPath("$[1].level", is("MEDIUM")))
                .andExpect(jsonPath("$[1].count", is(1)))
                .andExpect(jsonPath("$[2].level", is("HIGH")))
                .andExpect(jsonPath("$[2].count", is(1)));
    }

    @Test
    @DisplayName("Shadow Persistence: GET /api/shadow/transactions/{txId}/explanation reads persisted TreeSHAP decomposition")
    public void testPersistentShadowExplanation() throws Exception {
        mockMvc.perform(get("/api/shadow/transactions/3459432/explanation")
                .header("Authorization", analystToken)
                .contentType(MediaType.APPLICATION_JSON))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.transactionId", is(3459432)))
                .andExpect(jsonPath("$.batchId", is("SHADOW-PHASE7B-TEST-0001")))
                .andExpect(jsonPath("$.topFactors", hasSize(greaterThan(0))))
                .andExpect(jsonPath("$.positiveDrivers", hasSize(greaterThanOrEqualTo(0))))
                .andExpect(jsonPath("$.negativeDrivers", hasSize(greaterThanOrEqualTo(0))))
                .andExpect(jsonPath("$.primaryRiskDriver", notNullValue()));
    }
}
