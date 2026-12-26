package com.claimstream.intake.claims;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;

/** A bad claim is a clear 400 and leaves nothing behind. The ids are the cases in docs/TEST_COVERAGE.md. */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class BadClaimTest extends PostgresAndRedis {

    @Autowired
    private TestRestTemplate http;

    @Autowired
    private JdbcTemplate jdbc;

    @ParameterizedTest(name = "{0}: {1} -> {2}")
    @CsvSource(delimiter = '|', quoteCharacter = '~', textBlock = """
            API-09 | "billed": 150.00           | "billed": 0
            API-10 | "billed": 150.00           | "billed": -150
            API-11 | "billed": 150.00           | "billed": 150.005
            API-12 | "billed": 150.00           | "billed": 99999999999.99
            API-13 | "claimId": "CLM-4900"      | "claimId": "CLM-4900490049004900490049004900490049004900"
            API-14 | "claimId": "CLM-4900"      | "claimId": "CLM-XYZ"
            API-14 | "claimId": "CLM-4900"      | "claimId": "clm-4900"
            API-14 | "claimId": "CLM-4900"      | "claimId": "CLM-12"
            API-15 | "providerNpi": "1234567890"| "providerNpi": "123456789"
            API-15 | "providerNpi": "1234567890"| "providerNpi": "12345678901"
            API-15 | "providerNpi": "1234567890"| "providerNpi": "12345abcde"
            API-17 | "cptCode": "99213"         | "cptCode": "9921"
            API-17 | "cptCode": "99213"         | "cptCode": "992133"
            API-17 | "cptCode": "99213"         | "cptCode": "ABCDE"
            API-19 | "lines": [                 | "lines": [ {"lineNum
            API-20 | "2026-10-20"               | "10/20/2026"
            API-21 | "2026-10-20"               | "2026-02-30"
            API-13 | "memberId": "M-1001"       | "memberId": "M-10011001100110011001100110011001100"
            """)
    void isRefusedWithoutJavaDetailsAndNotSaved(String id, String good, String bad) {
        long before = saved();
        String claim = claimJson("CLM-4900", "150.00");
        assertThat(claim).as("the test replaces something").contains(good);

        ResponseEntity<Map> answer = post("bad-claim", claim.replace(good, bad));

        assertThat(answer.getStatusCode().value()).isEqualTo(400);
        assertThat(answer.getBody()).containsEntry("code", "INVALID_REQUEST");
        assertThat(answer.getBody().get("detail").toString()).doesNotContain("java", "com.", "Exception", "SQL");
        assertThat(saved()).isEqualTo(before);
    }

    @Test // API-18
    void twoLinesCannotShareANumber() {
        String line = "{\"lineNumber\": 1, \"cptCode\": \"99213\", \"billed\": 150.00}";
        String claim = claimJson("CLM-4901", "150.00");
        assertThat(claim).contains(line);
        assertThat(post("twice", claim.replace(line, line + "," + line)).getStatusCode().value()).isEqualTo(400);
    }

    @Test // API-06, API-07
    void theIdempotencyKeyIsOneToAHundredAndTwentyEightCharacters() {
        assertThat(post("   ", claimJson("CLM-4902", "150.00")).getStatusCode().value()).isEqualTo(400);
        assertThat(post("k".repeat(129), claimJson("CLM-4902", "150.00")).getStatusCode().value()).isEqualTo(400);
        assertThat(post("k".repeat(128), claimJson("CLM-4902", "150.00")).getStatusCode().value()).isEqualTo(201);
    }

    @Test // API-22
    void aClaimCannotArriveAlreadyPaid() {
        post("sneaky", claimJson("CLM-4903", "150.00").replaceFirst("\\{", "{\"status\": \"PAID\", "));
        assertThat(jdbc.queryForList("SELECT status FROM claims WHERE claim_id = 'CLM-4903'", String.class))
                .doesNotContain("PAID");
    }

    private long saved() {
        return jdbc.queryForObject("SELECT count(*) FROM claims", Long.class);
    }

    private ResponseEntity<Map> post(String key, String body) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.setBearerAuth(ClaimSecurityTest.provider("1234567890"));
        headers.set("Idempotency-Key", key);
        return http.postForEntity("/api/v1/claims", new HttpEntity<>(body, headers), Map.class);
    }
}
