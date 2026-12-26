package com.claimstream.adjudicationservice;

import com.claimstream.adjudication.RuleSettings;
import com.claimstream.adjudication.ports.MemberDirectory;
import com.claimstream.adjudication.ports.ProviderDirectory;
import com.claimstream.adjudication.pricing.FeeSchedule;
import com.claimstream.domain.CoveragePeriod;
import com.claimstream.domain.Member;
import com.claimstream.domain.MemberId;
import com.claimstream.domain.Money;
import com.claimstream.domain.Npi;
import com.claimstream.domain.Plan;
import com.claimstream.domain.Provider;
import java.time.LocalDate;
import java.util.HashSet;
import java.util.Optional;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/**
 * Members, providers and contracted rates from Postgres (V3__reference_data.sql). Nothing is kept in memory, so a
 * changed row counts for the next claim and several instances see the same data. M6 moves members behind their own
 * eligibility service; the rules engine only knows the interfaces, so it won't notice.
 */
@Repository
public class JdbcReferenceData implements MemberDirectory, ProviderDirectory, FeeSchedule {

    // Capped at the plan's deductible, so lowering it can't leave a member with more met than there is to meet.
    private static final String MEMBER = """
            SELECT name, coverage_start, coverage_end, code, deductible, plan_share,
                   LEAST(opening + applied, deductible) AS deductible_met
            FROM (SELECT m.name, m.coverage_start, m.coverage_end, p.code,
                         COALESCE(a.deductible, p.deductible) AS deductible,
                         COALESCE(a.plan_share, p.plan_share) AS plan_share,
                         CASE WHEN m.opening_year = y.year THEN m.opening_deductible_met ELSE 0 END AS opening,
                         COALESCE(l.applied, 0) AS applied
                  FROM members m
                  CROSS JOIN (SELECT CAST(? AS INTEGER) AS year) y
                  JOIN plans p ON p.code = m.plan_code
                  LEFT JOIN LATERAL (SELECT * FROM plan_amendments WHERE plan_code = p.code AND from_year <= y.year
                                     ORDER BY from_year DESC LIMIT 1) a ON TRUE
                  LEFT JOIN deductible_ledger l ON l.member_id = m.member_id AND l.plan_year = y.year
                  WHERE m.member_id = ?) member_in_year
            """;

    private final JdbcTemplate jdbc;

    public JdbcReferenceData(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public Optional<Member> find(MemberId id, LocalDate dateOfService) {
        return jdbc.query(MEMBER, (rs, i) -> new Member(id, rs.getString("name"),
                new Plan(rs.getString("code"), new Money(rs.getBigDecimal("deductible")),
                        rs.getBigDecimal("plan_share")),
                new CoveragePeriod(rs.getObject("coverage_start", LocalDate.class),
                        rs.getObject("coverage_end", LocalDate.class)),
                new Money(rs.getBigDecimal("deductible_met"))), dateOfService.getYear(), id.value())
                .stream().findFirst();
    }

    /** Only the deductible can change here. Part of the claim's transaction, so it rolls back with the decision. */
    @Override
    public void save(Member member, LocalDate dateOfService) {
        int year = dateOfService.getYear();
        jdbc.update("INSERT INTO deductible_ledger (member_id, plan_year, applied)"
                        + " SELECT member_id, ?, GREATEST(? - CASE WHEN opening_year = ? THEN opening_deductible_met"
                        + " ELSE 0 END, 0) FROM members WHERE member_id = ?"
                        + " ON CONFLICT (member_id, plan_year) DO UPDATE SET applied = EXCLUDED.applied",
                year, member.deductibleMet().amount(), year, member.id().value());
    }

    @Override
    public Optional<Provider> find(Npi npi) {
        return jdbc.query("SELECT name, in_network FROM providers WHERE npi = ?",
                (rs, i) -> new Provider(npi, rs.getString("name"), rs.getBoolean("in_network")), npi.value())
                .stream().findFirst();
    }

    @Override
    public Optional<Money> rateFor(Npi npi, String cptCode) {
        return jdbc.query("SELECT allowed FROM fee_schedule WHERE provider_npi = ? AND cpt_code = ?",
                (rs, i) -> new Money(rs.getBigDecimal("allowed")), npi.value(), cptCode).stream().findFirst();
    }

    /** Read once, when the engine is built. */
    public RuleSettings ruleSettings() {
        var coveredCptCodes = new HashSet<>(
                jdbc.queryForList("SELECT cpt_code FROM covered_services", String.class));
        return jdbc.queryForObject("SELECT max_claims_per_provider_per_day, out_of_network_share FROM rule_settings",
                (rs, i) -> new RuleSettings(coveredCptCodes, rs.getInt(1), rs.getBigDecimal(2)));
    }
}
