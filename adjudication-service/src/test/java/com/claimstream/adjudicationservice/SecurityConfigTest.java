package com.claimstream.adjudicationservice;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.Map;
import java.util.Optional;
import com.claimstream.adjudication.ports.MemberDirectory;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.test.context.ContextConfiguration;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

/** The decisions API answers other services and claims staff only (threat model T-15). No Kafka or Postgres. */
@WebMvcTest(DecisionController.class)
// Only these beans: the application class would also start the outbox relay, which needs a database.
@ContextConfiguration(classes = {DecisionController.class, SecurityConfig.class})
class SecurityConfigTest {

    private static final String BENEFITS = "/api/v1/members/M-1001/benefits";

    @Autowired
    private MockMvc mvc;

    @MockitoBean
    private DecisionStore store;

    @MockitoBean
    private MemberDirectory members;

    @Test
    void servicesAndReviewersMayRead() throws Exception {
        when(members.find(eq(SampleMembers.MARIA.id()), any())).thenReturn(Optional.of(SampleMembers.MARIA));
        assertThat(statusFor(TestTokens.of("service", Map.of()))).isEqualTo(200);
        assertThat(statusFor(TestTokens.of("reviewer", Map.of()))).isEqualTo(200);
    }

    @Test
    void anonymousCallersAreRefused() throws Exception {
        mvc.perform(get(BENEFITS)).andExpect(status().isUnauthorized());
    }

    @Test
    void membersAndProvidersMustGoThroughTheCopilotOrIntake() throws Exception {
        assertThat(statusFor(TestTokens.of("member", Map.of("member_id", "M-1001")))).isEqualTo(403);
        assertThat(statusFor(TestTokens.of("provider", Map.of("npi", "1234567890")))).isEqualTo(403);
    }

    @Test
    void tokensWeCannotTrustAreRefused() throws Exception {
        Instant soon = Instant.now().plusSeconds(60);
        String wrongKey = TestTokens.sign("another-secret-that-is-32-bytes-long!", "claimstream", soon, "service",
                Map.of());
        String wrongAudience = TestTokens.sign(TestTokens.SECRET, "another-app", soon, "service", Map.of());
        String expired = TestTokens.sign(TestTokens.SECRET, "claimstream", soon.minusSeconds(3600), "service",
                Map.of());
        String neverExpires = TestTokens.sign(TestTokens.SECRET, "claimstream", null, "service", Map.of());

        for (String token : new String[] {wrongKey, wrongAudience, expired, neverExpires}) {
            assertThat(statusFor(token)).isEqualTo(401);
        }
    }

    @Test
    void aShortSecretStopsTheServiceFromStarting() {
        assertThatThrownBy(() -> new SecurityConfig().jwtDecoder("too-short"))
                .hasMessageContaining("CLAIMSTREAM_JWT_SECRET");
    }

    private int statusFor(String token) throws Exception {
        return mvc.perform(get(BENEFITS).header("Authorization", "Bearer " + token)).andReturn().getResponse()
                .getStatus();
    }
}
