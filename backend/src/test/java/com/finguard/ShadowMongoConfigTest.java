package com.finguard;

import com.finguard.config.ShadowMongoConfig;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

/**
 * Unit tests verifying fail-closed validation guards in ShadowMongoConfig.
 */
public class ShadowMongoConfigTest {

    @Test
    @DisplayName("Safety Guard: Production database 'finguard' is strictly rejected")
    public void testProductionDatabaseNameRejected() {
        IllegalStateException ex = assertThrows(IllegalStateException.class, () ->
                ShadowMongoConfig.validateShadowConfiguration("mongodb://localhost:27017/finguard", "finguard")
        );
        assertTrue(ex.getMessage().contains("cannot resolve to production 'finguard'"));
    }

    @Test
    @DisplayName("Safety Guard: Missing or empty shadow database name is rejected")
    public void testEmptyDatabaseNameRejected() {
        assertThrows(IllegalStateException.class, () ->
                ShadowMongoConfig.validateShadowConfiguration("mongodb://localhost:27017/finguard_shadow", "")
        );
        assertThrows(IllegalStateException.class, () ->
                ShadowMongoConfig.validateShadowConfiguration("mongodb://localhost:27017/finguard_shadow", null)
        );
    }

    @Test
    @DisplayName("Safety Guard: Non-shadow database name is rejected")
    public void testNonShadowDatabaseRejected() {
        IllegalStateException ex = assertThrows(IllegalStateException.class, () ->
                ShadowMongoConfig.validateShadowConfiguration("mongodb://localhost:27017/other_db", "other_db")
        );
        assertTrue(ex.getMessage().contains("must be exactly 'finguard_shadow'"));
    }

    @Test
    @DisplayName("Safety Guard: URI specifying production 'finguard' is rejected")
    public void testUriTargetingProductionRejected() {
        IllegalStateException ex = assertThrows(IllegalStateException.class, () ->
                ShadowMongoConfig.validateShadowConfiguration("mongodb://localhost:27017/finguard", "finguard_shadow")
        );
        assertTrue(ex.getMessage().contains("cannot be production 'finguard'") || ex.getMessage().contains("does not match"));
    }

    @Test
    @DisplayName("Safety Guard: Inconsistent URI database and configured database is rejected")
    public void testInconsistentUriDatabaseRejected() {
        IllegalStateException ex = assertThrows(IllegalStateException.class, () ->
                ShadowMongoConfig.validateShadowConfiguration("mongodb://localhost:27017/finguard_other", "finguard_shadow")
        );
        assertTrue(ex.getMessage().contains("Inconsistent shadow configuration"));
    }

    @Test
    @DisplayName("Safety Guard: Valid shadow database 'finguard_shadow' is accepted")
    public void testValidShadowConfigurationAccepted() {
        assertDoesNotThrow(() ->
                ShadowMongoConfig.validateShadowConfiguration("mongodb://localhost:27017/finguard_shadow", "finguard_shadow")
        );
        assertDoesNotThrow(() ->
                ShadowMongoConfig.validateShadowConfiguration("mongodb://localhost:27017/", "finguard_shadow")
        );
    }
}
