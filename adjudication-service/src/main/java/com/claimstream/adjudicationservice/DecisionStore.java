package com.claimstream.adjudicationservice;

import java.math.BigDecimal;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Optional;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** Reads saved verdicts. Read-only: decisions are written only by {@link ClaimAdjudicator}. */
@Repository
public class DecisionStore {

    /**
     * One saved verdict. Amounts are null unless the claim was paid; reasonCode is empty for a paid claim.
     * duplicateOf is the paid claim that a DUPLICATE_CLAIM denial repeats, otherwise null.
     * nextStep is what the member can do about it, if the plan says so.
     */
    public record Decision(String claimId, String memberId, String status, String reasonCode, String message,
                           BigDecimal allowed, BigDecimal planPays, BigDecimal memberPays,
                           OffsetDateTime adjudicatedAt, LocalDate dateOfService, String duplicateOf,
                           String nextStep) {
    }

    private static final int MOST_RECENT = 10;

    // claim_history has what the duplicate rule compared: same member, provider, date and services, already paid.
    private static final String SELECT = """
            SELECT a.claim_id, a.member_id, a.status, a.reason_code, a.message, a.allowed, a.plan_pays, a.member_pays,
                   a.adjudicated_at, h.date_of_service, original.claim_id AS duplicate_of, r.next_step
            FROM adjudications a
            LEFT JOIN claim_history h ON h.claim_id = a.claim_id
            LEFT JOIN reason_codes r ON r.code = a.reason_code
            LEFT JOIN claim_history original ON a.reason_code = 'DUPLICATE_CLAIM' AND original.status = 'PAID'
                 AND original.member_id = h.member_id AND original.provider_npi = h.provider_npi
                 AND original.date_of_service = h.date_of_service AND original.cpt_codes = h.cpt_codes
            """;

    private final JdbcTemplate jdbc;

    public DecisionStore(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Optional<Decision> find(String claimId) {
        return jdbc.query(SELECT + "WHERE a.claim_id = ?", DecisionStore::row, claimId).stream().findFirst();
    }

    /** The member's latest decisions, newest first. */
    public List<Decision> forMember(String memberId) {
        return jdbc.query(SELECT + "WHERE a.member_id = ? ORDER BY a.adjudicated_at DESC, a.claim_id DESC LIMIT "
                + MOST_RECENT, DecisionStore::row, memberId);
    }

    private static Decision row(ResultSet rs, int i) throws SQLException {
        return new Decision(rs.getString("claim_id"), rs.getString("member_id"), rs.getString("status"),
                rs.getString("reason_code"), rs.getString("message"), rs.getBigDecimal("allowed"),
                rs.getBigDecimal("plan_pays"), rs.getBigDecimal("member_pays"),
                rs.getObject("adjudicated_at", OffsetDateTime.class),
                rs.getObject("date_of_service", LocalDate.class), rs.getString("duplicate_of"),
                rs.getString("next_step"));
    }
}
