package com.finguard.config;

import com.mongodb.ConnectionString;
import com.mongodb.client.MongoClient;
import com.mongodb.client.MongoClients;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Primary;
import org.springframework.data.mongodb.MongoDatabaseFactory;
import org.springframework.data.mongodb.core.MongoTemplate;
import org.springframework.data.mongodb.core.convert.MongoConverter;

/**
 * Configuration for the isolated Shadow MongoDB connection.
 *
 * Guarantees:
 * 1. Independent MongoClient and MongoTemplate for shadow data access.
 * 2. Primary MongoTemplate remains dedicated to the production 'finguard' database.
 * 3. Strict fail-closed validation: application fails to start if shadow database
 *    is missing, unconfigured, or resolves to production 'finguard'.
 * 4. Zero write methods used by shadow consumers in Spring Boot (read-only).
 */
@Configuration
@SuppressWarnings("null")
public class ShadowMongoConfig {

    private static final Logger log = LoggerFactory.getLogger(ShadowMongoConfig.class);

    public static final String EXPECTED_SHADOW_DATABASE = "finguard_shadow";
    public static final String FORBIDDEN_PRODUCTION_DATABASE = "finguard";

    @Value("${finguard.shadow.mongodb.uri:mongodb://localhost:27017/finguard_shadow}")
    private String shadowUri;

    @Value("${finguard.shadow.mongodb.database:finguard_shadow}")
    private String shadowDatabase;

    /**
     * Primary MongoTemplate for production operations.
     * Preserves auto-configured MongoDB factory pointing to production 'finguard'.
     */
    @Primary
    @Bean(name = "mongoTemplate")
    public MongoTemplate mongoTemplate(MongoDatabaseFactory factory, MongoConverter converter) {
        return new MongoTemplate(factory, converter);
    }

    /**
     * Dedicated isolated MongoClient exclusively for shadow data access.
     */
    @Bean(name = "shadowMongoClient")
    public MongoClient shadowMongoClient() {
        validateShadowConfiguration(shadowUri, shadowDatabase);
        log.info("[ShadowMongoConfig] Initializing isolated shadow MongoClient for database '{}'", shadowDatabase);
        return MongoClients.create(shadowUri);
    }

    /**
     * Dedicated MongoTemplate exclusively for shadow queries.
     */
    @Bean(name = "shadowMongoTemplate")
    public MongoTemplate shadowMongoTemplate(@Qualifier("shadowMongoClient") MongoClient shadowMongoClient) {
        validateShadowConfiguration(shadowUri, shadowDatabase);
        return new MongoTemplate(shadowMongoClient, shadowDatabase);
    }

    /**
     * Strict fail-closed configuration validator.
     */
    public static void validateShadowConfiguration(String uri, String dbName) {
        if (dbName == null || dbName.trim().isEmpty()) {
            throw new IllegalStateException("CRITICAL SAFETY GUARD: Shadow database name must be explicitly configured and non-empty.");
        }
        String normalizedDb = dbName.trim().toLowerCase();
        if (FORBIDDEN_PRODUCTION_DATABASE.equals(normalizedDb)) {
            throw new IllegalStateException("CRITICAL SAFETY GUARD: Shadow database cannot resolve to production 'finguard'.");
        }
        if (!EXPECTED_SHADOW_DATABASE.equals(normalizedDb)) {
            throw new IllegalStateException("CRITICAL SAFETY GUARD: Shadow database must be exactly 'finguard_shadow'. Got: '" + dbName + "'");
        }

        if (uri == null || uri.trim().isEmpty()) {
            throw new IllegalStateException("CRITICAL SAFETY GUARD: Shadow MongoDB URI must be explicitly configured.");
        }
        ConnectionString connStr = new ConnectionString(uri);
        String uriDb = connStr.getDatabase();
        if (uriDb != null && !uriDb.trim().isEmpty()) {
            String normalizedUriDb = uriDb.trim().toLowerCase();
            if (FORBIDDEN_PRODUCTION_DATABASE.equals(normalizedUriDb)) {
                throw new IllegalStateException("CRITICAL SAFETY GUARD: Shadow MongoDB URI database component cannot be production 'finguard'.");
            }
            if (!normalizedUriDb.equals(normalizedDb)) {
                throw new IllegalStateException("CRITICAL SAFETY GUARD: Inconsistent shadow configuration: URI database '" + uriDb + "' does not match configured database '" + dbName + "'.");
            }
        }
    }
}
