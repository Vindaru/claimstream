package com.claimstream.intake.claims;

import com.claimstream.domain.Claim;
import com.claimstream.domain.ClaimId;
import com.claimstream.domain.ClaimLine;
import com.claimstream.domain.MemberId;
import com.claimstream.domain.Money;
import com.claimstream.domain.Npi;
import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;

/** JSON body of {@code POST /api/v1/claims}. Validated by building the M1 domain model from it. */
public record ClaimRequest(String claimId, String memberId, String providerNpi, LocalDate dateOfService,
                           List<Line> lines) {

    /** The electronic form for hospital claims (X12 837I) allows 999 lines. The largest real claim fits. */
    static final int MAX_LINES = 999;
    private static final int MAX_ID_LENGTH = 32; // the width of the id columns
    private static final BigDecimal MAX_TOTAL = new BigDecimal("9999999999.99"); // the widest total the table holds

    public record Line(int lineNumber, String cptCode, BigDecimal billed) {
    }

    /** @throws InvalidClaimException when any field breaks a domain rule (bad NPI, empty lines, $0 line...) */
    public Claim toClaim() {
        try {
            check(Objects.requireNonNull(lines, "lines").size() <= MAX_LINES,
                    "A claim can have at most " + MAX_LINES + " lines, this one has " + lines.size());
            Claim claim = new Claim(new ClaimId(claimId), new MemberId(memberId), new Npi(providerNpi), dateOfService,
                    lines.stream().map(ClaimRequest::toClaimLine).toList());
            check(claimId.length() <= MAX_ID_LENGTH && memberId.length() <= MAX_ID_LENGTH,
                    "Claim and member ids have at most " + MAX_ID_LENGTH + " characters");
            check(claim.totalBilled().amount().compareTo(MAX_TOTAL) <= 0, "The total billed is too large");
            var numbers = new HashSet<Integer>();
            claim.lines().forEach(line -> check(numbers.add(line.lineNumber()),
                    "Two lines have the number " + line.lineNumber()));
            return claim;
        } catch (NullPointerException e) { // every null check here and in the domain gives the field's name
            throw new InvalidClaimException("Missing field: " + e.getMessage());
        } catch (IllegalArgumentException e) {
            throw new InvalidClaimException(e.getMessage());
        }
    }

    private static ClaimLine toClaimLine(Line line) {
        Objects.requireNonNull(line, "line");
        BigDecimal billed = Objects.requireNonNull(line.billed(), "billed");
        // Compared before anything is written out in full: 1E+999999999 is a short number to send, not to print.
        check(billed.compareTo(MAX_TOTAL) <= 0, "The billed amount on line " + line.lineNumber() + " is too large");
        check(billed.scale() <= 2 || billed.stripTrailingZeros().scale() <= 2,
                "The billed amount on line " + line.lineNumber() + " has a fraction of a cent");
        return new ClaimLine(line.lineNumber(), line.cptCode(), new Money(billed));
    }

    private static void check(boolean ok, String message) {
        if (!ok) {
            throw new IllegalArgumentException(message);
        }
    }
}
