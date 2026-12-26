package com.claimstream.adjudicationservice;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

import com.claimstream.adjudication.RuleSettings;
import com.claimstream.adjudication.ports.MemberDirectory;
import com.claimstream.domain.Member;
import com.claimstream.domain.MemberId;
import com.claimstream.domain.Money;
import com.claimstream.domain.events.ClaimReceived;
import com.claimstream.domain.events.Topics;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.math.BigDecimal;
import java.time.Duration;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.kafka.KafkaContainer;

/**
 * The whole M5 consumer path against real Kafka and Postgres: event in, rules run, verdict saved,
 * verdict event out. Then the three things that go wrong in real life: the same event twice, an event that
 * breaks a rule, and a message that isn't even JSON.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = "spring.datasource.hikari.connection-timeout=1000") // an outage test shouldn't wait 30 s
@ActiveProfiles("sample") // Maria, James and the clinics
@Import(TestcontainersConfiguration.class)
class AdjudicationFlowTest {

    private static final Duration WAIT = Duration.ofSeconds(30);
    private static final LocalDate DAY = LocalDate.of(2026, 10, 20);

    @Autowired
    private KafkaContainer kafka;

    @Autowired
    private KafkaTemplate<String, String> producer;

    @Autowired
    private JdbcTemplate jdbc;

    @Autowired
    private ObjectMapper json;

    @Autowired
    private DecisionStore decisions;

    @Autowired
    private MemberDirectory members;

    @Autowired
    private TestRestTemplate http;

    @Autowired
    private PostgreSQLContainer<?> postgres;

    @Test
    void mariasOfficeVisitIsPaidAndAnnounced() throws Exception {
        send(officeVisit("CLM-5001", "M-1001"));

        await().atMost(WAIT).until(() -> status("CLM-5001") != null);
        assertThat(status("CLM-5001")).isEqualTo("PAID");
        // Allowed $110, all of it toward Maria's deductible ($350 of $500 met): the plan pays $0.
        Map<String, Object> row = jdbc.queryForMap(
                "SELECT allowed, plan_pays, member_pays FROM adjudications WHERE claim_id = 'CLM-5001'");
        assertThat((BigDecimal) row.get("allowed")).isEqualByComparingTo("110");
        assertThat((BigDecimal) row.get("plan_pays")).isEqualByComparingTo("0");
        assertThat((BigDecimal) row.get("member_pays")).isEqualByComparingTo("110");

        assertThat(readUntilFound(Topics.CLAIMS_ADJUDICATED, "CLM-5001").value()).contains("PAID");

        // Nothing is kept in memory, so this is also what a restarted service sees: $350 + $110 met, $40 left.
        Member maria = members.find(new MemberId("M-1001"), DAY).orElseThrow();
        assertThat(maria.deductibleRemaining()).isEqualTo(Money.of("40"));
    }

    @Test
    void aDuplicateNamesTheClaimItRepeats() throws Exception {
        send(officeVisit("CLM-5301", "M-9003"));
        send(officeVisit("CLM-5302", "M-9003")); // same key, so decided second

        await().atMost(WAIT).until(() -> status("CLM-5302") != null);
        DecisionStore.Decision second = decisions.find("CLM-5302").orElseThrow();
        assertThat(second.reasonCode()).isEqualTo("DUPLICATE_CLAIM");
        assertThat(second.duplicateOf()).isEqualTo("CLM-5301");
        assertThat(second.dateOfService()).isEqualTo(LocalDate.of(2026, 10, 20));
        assertThat(decisions.find("CLM-5301").orElseThrow().duplicateOf()).isNull();
        assertThat(decisions.forMember("M-9003")).extracting(DecisionStore.Decision::claimId)
                .containsExactly("CLM-5302", "CLM-5301"); // newest first
        assertThat(decisions.forMember("M-9999")).isEmpty();
    }

    @Test
    void aMemberAddedOrChangedInTheDatabaseCountsForTheNextClaim() throws Exception {
        jdbc.update("INSERT INTO plans (code, deductible, plan_share) VALUES ('SILVER-HMO', 100, 0.70)");
        jdbc.update("INSERT INTO members (member_id, name, plan_code, coverage_start, opening_year) VALUES"
                + " ('M-7001', 'Nadia Karim', 'SILVER-HMO', '2026-01-01', 2026)");
        send(officeVisit("CLM-5401", "M-7001"));

        await().atMost(WAIT).until(() -> status("CLM-5401") != null);
        DecisionStore.Decision paid = decisions.find("CLM-5401").orElseThrow();
        assertThat(paid.memberPays()).isEqualByComparingTo("103"); // $100 deductible + 30% of $10

        jdbc.update("UPDATE members SET coverage_end = '2026-09-30' WHERE member_id = 'M-7001'");
        send(officeVisit("CLM-5402", "M-7001"));
        await().atMost(WAIT).until(() -> status("CLM-5402") != null);
        DecisionStore.Decision denied = decisions.find("CLM-5402").orElseThrow();
        assertThat(denied.reasonCode()).isEqualTo("COVERAGE_TERMINATED");
        assertThat(denied.nextStep()).contains("180 days");
    }

    @Test
    void aLowerPlanDeductibleDoesNotBreakAMemberWhoAlreadyMetMore() {
        jdbc.update("INSERT INTO plans (code, deductible, plan_share) VALUES ('CUT', 50, 0.80)");
        jdbc.update("INSERT INTO members (member_id, name, plan_code, coverage_start, opening_year, "
                + "opening_deductible_met) VALUES ('M-7002', 'Omar Reyes', 'CUT', '2026-01-01', 2026, 80)");
        assertThat(members.find(new MemberId("M-7002"), DAY).orElseThrow().deductibleRemaining()).isEqualTo(Money.ZERO);
    }

    @Test
    void theRuleSettingsComeFromTheDatabase() {
        RuleSettings settings = new JdbcReferenceData(jdbc).ruleSettings();
        assertThat(settings.maxClaimsPerProviderPerDay()).isEqualTo(25);
        assertThat(settings.outOfNetworkShare()).isEqualByComparingTo("0.60");
        assertThat(settings.coveredCptCodes()).contains("99213");
    }

    @Test
    void aNewYearStartsANewDeductible() throws Exception {
        // This member has met the 2026 deductible. The 2027 amendment: $750, by date of service.
        send(officeVisit("CLM-5501", "M-9005", LocalDate.of(2026, 12, 30)));
        send(officeVisit("CLM-5502", "M-9005", LocalDate.of(2027, 1, 5)));
        send(officeVisit("CLM-5503", "M-9005", LocalDate.of(2026, 12, 31))); // sent late, still 2026

        await().atMost(WAIT).until(() -> status("CLM-5503") != null);
        assertThat(decisions.find("CLM-5501").orElseThrow().memberPays()).isEqualByComparingTo("22");
        assertThat(decisions.find("CLM-5502").orElseThrow().memberPays()).isEqualByComparingTo("110");
        assertThat(decisions.find("CLM-5503").orElseThrow().memberPays()).isEqualByComparingTo("22");
        String url = "/api/v1/members/M-9005/benefits?on=";
        assertThat(get(url + "2027-02-01")).contains("\"planYear\":2027", "\"deductibleRemaining\":640");
        assertThat(get(url + "2026-12-31")).contains("\"planYear\":2026", "\"deductibleRemaining\":0");
    }

    @Test
    void claimsSentDuringADatabaseOutageAreDecidedAfterIt() throws Exception {
        String db = postgres.getDatabaseName();
        asAdmin("ALTER DATABASE " + db + " ALLOW_CONNECTIONS false");
        asAdmin("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '" + db + "'");
        try {
            send(officeVisit("CLM-5601", "M-9006"));
            Thread.sleep(8_000); // three tries take about 4 s: long enough to have given up
        } finally {
            asAdmin("ALTER DATABASE " + db + " ALLOW_CONNECTIONS true");
        }
        await().atMost(WAIT).ignoreExceptions().until(() -> status("CLM-5601") != null);
        assertThat(status("CLM-5601")).isEqualTo("PAID");
    }

    @Test
    void deadLettersCanBeSentThroughAgain() throws Exception {
        ClaimReceived stranded = officeVisit("CLM-5701", "M-9007");
        producer.send(Topics.CLAIMS_RECEIVED_DLT, "M-9007", json.writeValueAsString(stranded)).get();

        assertThat(replayAs("reviewer").getStatusCode().value()).isEqualTo(403);
        assertThat(replayAs("service").getBody()).contains("\"replayed\":");
        await().atMost(WAIT).until(() -> status("CLM-5701") != null);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM adjudications WHERE claim_id = 'CLM-5701'",
                Integer.class)).isEqualTo(1);
    }

    private ResponseEntity<String> replayAs(String role) throws Exception {
        return http.exchange("/api/v1/dead-letters/replay", HttpMethod.POST, signedIn(role), String.class);
    }

    private String get(String url) throws Exception {
        return http.exchange(url, HttpMethod.GET, signedIn("service"), String.class).getBody();
    }

    private static HttpEntity<Void> signedIn(String role) throws Exception {
        HttpHeaders headers = new HttpHeaders();
        headers.setBearerAuth(TestTokens.of(role, Map.of()));
        return new HttpEntity<>(headers);
    }

    private void asAdmin(String sql) throws Exception {
        var result = postgres.execInContainer("psql", "-U", postgres.getUsername(), "-d", "template1", "-c", sql);
        assertThat(result.getExitCode()).as(result.getStderr()).isZero();
    }

    @Test // KAF-07
    void oneMembersClaimsAreDecidedInTheOrderTheyWereSent() throws Exception {
        for (int n = 1; n <= 5; n++) {
            send(officeVisit("CLM-580" + n, "M-9008", LocalDate.of(2026, 8, n)));
        }
        await().atMost(WAIT).until(() -> status("CLM-5805") != null);
        assertThat(jdbc.queryForList("SELECT claim_id FROM adjudications WHERE member_id = 'M-9008'"
                + " ORDER BY adjudicated_at", String.class))
                .containsExactly("CLM-5801", "CLM-5802", "CLM-5803", "CLM-5804", "CLM-5805");
    }

    @Test // KAF-10
    void aMessageWithoutAMemberGoesToTheDeadLetters() throws Exception {
        String event = json.writeValueAsString(officeVisit("CLM-5901", "M-9009")).replace("\"M-9009\"", "null");
        producer.send(Topics.CLAIMS_RECEIVED, "M-9009", event).get();
        assertThat(readUntilFound(Topics.CLAIMS_RECEIVED_DLT, "CLM-5901")).isNotNull();
        assertThat(status("CLM-5901")).isNull();
    }

    @Test
    void lapsedMemberIsDenied() throws Exception {
        send(officeVisit("CLM-5003", "M-2002"));

        await().atMost(WAIT).until(() -> status("CLM-5003") != null);
        assertThat(status("CLM-5003")).isEqualTo("DENIED");
        assertThat(jdbc.queryForObject("SELECT reason_code FROM adjudications WHERE claim_id = 'CLM-5003'",
                String.class)).isEqualTo("COVERAGE_TERMINATED");
    }

    @Test
    void sameEventDeliveredTwiceIsDecidedOnce() throws Exception {
        ClaimReceived event = officeVisit("CLM-5201", "M-9001");
        send(event);
        send(event); // what at-least-once delivery looks like

        await().atMost(WAIT).until(() -> status("CLM-5201") != null);
        // Give the second copy time to arrive and be skipped.
        await().pollDelay(Duration.ofSeconds(2)).atMost(WAIT).until(() -> true);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM adjudications WHERE claim_id = 'CLM-5201'",
                Integer.class)).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM outbox WHERE payload->>'claimId' = 'CLM-5201'",
                Integer.class)).as("one verdict event, not two").isEqualTo(1);
    }

    @Test
    void poisonMessageGoesToTheDeadLetterTopicAndTheNextClaimStillFlows() throws Exception {
        producer.send(Topics.CLAIMS_RECEIVED, "M-9002", "this is not json").get();
        send(officeVisit("CLM-5202", "M-9002")); // same key = same partition, right behind the poison pill

        assertThat(readUntilFound(Topics.CLAIMS_RECEIVED_DLT, "this is not json")).isNotNull();
        await().atMost(WAIT).until(() -> status("CLM-5202") != null);
        assertThat(status("CLM-5202")).isEqualTo("PAID");
    }

    private void send(ClaimReceived event) throws Exception {
        producer.send(Topics.CLAIMS_RECEIVED, event.memberId(), json.writeValueAsString(event)).get();
    }

    private String status(String claimId) {
        List<String> rows = jdbc.queryForList("SELECT status FROM adjudications WHERE claim_id = ?", String.class,
                claimId);
        return rows.isEmpty() ? null : rows.get(0);
    }

    private static ClaimReceived officeVisit(String claimId, String memberId) {
        return officeVisit(claimId, memberId, DAY);
    }

    private static ClaimReceived officeVisit(String claimId, String memberId, LocalDate day) {
        return new ClaimReceived(claimId, memberId, "1234567890", day,
                List.of(new ClaimReceived.Line(1, "99213", new BigDecimal("150.00"))));
    }

    private ConsumerRecord<String, String> readUntilFound(String topic, String text) {
        Map<String, Object> config = Map.of(
                ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, kafka.getBootstrapServers(),
                ConsumerConfig.GROUP_ID_CONFIG, "test-" + UUID.randomUUID(),
                ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "earliest");
        try (var consumer = new KafkaConsumer<>(config, new StringDeserializer(), new StringDeserializer())) {
            consumer.subscribe(List.of(topic));
            List<ConsumerRecord<String, String>> seen = new ArrayList<>();
            long deadline = System.currentTimeMillis() + WAIT.toMillis();
            while (System.currentTimeMillis() < deadline) {
                consumer.poll(Duration.ofMillis(500)).forEach(seen::add);
                var match = seen.stream().filter(r -> r.value().contains(text)).findFirst();
                if (match.isPresent()) {
                    return match.get();
                }
            }
            throw new AssertionError("Nothing containing '" + text + "' on " + topic);
        }
    }
}
