package com.claimstream.adjudication.ports;

import com.claimstream.domain.Member;
import com.claimstream.domain.MemberId;
import java.time.LocalDate;
import java.util.Optional;

/**
 * Where the engine looks up members. An interface (a "port") so the engine doesn't care whether the answer
 * comes from a map in a test, a database (M4) or the Eligibility Service over gRPC (M6). Dependency Inversion.
 */
public interface MemberDirectory {

    /**
     * The member as they stand for a service on that day: the plan amounts of its plan year, and what they have met
     * of that year's deductible. A December visit billed in January still counts for the old year.
     *
     * @throws EligibilityUnavailableException when the source of truth can't be reached
     */
    Optional<Member> find(MemberId id, LocalDate dateOfService);

    /** Remembers the deductible met in the plan year of {@code dateOfService}. */
    void save(Member member, LocalDate dateOfService);
}
