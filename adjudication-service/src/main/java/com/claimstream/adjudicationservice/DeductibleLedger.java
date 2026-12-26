package com.claimstream.adjudicationservice;

import com.claimstream.domain.MemberId;
import com.claimstream.domain.Money;
import java.util.Optional;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/**
 * What a member's paid claims have added to their deductible, on top of the starting amount in {@link ReferenceData}.
 * In Postgres, so it survives a restart, and rolls back together with a decision that fails.
 */
@Repository
public class DeductibleLedger {

    private final JdbcTemplate jdbc;

    public DeductibleLedger(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    /** Empty if none of the member's claims has touched the deductible. */
    public Optional<Money> applied(MemberId id) {
        return jdbc.query("SELECT applied FROM deductible_ledger WHERE member_id = ?",
                (rs, i) -> new Money(rs.getBigDecimal("applied")), id.value()).stream().findFirst();
    }

    /** Replaces the total. Claims of one member arrive in order (same Kafka key), so no update is lost. */
    public void save(MemberId id, Money applied) {
        jdbc.update("INSERT INTO deductible_ledger (member_id, applied) VALUES (?, ?)"
                + " ON CONFLICT (member_id) DO UPDATE SET applied = EXCLUDED.applied", id.value(), applied.amount());
    }
}
