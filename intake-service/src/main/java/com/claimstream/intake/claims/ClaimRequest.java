package com.claimstream.intake.claims;

import com.claimstream.domain.Claim;
import com.claimstream.domain.ClaimId;
import com.claimstream.domain.ClaimLine;
import com.claimstream.domain.MemberId;
import com.claimstream.domain.Money;
import com.claimstream.domain.Npi;
import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.List;
import java.util.Objects;

/** JSON body of {@code POST /api/v1/claims}. Validated by building the M1 domain model from it. */
public record ClaimRequest(String claimId, String memberId, String providerNpi, LocalDate dateOfService,
                           List<Line> lines) {

    public record Line(int lineNumber, String cptCode, BigDecimal billed) {
    }

    /** @throws InvalidClaimException when any field breaks a domain rule (bad NPI, empty lines, $0 line...) */
    public Claim toClaim() {
        try {
            return new Claim(new ClaimId(claimId), new MemberId(memberId), new Npi(providerNpi), dateOfService,
                    Objects.requireNonNull(lines, "lines").stream().map(ClaimRequest::toClaimLine).toList());
        } catch (NullPointerException e) { // every null check here and in the domain gives the field's name
            throw new InvalidClaimException("Missing field: " + e.getMessage());
        } catch (IllegalArgumentException e) {
            throw new InvalidClaimException(e.getMessage());
        }
    }

    private static ClaimLine toClaimLine(Line line) {
        Objects.requireNonNull(line, "line");
        return new ClaimLine(line.lineNumber(), line.cptCode(),
                Money.of(Objects.requireNonNull(line.billed(), "billed").toPlainString()));
    }
}
