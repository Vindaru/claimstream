package com.claimstream.adjudicationservice;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import org.flywaydb.core.Flyway;
import org.flywaydb.core.api.configuration.FluentConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.testcontainers.containers.PostgreSQLContainer;

/** OPS-07: a database with claims in it is upgraded, and every member keeps the deductible they have met. */
class PlanYearUpgradeTest {

    @Test
    void whatMembersHaveMetIsKeptAndSplitByYear() {
        try (var postgres = new PostgreSQLContainer<>("postgres:16-alpine")) {
            postgres.start();
            var db = new DriverManagerDataSource(postgres.getJdbcUrl() + "&currentSchema=adjudication",
                    postgres.getUsername(), postgres.getPassword());
            var jdbc = new JdbcTemplate(db);
            flyway(db).target("3").load().migrate();
            jdbc.update("INSERT INTO plans VALUES ('GOLD', 500, 0.80)");
            jdbc.update("INSERT INTO members (member_id, name, plan_code, coverage_start) VALUES"
                    + " ('M-1', 'One Year', 'GOLD', '2026-01-01'), ('M-2', 'Two Years', 'GOLD', '2026-01-01')");
            paid(jdbc, "CLM-0001", "M-1", "2026-03-01", 110, 0);
            paid(jdbc, "CLM-0002", "M-2", "2026-12-20", 450, 0);
            paid(jdbc, "CLM-0003", "M-2", "2027-01-10", 150, 80); // $50 to the deductible, 80% of $100
            // M-1's total was corrected by hand once; one year of claims, so the upgrade must not recalculate it.
            jdbc.update("INSERT INTO deductible_ledger VALUES ('M-1', 100), ('M-2', 500)");

            flyway(db).load().migrate();

            assertThat(applied(jdbc, "M-1", 2026)).isEqualByComparingTo("100");
            assertThat(applied(jdbc, "M-2", 2026)).isEqualByComparingTo("450");
            assertThat(applied(jdbc, "M-2", 2027)).isEqualByComparingTo("50");
        }
    }

    private static FluentConfiguration flyway(DriverManagerDataSource db) {
        return Flyway.configure().dataSource(db).schemas("adjudication").defaultSchema("adjudication");
    }

    private static void paid(JdbcTemplate jdbc, String claim, String member, String day, int allowed, int planPays) {
        jdbc.update("INSERT INTO adjudications (claim_id, member_id, status, reason_code, message, allowed, plan_pays,"
                + " member_pays) VALUES (?, ?, 'PAID', '', '', ?, ?, ?)", claim, member, allowed, planPays,
                allowed - planPays);
        jdbc.update("INSERT INTO claim_history VALUES (?, ?, '1234567890', ?::date, '99213', 'PAID')", claim, member,
                day);
    }

    private static BigDecimal applied(JdbcTemplate jdbc, String member, int year) {
        return jdbc.queryForObject("SELECT applied FROM deductible_ledger WHERE member_id = ? AND plan_year = ?",
                BigDecimal.class, member, year);
    }
}
