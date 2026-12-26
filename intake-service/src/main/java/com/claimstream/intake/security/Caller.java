package com.claimstream.intake.security;

import org.springframework.security.oauth2.jwt.Jwt;

/** Who is calling, from the verified token, and which claims are theirs. */
public record Caller(String role, String memberId, String npi) {

    public static Caller of(Jwt token) {
        return new Caller(token.getClaimAsString("role"), token.getClaimAsString("member_id"),
                token.getClaimAsString("npi"));
    }

    /** Members see their own claims, providers the ones they billed, staff and services all of them. */
    public boolean maySee(String claimMemberId, String claimNpi) {
        return switch (role) {
            case "reviewer", "service" -> true;
            case "member" -> claimMemberId.equals(memberId);
            case "provider" -> claimNpi.equals(npi);
            default -> false;
        };
    }

    /** A provider bills only under its own NPI; a service (a clearinghouse) submits for many providers. */
    public boolean maySubmitFor(String claimNpi) {
        return "service".equals(role) || "provider".equals(role) && npi != null && npi.equals(claimNpi);
    }
}
