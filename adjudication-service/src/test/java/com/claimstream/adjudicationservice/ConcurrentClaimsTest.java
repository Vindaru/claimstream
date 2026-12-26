package com.claimstream.adjudicationservice;

import static org.assertj.core.api.Assertions.assertThat;

import com.claimstream.domain.events.ClaimReceived;
import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import java.util.function.IntFunction;
import java.util.stream.IntStream;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

/**
 * Claims decided at the same moment. Kafka keeps one member's claims in order, but a rebalance, a replay or a second
 * instance can still put two of them side by side, and one provider's claims are always spread over members.
 */
@SpringBootTest
@ActiveProfiles("sample")
@Import(TestcontainersConfiguration.class)
class ConcurrentClaimsTest {

    @Autowired
    private ClaimAdjudicator adjudicator;

    @Autowired
    private JdbcTemplate jdbc;

    @Test // DED-16
    void theDeductibleIsTakenOnceWhenEightClaimsArriveTogether() throws Exception {
        jdbc.update("INSERT INTO plans (code, deductible, plan_share) VALUES ('RACE', 500, 0.80)");
        jdbc.update("INSERT INTO members (member_id, name, plan_code, coverage_start, opening_year) VALUES"
                + " ('M-7100', 'Ines Duarte', 'RACE', '2026-01-01', 2026)");
        together(8, n -> visit("CLM-610" + n, "M-7100", LocalDate.of(2026, 3, 1 + n)));

        // 8 x $110 = $880: $500 deductible, then 20% of $380.
        assertThat(jdbc.queryForObject("SELECT sum(member_pays) FROM adjudications WHERE member_id = 'M-7100'",
                BigDecimal.class)).isEqualByComparingTo("576");
    }

    @Test // DUP-12
    void oneVisitBilledFourTimesTogetherIsPaidOnce() throws Exception {
        together(4, n -> visit("CLM-620" + n, "M-9010", LocalDate.of(2026, 4, 1)));
        assertThat(paid("CLM-620%")).isEqualTo(1);
    }

    @Test // VIS-05
    void exactlyTwentyFiveOfTwentySixClaimsPassTheDailyLimit() throws Exception {
        together(26, n -> visit("CLM-63" + (10 + n), "M-90" + (20 + n), LocalDate.of(2026, 5, 1)));
        assertThat(paid("CLM-63%")).isEqualTo(25);
    }

    private void together(int count, IntFunction<ClaimReceived> claim) throws Exception {
        try (var threads = Executors.newFixedThreadPool(8)) {
            List<Callable<ClaimAdjudicator.Outcome>> work = IntStream.range(0, count)
                    .mapToObj(n -> (Callable<ClaimAdjudicator.Outcome>) () -> adjudicator.handle(claim.apply(n)))
                    .toList();
            for (var done : threads.invokeAll(work)) {
                assertThat(done.get()).isEqualTo(ClaimAdjudicator.Outcome.DECIDED);
            }
        }
    }

    private long paid(String ids) {
        return jdbc.queryForObject("SELECT count(*) FROM adjudications WHERE claim_id LIKE ? AND status = 'PAID'",
                Long.class, ids);
    }

    private static ClaimReceived visit(String claimId, String memberId, LocalDate day) {
        return new ClaimReceived(claimId, memberId, "1234567890", day,
                List.of(new ClaimReceived.Line(1, "99213", new BigDecimal("150.00"))));
    }
}
