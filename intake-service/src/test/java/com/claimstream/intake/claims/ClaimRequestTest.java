package com.claimstream.intake.claims;

import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.Collections;
import java.util.List;
import org.junit.jupiter.api.Test;

/** Senders are told which field is missing, never how our Java code failed. */
class ClaimRequestTest {

    private static final LocalDate DAY = LocalDate.of(2026, 10, 20);

    @Test
    void aMissingFieldIsNamed() {
        refused(List.of(new ClaimRequest.Line(1, "99213", null)), DAY, "Missing field: billed");
        refused(Collections.singletonList(null), DAY, "Missing field: line");
        refused(null, DAY, "Missing field: lines");
        refused(List.of(new ClaimRequest.Line(1, "99213", BigDecimal.TEN)), null, "Missing field: dateOfService");
    }

    private static void refused(List<ClaimRequest.Line> lines, LocalDate day, String message) {
        assertThatThrownBy(() -> new ClaimRequest("CLM-5001", "M-1001", "1234567890", day, lines).toClaim())
                .isInstanceOf(InvalidClaimException.class).hasMessage(message);
    }
}
