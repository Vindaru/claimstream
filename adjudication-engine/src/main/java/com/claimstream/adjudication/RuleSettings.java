package com.claimstream.adjudication;

import java.math.BigDecimal;
import java.util.Set;

/**
 * The numbers and lists the rules use. Business decisions, so they come from outside the engine.
 *
 * @param coveredCptCodes            services the plans cover
 * @param maxClaimsPerProviderPerDay above this, a person reviews the claim
 * @param outOfNetworkShare          part of the bill that is allowed without a contract, e.g. 0.60
 */
public record RuleSettings(Set<String> coveredCptCodes, int maxClaimsPerProviderPerDay, BigDecimal outOfNetworkShare) {

    public RuleSettings {
        coveredCptCodes = Set.copyOf(coveredCptCodes);
    }
}
