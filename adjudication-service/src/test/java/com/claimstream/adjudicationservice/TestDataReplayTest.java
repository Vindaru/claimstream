package com.claimstream.adjudicationservice;

import static org.assertj.core.api.Assertions.assertThat;

import com.claimstream.adjudication.AdjudicationEngine;
import com.claimstream.adjudication.ports.EligibilityUnavailableException;
import com.claimstream.adjudication.ports.MemberDirectory;
import com.claimstream.domain.Member;
import com.claimstream.domain.MemberId;
import com.claimstream.domain.events.ClaimReceived;
import com.claimstream.outbox.OutboxWriter;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.transaction.support.TransactionTemplate;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.utility.MountableFile;

/**
 * The 1,918 decided claims in testdata/, with the answers their author worked out separately, sent through the real
 * engine and database in the order they arrived. Status, reason, every amount and every deductible must agree.
 */
@SpringBootTest
@ActiveProfiles("sample")
@Import(TestcontainersConfiguration.class)
class TestDataReplayTest {

    private static final String OURS = " WHERE claim_id ~ '^CLM-70[0-9]{4}$'";

    @Autowired
    private PostgreSQLContainer<?> postgres;

    @Autowired
    private JdbcTemplate jdbc;

    @Autowired
    private ObjectMapper json;

    @Autowired
    private OutboxWriter outbox;

    @Autowired
    private TransactionTemplate tx;

    @Autowired
    private JdbcReferenceData reference;

    @Autowired
    private JdbcClaimHistory history;

    @Test
    void theEngineAgreesWithEveryExpectedDecision() throws Exception {
        // The intake service's two tables, which the file also fills.
        jdbc.execute("CREATE TABLE public.claims (claim_id VARCHAR(32) PRIMARY KEY, member_id VARCHAR(32),"
                + " provider_npi CHAR(10), date_of_service DATE, total_billed NUMERIC(12, 2), status VARCHAR(16),"
                + " lines JSONB, received_at TIMESTAMPTZ)");
        jdbc.execute("CREATE TABLE public.idempotency_keys (claim_id VARCHAR(32))");
        load("claimstream_test_data.sql");
        load("claimstream_test_data.sql"); // OPS-08: a second load replaces the first
        load("load_reference_data.sql");
        load("load_reference_data.sql");
        // Keep the answers, then forget everything the engine is about to work out itself.
        jdbc.execute("CREATE TABLE testdata.expected AS SELECT * FROM adjudications" + OURS);
        jdbc.update("DELETE FROM adjudications" + OURS);
        jdbc.update("DELETE FROM claim_history" + OURS);
        jdbc.update("DELETE FROM deductible_ledger WHERE member_id IN (SELECT member_id FROM testdata.members)");

        List<Map<String, Object>> claims = jdbc.queryForList("SELECT claim_id, member_id, provider_npi,"
                + " date_of_service::text AS day, lines::text AS lines FROM public.claims"
                + " JOIN testdata.expected USING (claim_id, member_id) ORDER BY received_at, claim_id");
        assertThat(claims).hasSize(1918);
        var lookupFails = new HashSet<>(jdbc.queryForList(
                "SELECT claim_id FROM testdata.claim_scenarios WHERE scenario = 'ELIGIBILITY_DOWN'", String.class));
        for (var claim : claims) {
            boolean down = lookupFails.contains((String) claim.get("claim_id"));
            var adjudicator = new ClaimAdjudicator(engine(down), jdbc, outbox);
            var event = event(claim);
            tx.executeWithoutResult(status -> adjudicator.handle(event));
        }

        assertThat(jdbc.queryForList("SELECT e.claim_id, s.scenario, e.status AS expected, a.status AS got,"
                + " e.reason_code AS expected_reason, a.reason_code AS got_reason, e.allowed, a.allowed AS got_allowed,"
                + " e.plan_pays, a.plan_pays AS got_plan, e.member_pays, a.member_pays AS got_member"
                + " FROM testdata.expected e LEFT JOIN adjudications a USING (claim_id)"
                + " JOIN testdata.claim_scenarios s USING (claim_id)"
                + " WHERE (e.status, e.reason_code, e.allowed, e.plan_pays, e.member_pays) IS DISTINCT FROM"
                + " (a.status, a.reason_code, a.allowed, a.plan_pays, a.member_pays) ORDER BY 1 LIMIT 10"))
                .as("decisions that differ").isEmpty();
        assertThat(jdbc.queryForList("SELECT m.member_id, m.deductible_met, l.applied FROM testdata.members m"
                + " LEFT JOIN deductible_ledger l ON l.member_id = m.member_id AND l.plan_year = 2026"
                + " WHERE m.deductible_met <> COALESCE(l.applied, 0) LIMIT 10"))
                .as("deductibles that differ").isEmpty();
    }

    private void load(String file) throws Exception {
        postgres.copyFileToContainer(MountableFile.forHostPath("../testdata/" + file), "/tmp/" + file);
        var result = postgres.execInContainer("psql", "-q", "-U", postgres.getUsername(), "-d",
                postgres.getDatabaseName(), "-v", "ON_ERROR_STOP=1", "-f", "/tmp/" + file);
        assertThat(result.getExitCode()).as(result.getStderr()).isZero();
    }

    private ClaimReceived event(Map<String, Object> claim) throws Exception {
        List<ClaimReceived.Line> lines = new ArrayList<>();
        for (JsonNode line : json.readTree((String) claim.get("lines"))) {
            lines.add(new ClaimReceived.Line(line.get("lineNumber").asInt(), line.get("cptCode").asText(),
                    line.get("billed").get("amount").decimalValue()));
        }
        return new ClaimReceived((String) claim.get("claim_id"), (String) claim.get("member_id"),
                (String) claim.get("provider_npi"), LocalDate.parse((String) claim.get("day")), lines);
    }

    private AdjudicationEngine engine(boolean eligibilityDown) {
        MemberDirectory members = eligibilityDown ? new Unreachable() : reference;
        return AdjudicationEngine.withStandardRules(members, reference, reference, history,
                reference.ruleSettings());
    }

    /** The eligibility system on a bad day. */
    private static final class Unreachable implements MemberDirectory {

        @Override
        public Optional<Member> find(MemberId id, LocalDate dateOfService) {
            throw new EligibilityUnavailableException("Eligibility lookup timed out for " + id);
        }

        @Override
        public void save(Member member, LocalDate dateOfService) {
            throw new IllegalStateException("A claim without a member can't change a deductible");
        }
    }
}
