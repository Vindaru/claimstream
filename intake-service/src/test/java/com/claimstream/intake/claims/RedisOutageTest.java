package com.claimstream.intake.claims;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.assertTimeoutPreemptively;

import java.math.BigDecimal;
import java.time.Duration;
import java.time.LocalDate;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.DockerClientFactory;
import org.testcontainers.containers.GenericContainer;

/**
 * KAF-11.
 * A real Redis that stops answering, unlike the mock in {@link RedisDownTest} that fails at once. A claim used to
 * take two minutes here. It must be accepted from Postgres alone, quickly and only once.
 */
@SpringBootTest
@DirtiesContext
class RedisOutageTest {

    private static final Duration QUICK = Duration.ofSeconds(3);
    private static final GenericContainer<?> OWN_REDIS =
            new GenericContainer<>("redis:7-alpine").withExposedPorts(6379);

    static {
        OWN_REDIS.start();
    }

    @DynamicPropertySource
    static void connect(DynamicPropertyRegistry registry) {
        // Not "extends PostgresAndRedis": its settings win over ours, and the test would talk to the healthy Redis.
        registry.add("spring.datasource.url", PostgresAndRedis.POSTGRES::getJdbcUrl);
        registry.add("spring.datasource.username", PostgresAndRedis.POSTGRES::getUsername);
        registry.add("spring.datasource.password", PostgresAndRedis.POSTGRES::getPassword);
        registry.add("spring.kafka.bootstrap-servers", PostgresAndRedis.KAFKA::getBootstrapServers);
        registry.add("spring.data.redis.host", OWN_REDIS::getHost);
        registry.add("spring.data.redis.port", () -> OWN_REDIS.getMappedPort(6379));
    }

    @Autowired
    private ClaimIntakeService intake;

    @Autowired
    private ClaimStore store;

    @Test
    void aFrozenOrStoppedRedisDoesNotHoldUpClaims() throws Exception {
        intake.submit("outage-1", visit("CLM-4201"));
        assertThat(OWN_REDIS.execInContainer("redis-cli", "exists", "idem:outage-1").getStdout().trim())
                .as("the service uses the Redis we are about to freeze").isEqualTo("1");
        var docker = DockerClientFactory.instance().client();

        docker.pauseContainerCmd(OWN_REDIS.getContainerId()).exec();
        assertTimeoutPreemptively(QUICK, () -> intake.submit("outage-2", visit("CLM-4202")));
        var retry = assertTimeoutPreemptively(QUICK, () -> intake.submit("outage-2", visit("CLM-4202")));
        assertThat(retry.replayed()).isTrue();
        docker.unpauseContainerCmd(OWN_REDIS.getContainerId()).exec();

        docker.killContainerCmd(OWN_REDIS.getContainerId()).exec();
        assertTimeoutPreemptively(QUICK, () -> intake.submit("outage-3", visit("CLM-4203")));
        assertThat(store.countClaims("CLM-4202")).isEqualTo(1);
        assertThat(store.countClaims("CLM-4203")).isEqualTo(1);
    }

    private static ClaimRequest visit(String claimId) {
        return new ClaimRequest(claimId, "M-1001", "1234567890", LocalDate.of(2026, 10, 20),
                List.of(new ClaimRequest.Line(1, "99213", new BigDecimal("150.00"))));
    }
}
