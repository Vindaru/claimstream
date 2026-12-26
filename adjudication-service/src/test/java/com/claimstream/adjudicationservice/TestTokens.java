package com.claimstream.adjudicationservice;

import com.nimbusds.jose.jwk.source.ImmutableSecret;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Map;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.JwsHeader;
import org.springframework.security.oauth2.jwt.JwtClaimsSet;
import org.springframework.security.oauth2.jwt.JwtEncoderParameters;
import org.springframework.security.oauth2.jwt.NimbusJwtEncoder;

/** Signs login tokens for tests, the way claims-copilot/auth.py does. */
public final class TestTokens {

    /** The same value as claimstream.security.jwt-secret in src/test/resources/application.properties. */
    static final String SECRET = "test-only-secret-at-least-32-bytes-long";

    private TestTokens() {
    }

    public static String of(String role, Map<String, String> claims) {
        return sign(SECRET, "claimstream", Instant.now().plusSeconds(600), role, claims);
    }

    static String sign(String secret, String audience, Instant expires, String role, Map<String, String> claims) {
        JwtClaimsSet.Builder body = JwtClaimsSet.builder().issuer("claimstream").audience(java.util.List.of(audience))
                .subject(role).claim("role", role);
        if (expires != null) {
            body.issuedAt(expires.minusSeconds(600)).expiresAt(expires);
        }
        claims.forEach(body::claim);
        return new NimbusJwtEncoder(new ImmutableSecret<>(secret.getBytes(StandardCharsets.UTF_8)))
                .encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(), body.build()))
                .getTokenValue();
    }
}
