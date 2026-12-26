package com.claimstream.intake.claims;

import static com.claimstream.intake.claims.FiftyThreadsTest.request;
import static org.assertj.core.api.Assertions.assertThat;

import com.claimstream.intake.security.TestTokens;
import java.util.Map;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.ResponseEntity;

/** Who may submit and read claims (threat model T-01, T-02). The claim is Maria's, billed by Dr. Patel. */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class ClaimSecurityTest extends PostgresAndRedis {

    private static final String CLAIM = "CLM-4801";

    @Autowired
    private TestRestTemplate http;

    @Autowired
    private ClaimStore store;

    @BeforeEach
    void mariasClaimExists() {
        http.postForEntity("/api/v1/claims", request("key-4801", claimJson(CLAIM, "150.00")), String.class);
    }

    @Test
    void nobodyGetsInWithoutAToken() {
        assertThat(read(CLAIM, null).getStatusCode().value()).isEqualTo(401);
        assertThat(submit("CLM-4802", null).getStatusCode().value()).isEqualTo(401);
        assertThat(store.countClaims("CLM-4802")).isZero();
    }

    @Test
    void ownersAndStaffCanReadTheClaim() {
        assertThat(read(CLAIM, member("M-1001")).getStatusCode().value()).isEqualTo(200);
        assertThat(read(CLAIM, provider("1234567890")).getStatusCode().value()).isEqualTo(200);
        assertThat(read(CLAIM, TestTokens.of("reviewer", Map.of())).getStatusCode().value()).isEqualTo(200);
        assertThat(read(CLAIM, TestTokens.of("service", Map.of())).getStatusCode().value()).isEqualTo(200);
    }

    @Test
    void someoneElsesClaimLooksLikeAMissingOne() {
        ResponseEntity<String> missing = read("CLM-9999", member("M-2002"));

        for (String token : new String[] {member("M-2002"), provider("9876543210"),
            TestTokens.of("member", Map.of()), TestTokens.of("provider", Map.of())}) {
            ResponseEntity<String> notYours = read(CLAIM, token);
            assertThat(notYours.getStatusCode().value()).isEqualTo(404);
            assertThat(notYours.getBody()).isEqualTo(missing.getBody());
        }
    }

    @Test
    void aProviderCanOnlySubmitItsOwnClaims() {
        ResponseEntity<String> forged = submit("CLM-4803", provider("9876543210")); // body bills as Dr. Patel

        assertThat(forged.getStatusCode().value()).isEqualTo(403);
        assertThat(forged.getBody()).contains("NOT_YOUR_NPI");
        assertThat(store.countClaims("CLM-4803")).isZero();
    }

    @Test
    void membersCannotSubmitClaims() {
        assertThat(submit("CLM-4804", member("M-1001")).getStatusCode().value()).isEqualTo(403);
    }

    @Test
    void aClearinghouseServiceCanSubmitForAnyProvider() {
        assertThat(submit("CLM-4805", TestTokens.of("service", Map.of())).getStatusCode().value()).isEqualTo(201);
    }

    private ResponseEntity<String> read(String claimId, String token) {
        return http.exchange("/api/v1/claims/" + claimId, HttpMethod.GET, new HttpEntity<>(bearer(token)),
                String.class);
    }

    private ResponseEntity<String> submit(String claimId, String token) {
        HttpHeaders headers = new HttpHeaders();
        headers.addAll(request("key-" + claimId, "").getHeaders());
        headers.remove(HttpHeaders.AUTHORIZATION);
        headers.addAll(bearer(token));
        return http.postForEntity("/api/v1/claims", new HttpEntity<>(claimJson(claimId, "150.00"), headers),
                String.class);
    }

    static HttpHeaders bearer(String token) {
        HttpHeaders headers = new HttpHeaders();
        if (token != null) {
            headers.setBearerAuth(token);
        }
        return headers;
    }

    static String member(String id) {
        return TestTokens.of("member", Map.of("member_id", id));
    }

    static String provider(String npi) {
        return TestTokens.of("provider", Map.of("npi", npi));
    }
}
