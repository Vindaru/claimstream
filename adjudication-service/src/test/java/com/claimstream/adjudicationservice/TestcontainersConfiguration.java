package com.claimstream.adjudicationservice;

import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.testcontainers.service.connection.ServiceConnection;
import org.springframework.context.annotation.Bean;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.kafka.KafkaContainer;

/**
 * Postgres and Kafka as Spring beans, so the Spring context owns their lifecycle.
 *
 * <p>Why beans and not static {@code @Container} fields: the JUnit Testcontainers extension stops static
 * containers when the test class ends, but Spring caches the context and only closes it from a JVM shutdown
 * hook. By then Postgres and Kafka are gone, so the shutdown hangs: the outbox relay waits 30 s for a database
 * connection and the producer keeps retrying a dead broker, and Surefire kills the fork after 30 s. As beans,
 * the containers stop when the context closes, after the listeners, the relay, the Kafka clients and the
 * connection pool that depend on them.
 */
@TestConfiguration(proxyBeanMethods = false)
class TestcontainersConfiguration {

    @Bean
    @ServiceConnection
    PostgreSQLContainer<?> postgres() {
        return new PostgreSQLContainer<>("postgres:16-alpine");
    }

    @Bean
    @ServiceConnection
    KafkaContainer kafka() {
        return new KafkaContainer("apache/kafka:3.9.1");
    }
}
