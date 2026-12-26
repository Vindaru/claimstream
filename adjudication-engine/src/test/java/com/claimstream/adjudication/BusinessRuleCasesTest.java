package com.claimstream.adjudication;

import static org.assertj.core.api.Assertions.assertThat;

import com.claimstream.domain.Claim;
import com.claimstream.domain.ClaimId;
import com.claimstream.domain.ClaimLine;
import com.claimstream.domain.CoveragePeriod;
import com.claimstream.domain.Member;
import com.claimstream.domain.MemberId;
import com.claimstream.domain.Money;
import com.claimstream.domain.Npi;
import com.claimstream.domain.Plan;
import com.claimstream.domain.Provider;
import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.Set;
import java.util.stream.IntStream;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

/** The edges of each rule, by case id (docs/TEST_COVERAGE.md). One day, one cent or one service off. */
class BusinessRuleCasesTest {

    private static final LocalDate DAY = LocalDate.of(2026, 6, 15);
    private static final Npi CLINIC = new Npi("1000000001");
    private static final Npi OTHER_CLINIC = new Npi("1000000002");

    private InMemoryWorld world;
    private AdjudicationEngine engine;
    private int nextClaim = 1000;

    @BeforeEach
    void setUp() {
        world = new InMemoryWorld()
                .member(member("M-1001", "500", "460", "0.80", null)) // $40 of the deductible left
                .member(member("M-1002", "500", "500", "0.80", null))
                .member(member("M-1003", "500", "500", "0.80", LocalDate.of(2026, 6, 30)))
                .member(member("M-1004", "250", "250", "0.90", null))
                .provider(new Provider(CLINIC, "Clinic", true))
                .provider(new Provider(OTHER_CLINIC, "Other clinic", true));
        for (Npi npi : new Npi[] {CLINIC, OTHER_CLINIC}) {
            world.rate(npi, "99213", "110").rate(npi, "36415", "10").rate(npi, "80053", "40.05");
        }
        engine = AdjudicationEngine.withStandardRules(world, world, world, world,
                new RuleSettings(Set.of("99213", "36415", "80053"), 25, new BigDecimal("0.60")));
    }

    @ParameterizedTest(name = "{0}: visit on {1} -> {2}")
    @CsvSource({"ELG-04, 2026-06-30, PAID", "ELG-05, 2026-07-01, DENIED", "ELG-06, 2026-01-01, PAID",
        "ELG-07, 2025-12-31, DENIED"})
    void coverageCountsItsFirstAndLastDay(String id, LocalDate day, ClaimStatus expected) {
        AdjudicationResult result = decide("M-1003", CLINIC, day, "99213", "150");
        assertThat(result.status()).isEqualTo(expected);
        assertThat(result.reasonCode()).isEqualTo(expected == ClaimStatus.DENIED ? "COVERAGE_TERMINATED" : "");
    }

    @Test // ELG-14
    void aLeapDayIsADayLikeAnyOther() {
        assertThat(decide("M-1002", CLINIC, LocalDate.of(2028, 2, 29), "99213", "150").status())
                .isEqualTo(ClaimStatus.PAID);
    }

    @ParameterizedTest(name = "{0}")
    @CsvSource({
        "DUP-04 other order,    M-1002, 1000000001, 0, '80053,99213', 150, DENIED",
        "DUP-05 other price,    M-1002, 1000000001, 0, '99213,80053', 200, DENIED",
        "DUP-06 next day,       M-1002, 1000000001, 1, '99213,80053', 150, PAID",
        "DUP-07 other provider, M-1002, 1000000002, 0, '99213,80053', 150, PAID",
        "DUP-08 other member,   M-1004, 1000000001, 0, '99213,80053', 150, PAID"})
    void onlyTheSameVisitIsADuplicate(String id, String member, String npi, int daysLater, String codes, String billed,
                                      ClaimStatus expected) {
        assertThat(decide("M-1002", CLINIC, DAY, "99213,80053", "150").status()).isEqualTo(ClaimStatus.PAID);
        AdjudicationResult second = decide(member, new Npi(npi), DAY.plusDays(daysLater), codes, billed);
        assertThat(second.status()).isEqualTo(expected);
        assertThat(second.reasonCode()).isEqualTo(expected == ClaimStatus.DENIED ? "DUPLICATE_CLAIM" : "");
    }

    @Test // DUP-09, DUP-10
    void aClaimThatWasNotPaidDoesNotMakeTheNextOneADuplicate() {
        world.eligibilityDown(true);
        assertThat(decide("M-1002", CLINIC, DAY, "99213", "150").status()).isEqualTo(ClaimStatus.PENDED);
        world.eligibilityDown(false);
        world.member(member("M-1002", "500", "500", "0.80", DAY.minusDays(1)));
        assertThat(decide("M-1002", CLINIC, DAY, "99213", "150").status()).isEqualTo(ClaimStatus.DENIED);
        world.member(member("M-1002", "500", "500", "0.80", null));
        assertThat(decide("M-1002", CLINIC, DAY, "99213", "150").status()).isEqualTo(ClaimStatus.PAID);
        assertThat(decide("M-1002", CLINIC, DAY, "99213", "150").reasonCode()).isEqualTo("DUPLICATE_CLAIM");
    }

    @ParameterizedTest(name = "{0}: billed {1} -> allowed {2}")
    @CsvSource({"PRC-03, 110.00, 110.00", "PRC-02, 109.99, 109.99", "PRC-01, 110.01, 110.00", "PRC-11, 0.01, 0.01"})
    void neverMoreThanTheRateOrTheBill(String id, String billed, String allowed) {
        var amounts = decide("M-1002", CLINIC, DAY, "99213", billed).breakdown().orElseThrow();
        assertThat(amounts.allowed()).isEqualTo(Money.of(allowed));
        assertThat(amounts.planPays().plus(amounts.memberPays())).isEqualTo(amounts.allowed());
    }

    @Test // PRC-07
    void oneUncoveredLineDeniesTheClaimAndNamesTheLine() {
        AdjudicationResult result = decide("M-1002", CLINIC, DAY, "99213,15775", "150");
        assertThat(result.reasonCode()).isEqualTo("NOT_MEDICALLY_NECESSARY");
        assertThat(result.message()).contains("15775", "line 2");
    }

    @ParameterizedTest(name = "{0}")
    @CsvSource({
        "DED-01 under what is left, M-1001, 99213, 30,     30.00, 0.00",
        "DED-02 exactly what is left, M-1001, 99213, 40,   40.00, 0.00",
        "DED-03 crosses it,         M-1001, 99213, 110,    54.00, 56.00",
        "DED-08 half a cent,        M-1004, 80053, 40.05,  4.01,  36.04"})
    void theDeductibleComesFirstThenThePlanPaysItsShare(String id, String member, String code, String billed,
                                                        String memberPays, String planPays) {
        var amounts = decide(member, CLINIC, DAY, code, billed).breakdown().orElseThrow();
        assertThat(amounts.memberPays()).isEqualTo(Money.of(memberPays));
        assertThat(amounts.planPays()).isEqualTo(Money.of(planPays));
    }

    @Test // DED-09, DED-10
    void onlyAPaidClaimCountsTowardTheDeductible() {
        assertThat(decide("M-1001", CLINIC, DAY, "15775", "150").status()).isEqualTo(ClaimStatus.DENIED);
        assertThat(decide("M-1001", new Npi("1000000009"), DAY, "99213", "150").status()).isEqualTo(ClaimStatus.PENDED);
        assertThat(world.memberNow(new MemberId("M-1001")).deductibleRemaining()).isEqualTo(Money.of("40"));
    }

    @Test // VIS-01 to VIS-04
    void theDailyLimitCountsEveryClaimOfThatDayWhateverItsOutcome() {
        IntStream.rangeClosed(1, 24).forEach(n -> // every second one is an unknown member, so denied
                decide(n % 2 == 0 ? "M-9999" : "M-1002", CLINIC, DAY, "99213", "150"));
        assertThat(decide("M-1004", CLINIC, DAY, "99213", "150").status()).as("25th").isEqualTo(ClaimStatus.PAID);
        assertThat(decide("M-1001", CLINIC, DAY, "99213", "150").reasonCode()).as("26th")
                .isEqualTo("PROVIDER_VISIT_LIMIT");
        assertThat(decide("M-1001", CLINIC, DAY.plusDays(1), "99213", "150").status()).as("next day")
                .isEqualTo(ClaimStatus.PAID);
    }

    private AdjudicationResult decide(String member, Npi npi, LocalDate day, String codes, String billed) {
        String[] each = codes.split(",");
        var lines = IntStream.range(0, each.length)
                .mapToObj(i -> new ClaimLine(i + 1, each[i], Money.of(billed))).toList();
        return engine.adjudicate(new Claim(new ClaimId("CLM-" + nextClaim++), new MemberId(member), npi, day, lines));
    }

    private static Member member(String id, String deductible, String met, String planShare, LocalDate end) {
        return new Member(new MemberId(id), "Member " + id, new Plan("PLAN", Money.of(deductible),
                new BigDecimal(planShare)), new CoveragePeriod(LocalDate.of(2026, 1, 1), end), Money.of(met));
    }
}
