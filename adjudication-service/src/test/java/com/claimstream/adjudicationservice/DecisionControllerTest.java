package com.claimstream.adjudicationservice;

import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.mockito.ArgumentMatchers.anyString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.OffsetDateTime;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import com.fasterxml.jackson.databind.SerializationFeature;
import org.mockito.Mockito;
import org.springframework.http.converter.json.Jackson2ObjectMapperBuilder;
import org.springframework.http.converter.json.MappingJackson2HttpMessageConverter;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

/**
 * The copilot's read-only API without Kafka or Postgres: the real controller and reference data, a mocked store,
 * driven through Spring MVC (routing, JSON, status codes).
 */
class DecisionControllerTest {

    private final DecisionStore store = Mockito.mock(DecisionStore.class);

    private final MockMvc mvc = MockMvcBuilders
            .standaloneSetup(new DecisionController(store, new ReferenceData()))
            // Same JSON settings as the running app (Spring Boot writes dates as ISO strings, not arrays).
            .setMessageConverters(new MappingJackson2HttpMessageConverter(Jackson2ObjectMapperBuilder.json()
                    .featuresToDisable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS).build()))
            .build();

    @Test
    void returnsTheSavedVerdict() throws Exception {
        when(store.find("CLM-5003")).thenReturn(Optional.of(new DecisionStore.Decision("CLM-5003", "M-2002",
                "DENIED", "COVERAGE_TERMINATED", "Coverage ended", null, null, null, OffsetDateTime.now())));

        mvc.perform(get("/api/v1/decisions/CLM-5003"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.memberId").value("M-2002"))
                .andExpect(jsonPath("$.status").value("DENIED"))
                .andExpect(jsonPath("$.reasonCode").value("COVERAGE_TERMINATED"));
    }

    @Test
    void unknownClaimIs404() throws Exception {
        when(store.find("CLM-0000")).thenReturn(Optional.empty());
        mvc.perform(get("/api/v1/decisions/CLM-0000")).andExpect(status().isNotFound());
    }

    @Test
    void malformedIdNeverReachesTheStore() throws Exception {
        mvc.perform(get("/api/v1/decisions/CLM-1' OR '1'='1")).andExpect(status().isNotFound());
        verify(store, never()).find(anyString());
    }

    @Test
    void mariasBenefitsBeforeAnyClaim() throws Exception {
        mvc.perform(get("/api/v1/members/M-1001/benefits"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.plan").value("GOLD-PPO"))
                .andExpect(jsonPath("$.deductibleRemaining").value(150.0))
                .andExpect(jsonPath("$.planPaysAfterDeductible").value("80%"))
                .andExpect(jsonPath("$.memberCoinsurance").value("20%"));
    }

    @Test
    void jamesCoverageEndIsShown() throws Exception {
        mvc.perform(get("/api/v1/members/M-2002/benefits"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.coverageEnd").value("2026-09-30"));
    }

    @Test
    void unknownMemberIs404() throws Exception {
        mvc.perform(get("/api/v1/members/M-5555/benefits")).andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/members/not-a-member/benefits")).andExpect(status().isNotFound());
    }
}
