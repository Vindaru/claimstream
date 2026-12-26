package com.claimstream.adjudicationservice;

import com.claimstream.adjudication.ports.MemberDirectory;
import com.claimstream.domain.Member;
import com.claimstream.domain.MemberId;
import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.List;
import java.util.regex.Pattern;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Read-only API for the Claims Copilot: what the rules engine decided, and a member's benefits in a plan year.
 *
 * <p>Internal only: the copilot's tools call it and enforce who may see what (a member sees only their own
 * claims), so this service must not be exposed to the internet (threat model T-01 / T-15). Ids are checked
 * against a strict pattern before they reach SQL or the directory.
 */
@RestController
@RequestMapping("/api/v1")
public class DecisionController {

    private static final Pattern CLAIM_ID = Pattern.compile("CLM-[0-9A-Za-z-]{1,28}");
    private static final Pattern MEMBER_ID = Pattern.compile("M-\\d{1,12}");

    /** Benefits as the copilot needs them. coverageEnd is null for open-ended coverage. */
    public record Benefits(String memberId, String name, String plan, BigDecimal deductible, BigDecimal deductibleMet,
                           BigDecimal deductibleRemaining, String planPaysAfterDeductible, String memberCoinsurance,
                           LocalDate coverageEnd, int planYear) {

        static Benefits of(Member m, LocalDate day) {
            BigDecimal share = m.plan().planShare().multiply(BigDecimal.valueOf(100)).stripTrailingZeros();
            BigDecimal memberShare = BigDecimal.valueOf(100).subtract(share).stripTrailingZeros();
            return new Benefits(m.id().value(), m.name(), m.plan().code(), m.plan().deductible().amount(),
                    m.deductibleMet().amount(), m.deductibleRemaining().amount(), share.toPlainString() + "%",
                    memberShare.toPlainString() + "%", m.coverage().end(), day.getYear());
        }
    }

    private final DecisionStore decisions;
    private final MemberDirectory members;

    public DecisionController(DecisionStore decisions, MemberDirectory members) {
        this.decisions = decisions;
        this.members = members;
    }

    @GetMapping("/decisions/{claimId}")
    public ResponseEntity<DecisionStore.Decision> decision(@PathVariable String claimId) {
        if (!CLAIM_ID.matcher(claimId).matches()) {
            return ResponseEntity.notFound().build();
        }
        return ResponseEntity.of(decisions.find(claimId));
    }

    /** The member's latest decisions, newest first; an empty list if there are none. */
    @GetMapping("/members/{memberId}/decisions")
    public ResponseEntity<List<DecisionStore.Decision>> memberDecisions(@PathVariable String memberId) {
        if (!MEMBER_ID.matcher(memberId).matches()) {
            return ResponseEntity.notFound().build();
        }
        return ResponseEntity.ok(decisions.forMember(memberId));
    }

    /** @param on any day in the plan year asked about; today if left out */
    @GetMapping("/members/{memberId}/benefits")
    public ResponseEntity<Benefits> benefits(@PathVariable String memberId,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate on) {
        if (!MEMBER_ID.matcher(memberId).matches()) {
            return ResponseEntity.notFound().build();
        }
        LocalDate day = on == null ? LocalDate.now() : on;
        return ResponseEntity.of(members.find(new MemberId(memberId), day).map(member -> Benefits.of(member, day)));
    }
}
