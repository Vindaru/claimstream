package com.claimstream.intake.security;

import java.nio.charset.StandardCharsets;
import java.util.List;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpMethod;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.oauth2.core.DelegatingOAuth2TokenValidator;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.JwtClaimNames;
import org.springframework.security.oauth2.jwt.JwtClaimValidator;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationConverter;
import org.springframework.security.oauth2.server.resource.authentication.JwtGrantedAuthoritiesConverter;
import org.springframework.security.web.SecurityFilterChain;

/**
 * Who may call the intake API (threat model T-01, T-02). This checks the token and the role; whether a claim belongs
 * to the caller is checked in ClaimController, which knows the claim.
 *
 * <p>Tokens are JWTs signed with CLAIMSTREAM_JWT_SECRET, made by claims-copilot/auth.py. That stands in for an
 * identity provider: in production, replace {@link #jwtDecoder} with the provider's issuer-uri and public keys.
 */
@Configuration
public class SecurityConfig {

    private static final String CLAIMSTREAM = "claimstream";
    private static final int MIN_SECRET_BYTES = 32;

    @Bean
    SecurityFilterChain security(HttpSecurity http) throws Exception {
        return http
                .authorizeHttpRequests(calls -> calls
                        .requestMatchers("/actuator/health/**", "/actuator/info", "/api/v1/platform", "/error")
                        .permitAll()
                        .requestMatchers(HttpMethod.POST, "/api/v1/claims").hasAnyRole("provider", "service")
                        .requestMatchers(HttpMethod.GET, "/api/v1/claims/*")
                        .hasAnyRole("member", "provider", "reviewer", "service")
                        .anyRequest().denyAll())
                .oauth2ResourceServer(server -> server.jwt(jwt -> jwt.jwtAuthenticationConverter(roles())))
                // No cookies or sessions: every call carries its own token, so there is nothing for CSRF to abuse.
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .csrf(csrf -> csrf.disable())
                .build();
    }

    @Bean
    JwtDecoder jwtDecoder(@Value("${claimstream.security.jwt-secret}") String secret) {
        byte[] key = secret.getBytes(StandardCharsets.UTF_8);
        if (key.length < MIN_SECRET_BYTES) {
            throw new IllegalStateException(
                    "CLAIMSTREAM_JWT_SECRET must be at least " + MIN_SECRET_BYTES + " bytes (scripts/make-env.sh)");
        }
        NimbusJwtDecoder decoder = NimbusJwtDecoder.withSecretKey(new SecretKeySpec(key, "HmacSHA256"))
                .macAlgorithm(MacAlgorithm.HS256).build();
        decoder.setJwtValidator(new DelegatingOAuth2TokenValidator<>(
                JwtValidators.createDefaultWithIssuer(CLAIMSTREAM),
                new JwtClaimValidator<List<String>>(JwtClaimNames.AUD, aud -> aud != null && aud.contains(CLAIMSTREAM)),
                // The default validators accept a token with no expiry; we don't.
                new JwtClaimValidator<Object>(JwtClaimNames.EXP, exp -> exp != null)));
        return decoder;
    }

    /** The token's "role" claim becomes the Spring role: service -> ROLE_service. */
    private static JwtAuthenticationConverter roles() {
        JwtGrantedAuthoritiesConverter role = new JwtGrantedAuthoritiesConverter();
        role.setAuthoritiesClaimName("role");
        role.setAuthorityPrefix("ROLE_");
        JwtAuthenticationConverter converter = new JwtAuthenticationConverter();
        converter.setJwtGrantedAuthoritiesConverter(role);
        return converter;
    }
}
