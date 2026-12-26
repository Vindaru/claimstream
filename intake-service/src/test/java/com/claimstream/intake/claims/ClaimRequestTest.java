package com.claimstream.intake.claims;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.Collections;
import java.util.List;
import java.util.stream.IntStream;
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

    @Test
    void aClaimHasAtMostAsManyLinesAsTheStandardFormatAllows() {
        assertThat(new ClaimRequest("CLM-5001", "M-1001", "1234567890", DAY, visits(999)).toClaim().lines())
                .hasSize(999);
        refused(visits(1000), DAY, "A claim can have at most 999 lines, this one has 1000");
    }

    private static List<ClaimRequest.Line> visits(int count) {
        return IntStream.rangeClosed(1, count).mapToObj(n -> new ClaimRequest.Line(n, "99213", BigDecimal.TEN))
                .toList();
    }

    private static void refused(List<ClaimRequest.Line> lines, LocalDate day, String message) {
        assertThatThrownBy(() -> new ClaimRequest("CLM-5001", "M-1001", "1234567890", day, lines).toClaim())
                .isInstanceOf(InvalidClaimException.class).hasMessage(message);
    }
}
