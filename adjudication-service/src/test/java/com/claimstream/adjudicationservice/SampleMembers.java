package com.claimstream.adjudicationservice;

import com.claimstream.domain.CoveragePeriod;
import com.claimstream.domain.Member;
import com.claimstream.domain.MemberId;
import com.claimstream.domain.Money;
import com.claimstream.domain.Plan;
import java.math.BigDecimal;
import java.time.LocalDate;

/** Members for tests that run without a database. */
final class SampleMembers {

    private static final Plan GOLD = new Plan("GOLD-PPO", Money.of("500"), new BigDecimal("0.80"));
    private static final LocalDate START = LocalDate.of(2026, 1, 1);

    static final Member MARIA = new Member(new MemberId("M-1001"), "Maria Lopez", GOLD,
            CoveragePeriod.openFrom(START), Money.of("350"));
    static final Member JAMES = new Member(new MemberId("M-2002"), "James Chen", GOLD,
            new CoveragePeriod(START, LocalDate.of(2026, 9, 30)), Money.ZERO);

    private SampleMembers() {
    }
}
