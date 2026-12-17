package com.claimstream.adjudicationservice;

import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Optional;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** Reads saved verdicts. Read-only: decisions are written only by {@link ClaimAdjudicator}. */
@Repository
public class DecisionStore {

    /** One saved verdict. Amounts are null unless the claim was paid; reasonCode is empty for a paid claim. */
    public record Decision(String claimId, String memberId, String status, String reasonCode, String message,
                           BigDecimal allowed, BigDecimal planPays, BigDecimal memberPays,
                           OffsetDateTime adjudicatedAt) {
    }

    private final JdbcTemplate jdbc;

    public DecisionStore(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Optional<Decision> find(String claimId) {
        List<Decision> rows = jdbc.query("SELECT claim_id, member_id, status, reason_code, message, allowed,"
                        + " plan_pays, member_pays, adjudicated_at FROM adjudications WHERE claim_id = ?",
                (rs, i) -> new Decision(rs.getString("claim_id"), rs.getString("member_id"), rs.getString("status"),
                        rs.getString("reason_code"), rs.getString("message"), rs.getBigDecimal("allowed"),
                        rs.getBigDecimal("plan_pays"), rs.getBigDecimal("member_pays"),
                        rs.getObject("adjudicated_at", OffsetDateTime.class)),
                claimId);
        return rows.stream().findFirst();
    }
}
