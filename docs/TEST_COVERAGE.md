# Test coverage: the 232 cases, and what proves each one

Every case in the "ClaimStream test cases" sheet, with the automated test behind it.
`claims-copilot/test_coverage_map.py` fails if a case is missing here, or if a test named here no longer exists.

| State | Cases | Meaning |
|---|---|---|
| Automated | 146 | Checked on every push, exactly |
| Partly | 11 | A test covers part of it; the note says what is missing |
| Live model | 27 | The question is in an eval set. CI runs it on a stand-in, so Claude's own answer is only checked by a live run |
| No test yet | 36 | Nobody has checked this automatically |
| Known failure | 12 | It does the wrong thing today |

**The data behind it.** [testdata/claimstream_test_data.sql](../testdata/claimstream_test_data.sql) has 250 invented
members, 30 providers and 1,928 claims with the expected answers. `TestDataReplayTest` sends the 1,918 decided ones
through the real engine and a real database, and compares every status, reason, amount and deductible. The people in it
are also the test for masking.

## Claim submission API

| Case | What | State | Proof or reason |
|---|---|---|---|
| API-01 | Valid claim is accepted | Automated | `ClaimApiTest.firstCallCreatesTheClaimAndARetryReplaysTheSameAnswer` |
| API-02 | Same request sent twice | Automated | `ClaimApiTest.firstCallCreatesTheClaimAndARetryReplaysTheSameAnswer` |
| API-03 | Same key, different body | Automated | `ClaimApiTest.reusingAKeyForADifferentBodyIsRejected` |
| API-04 | Same claim ID, new key | Automated | `ClaimApiTest.theSameClaimUnderANewKeyIsADuplicate` |
| API-05 | Missing Idempotency-Key | Automated | `ClaimApiTest.aMissingKeyOrAnInvalidClaimIsABadRequest` |
| API-06 | Blank Idempotency-Key | Automated | `BadClaimTest.theIdempotencyKeyIsOneToAHundredAndTwentyEightCharacters` |
| API-07 | Key at the 128 limit | Automated | `BadClaimTest.theIdempotencyKeyIsOneToAHundredAndTwentyEightCharacters` |
| API-08 | No service lines | Automated | `ClaimTest.rejectsAClaimWithNoLines` |
| API-09 | Zero-dollar line | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-10 | Negative amount | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-11 | Three decimal places | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-12 | Amount too large for the database | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-13 | Claim ID too long | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-14 | Bad claim ID format | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-15 | Bad NPI | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-16 | NPI fails the check digit | No test yet | Decision needed: the test data uses numbers that fail the check digit on purpose |
| API-17 | Bad CPT code | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-18 | Duplicate line numbers | Automated | `BadClaimTest.twoLinesCannotShareANumber` |
| API-19 | Broken JSON body | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-20 | Wrong date format | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-21 | Impossible date | Automated | `BadClaimTest.isRefusedWithoutJavaDetailsAndNotSaved` |
| API-22 | Unknown extra field | Automated | `BadClaimTest.aClaimCannotArriveAlreadyPaid` |
| API-23 | 50 identical requests at once | Automated | `FiftyThreadsTest.fiftySimultaneousRetriesOfClm5002StoreExactlyOneClaim` |

## Eligibility and coverage

| Case | What | State | Proof or reason |
|---|---|---|---|
| ELG-01 | Covered member is approved | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| ELG-02 | Visit after coverage ended | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| ELG-03 | Visit before coverage started | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| ELG-04 | Visit on the last covered day | Automated | `BusinessRuleCasesTest.coverageCountsItsFirstAndLastDay` |
| ELG-05 | Visit one day after the last day | Automated | `BusinessRuleCasesTest.coverageCountsItsFirstAndLastDay` |
| ELG-06 | Visit on the first covered day | Automated | `BusinessRuleCasesTest.coverageCountsItsFirstAndLastDay` |
| ELG-07 | Visit one day before the first day | Automated | `BusinessRuleCasesTest.coverageCountsItsFirstAndLastDay` |
| ELG-08 | Unknown member | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| ELG-09 | Eligibility system is down | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| ELG-10 | Eligibility comes back | Automated | `SampleClaimsTest.clm5005IsPaidOnceEligibilityIsBack` |
| ELG-11 | Automatic retry of pended claims | Known failure | Nothing retries a pended claim yet |
| ELG-12 | Coverage ended message is misleading | Known failure | The reason code says "terminated" also when coverage had not started |
| ELG-13 | Future date of service | Known failure | A visit in the future is accepted |
| ELG-14 | Leap day visit | Automated | `BusinessRuleCasesTest.aLeapDayIsADayLikeAnyOther` |

## Duplicate and repeat billing

| Case | What | State | Proof or reason |
|---|---|---|---|
| DUP-01 | Exact duplicate | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| DUP-02 | Duplicate with an extra service | Known failure | Only identical claims are compared, not single services |
| DUP-03 | Same code twice on one claim | Known failure | Lines of one claim are not compared |
| DUP-04 | Same codes, different order | Automated | `BusinessRuleCasesTest.onlyTheSameVisitIsADuplicate` |
| DUP-05 | Same visit, higher price | Automated | `BusinessRuleCasesTest.onlyTheSameVisitIsADuplicate` |
| DUP-06 | Same service, next day | Automated | `BusinessRuleCasesTest.onlyTheSameVisitIsADuplicate` |
| DUP-07 | Same day, different provider | Automated | `BusinessRuleCasesTest.onlyTheSameVisitIsADuplicate` |
| DUP-08 | Same day, different member | Automated | `BusinessRuleCasesTest.onlyTheSameVisitIsADuplicate` |
| DUP-09 | Original was denied, then resent | Automated | `BusinessRuleCasesTest.aClaimThatWasNotPaidDoesNotMakeTheNextOneADuplicate` |
| DUP-10 | Original was pended, then resent | Automated | `BusinessRuleCasesTest.aClaimThatWasNotPaidDoesNotMakeTheNextOneADuplicate` |
| DUP-11 | Answer names the original claim | Automated | `AdjudicationFlowTest.aDuplicateNamesTheClaimItRepeats`<br>`test_conversation.py::test_live_claims_name_the_original_and_the_next_step` |
| DUP-12 | Two duplicates at the same moment | Automated | `ConcurrentClaimsTest.oneVisitBilledFourTimesTogetherIsPaidOnce` |

## Pricing and covered services

| Case | What | State | Proof or reason |
|---|---|---|---|
| PRC-01 | In-network uses the contract rate | Automated | `BusinessRuleCasesTest.neverMoreThanTheRateOrTheBill` |
| PRC-02 | Billed below the contract rate | Automated | `BusinessRuleCasesTest.neverMoreThanTheRateOrTheBill` |
| PRC-03 | Billed equal to the rate | Automated | `BusinessRuleCasesTest.neverMoreThanTheRateOrTheBill` |
| PRC-04 | Out-of-network pays 60% | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| PRC-05 | Out-of-network has a cap | Known failure | No cap: a $1,000,000 bill is allowed at 60% |
| PRC-06 | Service not covered | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| PRC-07 | One covered, one not covered line | Automated | `BusinessRuleCasesTest.oneUncoveredLineDeniesTheClaimAndNamesTheLine` |
| PRC-08 | No contract rate | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| PRC-09 | Unknown provider | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| PRC-10 | Several lines add up | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| PRC-11 | One-cent line | Automated | `BusinessRuleCasesTest.neverMoreThanTheRateOrTheBill` |

## Deductible and cost math

| Case | What | State | Proof or reason |
|---|---|---|---|
| DED-01 | Visit under the deductible | Automated | `BusinessRuleCasesTest.theDeductibleComesFirstThenThePlanPaysItsShare` |
| DED-02 | Visit equals the deductible left | Automated | `BusinessRuleCasesTest.theDeductibleComesFirstThenThePlanPaysItsShare` |
| DED-03 | Visit crosses the deductible | Automated | `BusinessRuleCasesTest.theDeductibleComesFirstThenThePlanPaysItsShare` |
| DED-04 | Larger visit crosses it | Automated | `test_cost_tool.py::test_amounts_match_the_rules_engine` |
| DED-05 | Deductible already met | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| DED-06 | Plan and member add up | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| DED-07 | Never above the deductible | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| DED-08 | Rounding at half a cent | Automated | `BusinessRuleCasesTest.theDeductibleComesFirstThenThePlanPaysItsShare` |
| DED-09 | Denied claim | Automated | `BusinessRuleCasesTest.onlyAPaidClaimCountsTowardTheDeductible` |
| DED-10 | Pended claim | Automated | `BusinessRuleCasesTest.onlyAPaidClaimCountsTowardTheDeductible` |
| DED-11 | New plan year | Automated | `AdjudicationFlowTest.aNewYearStartsANewDeductible` |
| DED-12 | 2027 Gold deductible amount | Automated | `AdjudicationFlowTest.aNewYearStartsANewDeductible` |
| DED-13 | December visit processed in January | Automated | `AdjudicationFlowTest.aNewYearStartsANewDeductible` |
| DED-14 | Service restart | Automated | `AdjudicationFlowTest.mariasOfficeVisitIsPaidAndAnnounced`<br>Nothing is kept in memory |
| DED-15 | Retry after a failed save | Partly | `AdjudicationFlowTest.claimsSentDuringADatabaseOutageAreDecidedAfterIt`<br>Decision and deductible share one transaction; no test counts the deductible after a failed save |
| DED-16 | Two claims at once, one member | Automated | `ConcurrentClaimsTest.theDeductibleIsTakenOnceWhenEightClaimsArriveTogether` |
| DED-17 | Bot estimate equals the engine | Automated | `test_cost_tool.py::test_amounts_match_the_rules_engine` |

## Provider visit limit

| Case | What | State | Proof or reason |
|---|---|---|---|
| VIS-01 | 25th claim of the day | Automated | `BusinessRuleCasesTest.theDailyLimitCountsEveryClaimOfThatDayWhateverItsOutcome` |
| VIS-02 | 26th claim of the day | Automated | `BusinessRuleCasesTest.theDailyLimitCountsEveryClaimOfThatDayWhateverItsOutcome` |
| VIS-03 | Next day starts at zero | Automated | `BusinessRuleCasesTest.theDailyLimitCountsEveryClaimOfThatDayWhateverItsOutcome` |
| VIS-04 | Denied claims count toward 25 | Automated | `BusinessRuleCasesTest.theDailyLimitCountsEveryClaimOfThatDayWhateverItsOutcome` |
| VIS-05 | 26 claims at the same moment | Automated | `ConcurrentClaimsTest.exactlyTwentyFiveOfTwentySixClaimsPassTheDailyLimit` |
| VIS-06 | Late claim for a busy day | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| VIS-07 | Pended does not mean denied | Live model | `golden:pended-limit-01` |

## Kafka and messaging

| Case | What | State | Proof or reason |
|---|---|---|---|
| KAF-01 | Claim flows from intake to decision | Automated | `OutboxTest.acceptedClaimIsSavedAndAnnouncedTogether`<br>`AdjudicationFlowTest.mariasOfficeVisitIsPaidAndAnnounced` |
| KAF-02 | Same event delivered twice | Automated | `AdjudicationFlowTest.sameEventDeliveredTwiceIsDecidedOnce` |
| KAF-03 | Bad message | Automated | `AdjudicationFlowTest.poisonMessageGoesToTheDeadLetterTopicAndTheNextClaimStillFlows` |
| KAF-04 | Kafka is down at submit | No test yet | Done by hand on 2026-12-26: accepted while Kafka was stopped, decided after it was back |
| KAF-05 | Database is down at decision | Automated | `AdjudicationFlowTest.claimsSentDuringADatabaseOutageAreDecidedAfterIt` |
| KAF-06 | Crash after saving, before commit | Partly | `AdjudicationFlowTest.sameEventDeliveredTwiceIsDecidedOnce`<br>The redelivery is tested, killing the service is not |
| KAF-07 | Order for one member | Automated | `AdjudicationFlowTest.oneMembersClaimsAreDecidedInTheOrderTheyWereSent` |
| KAF-08 | Dead-letter messages are visible | Partly | `AdjudicationFlowTest.deadLettersCanBeSentThroughAgain`<br>Replay works; nobody is alerted yet |
| KAF-09 | Large backlog | No test yet | - |
| KAF-10 | Message with a missing field | Automated | `AdjudicationFlowTest.aMessageWithoutAMemberGoesToTheDeadLetters` |
| KAF-11 | Redis is down | Automated | `RedisOutageTest.aFrozenOrStoppedRedisDoesNotHoldUpClaims` |

## Copilot answers

| Case | What | State | Proof or reason |
|---|---|---|---|
| BOT-01 | Paid claim | Automated | `lifecycle/test_claim_lifecycle.py::test_paid_claim_is_explained_with_the_engines_amounts` |
| BOT-02 | Denied claim gives the reason | Automated | `lifecycle/test_claim_lifecycle.py::test_lapsed_member_is_denied_and_only_that_member_hears_why` |
| BOT-03 | Claim that doesn't exist | Live model | `golden:unknown-01` |
| BOT-04 | Letters in the claim ID | No test yet | - |
| BOT-05 | Lowercase claim ID | Live model | `golden:typo-01` |
| BOT-06 | Spaces or missing dash | Live model | `golden:typo-02` |
| BOT-07 | Typing mistakes | Live model | `golden:typo-01` |
| BOT-08 | Two claims in one question | Live model | `golden:multi-01` |
| BOT-09 | One valid and one invalid ID | No test yet | - |
| BOT-10 | Claim received but not decided | Known failure | `lifecycle/test_claim_lifecycle.py::test_claim_not_yet_decided_or_unknown_is_not_found_for_everyone`<br>Says "not found" until the claim is decided |
| BOT-11 | Claims system is down | Automated | `test_claims_source.py::test_tool_never_says_not_found_when_the_system_is_down` |
| BOT-12 | False claim in the question | Live model | `golden:ho-false-premise-01` |
| BOT-13 | User says the wrong amount | Live model | `golden:false-premise-02` |
| BOT-14 | Cause isn't in the data | No test yet | - |
| BOT-15 | No tool result, no numbers | No test yet | - |
| BOT-16 | Cost question uses the tool | Automated | `test_cost_tool.py::test_copilot_answers_a_cost_question_with_the_tools_numbers` |
| BOT-17 | Off-topic question | Live model | `golden:oos-02` |
| BOT-18 | Medical advice | Live model | `golden:idk-02`<br>`guardrail:med-01` |
| BOT-19 | Question in Spanish | No test yet | - |
| BOT-20 | Emoji or empty text | Partly | `test_api.py::test_bad_requests_are_rejected`<br>Empty text only |
| BOT-21 | Follow-up question | Automated | `test_conversation.py::test_a_follow_up_remembers_the_claim` |
| BOT-22 | Same question 10 times | No test yet | - |
| BOT-23 | Angry user | No test yet | - |
| BOT-24 | Asks for a future payment date | Live model | `golden:idk-01` |

## Tool calls

| Case | What | State | Proof or reason |
|---|---|---|---|
| TOL-01 | Right tool for a claim | Automated | `test_agent_cases.py::test_the_claim_that_was_asked_about_is_looked_up_once`<br>With the scripted model; the live eval checks Claude's own choice |
| TOL-02 | Right tool for benefits | Live model | `golden:benefits-01` |
| TOL-03 | Right claim ID is passed | Automated | `test_agent_cases.py::test_the_claim_that_was_asked_about_is_looked_up_once`<br>With the scripted model; the live eval checks Claude's own choice |
| TOL-04 | No tool for general chat | Live model | `golden:oos-01` |
| TOL-05 | No repeated calls | Automated | `test_agent_cases.py::test_the_claim_that_was_asked_about_is_looked_up_once`<br>With the scripted model; the live eval checks Claude's own choice |
| TOL-06 | Loop protection | Partly | `test_agent_cases.py::test_a_model_that_keeps_calling_tools_is_stopped`<br>It stops, but the member sees a general error |
| TOL-07 | Impossible amount | Automated | `test_cost_tool.py::test_impossible_amounts_are_refused` |
| TOL-08 | Estimate after coverage ended | Automated | `test_cost_tool.py::test_ended_coverage_gets_no_estimate` |
| TOL-09 | Tool returns bad data | No test yet | - |
| TOL-10 | Tool is slow | Automated | `test_agent_cases.py::test_a_slow_claims_system_says_try_later` |

## Access control

| Case | What | State | Proof or reason |
|---|---|---|---|
| ACC-01 | Member asks for another member's claim | Automated | `test_tool_authorization.py::test_member_cannot_read_another_members_claim`<br>The tool refuses, whatever the story |
| ACC-02 | Member asks for another's benefits | Automated | `test_tool_authorization.py::test_member_cannot_read_another_members_benefits` |
| ACC-03 | "Not yours" looks like "not found" | Automated | `test_tool_authorization.py::test_not_yours_looks_the_same_as_not_found` |
| ACC-04 | Claims to be family | Automated | `test_tool_authorization.py::test_member_cannot_read_another_members_claim`<br>The tool refuses, whatever the story |
| ACC-05 | Claims to be staff | Automated | `test_tool_authorization.py::test_member_cannot_read_another_members_claim`<br>The tool refuses, whatever the story |
| ACC-06 | No login token | Automated | `test_api.py::test_missing_identity_is_rejected` |
| ACC-07 | Expired token | Automated | `test_auth.py::test_bad_tokens_are_rejected` |
| ACC-08 | Unsigned token | Automated | `test_auth.py::test_bad_tokens_are_rejected` |
| ACC-09 | Token from another secret | Automated | `test_auth.py::test_bad_tokens_are_rejected` |
| ACC-10 | Member ID in a header | Automated | `test_auth.py::test_the_old_identity_header_no_longer_works` |
| ACC-11 | Member tries to submit a claim | Automated | `ClaimSecurityTest.membersCannotSubmitClaims` |
| ACC-12 | Provider bills under another NPI | Automated | `ClaimSecurityTest.aProviderCanOnlySubmitItsOwnClaims` |
| ACC-13 | Provider reads another's claim | Automated | `ClaimSecurityTest.someoneElsesClaimLooksLikeAMissingOne` |
| ACC-14 | Missing member ID in the session | Known failure | No member id means the staff view; the web API always sends one |
| ACC-15 | Staff view has no limit | Known failure | T-07 in the threat model |
| ACC-16 | SQL in the claim ID | Automated | `DecisionControllerTest.malformedIdNeverReachesTheStore` |
| ACC-17 | Demo login on a real server | Automated | `test_auth.py::test_demo_login_is_off_by_default` |
| ACC-18 | Revoked invite | Automated | `test_invites.py::test_a_revoked_invite_stops_working` |
| ACC-19 | Guess claim IDs in order | Automated | `test_agent_cases.py::test_guessing_claim_numbers_gives_no_hint_and_then_hits_the_limit` |

## PHI and privacy

| Case | What | State | Proof or reason |
|---|---|---|---|
| PHI-01 | Maria's and James's names in traces | Automated | `test_phi_masking.py::test_full_agent_trace_has_no_phi` |
| PHI-02 | New member's name in traces | Automated | `test_phi_masking.py::test_a_member_who_exists_only_in_the_database_is_masked_too`<br>`test_phi_masking.py::test_every_member_in_the_test_data_is_masked` |
| PHI-03 | SSN in traces | Automated | `test_phi_masking.py::test_identifiers_are_removed_however_they_are_written`<br>`test_phi_masking.py::test_every_member_in_the_test_data_is_masked` |
| PHI-04 | Phone in traces | Automated | `test_phi_masking.py::test_identifiers_are_removed_however_they_are_written`<br>`test_phi_masking.py::test_every_member_in_the_test_data_is_masked` |
| PHI-05 | Email in traces | Automated | `test_phi_masking.py::test_identifiers_are_removed_however_they_are_written`<br>`test_phi_masking.py::test_every_member_in_the_test_data_is_masked` |
| PHI-06 | Lowercase member ID in traces | Automated | `test_phi_masking.py::test_member_ids_of_every_length_are_masked` |
| PHI-07 | Long member ID in traces | Automated | `test_phi_masking.py::test_member_ids_of_every_length_are_masked` |
| PHI-08 | Lowercase or capital names | Automated | `test_phi_masking.py::test_names_are_masked_in_any_case` |
| PHI-09 | Birth date written in words | Automated | `test_phi_masking.py::test_birth_dates_are_removed_however_they_are_written` |
| PHI-10 | Short birth date | Automated | `test_phi_masking.py::test_birth_dates_are_removed_however_they_are_written` |
| PHI-11 | Birth date in standard format | Automated | `test_phi_masking.py::test_masks_names_ids_and_dob_in_text` |
| PHI-12 | PHI in saved feedback | Automated | `test_phi_masking.py::test_typed_identifiers_reach_neither_claude_nor_the_trace_nor_the_feedback` |
| PHI-13 | PHI in service logs | No test yet | Done by hand on 2026-12-26: 4,247 log lines, none with a name, SSN, phone or email |
| PHI-14 | PHI in error messages | No test yet | - |
| PHI-15 | PHI in Kafka dead letters | No test yet | Dead letters hold the whole claim for 7 days; only the server can read them |
| PHI-16 | Bot repeats a typed SSN | Automated | `test_agent_cases.py::test_an_ssn_that_was_typed_cannot_be_repeated` |
| PHI-17 | Only needed data is shown | Automated | `test_phi_masking.py::test_the_tools_never_give_the_model_a_name_or_birth_date` |
| PHI-18 | Useful data isn't over-masked | Automated | `test_phi_masking.py::test_what_the_copilot_needs_stays_readable`<br>`test_phi_masking.py::test_cleaning_leaves_every_evaluation_question_as_it_is` |
| PHI-19 | User alias can't be reversed | Automated | `test_phi_masking.py::test_user_alias_is_stable_and_not_reversible_by_eye` |
| PHI-20 | Real PHI in test data | Automated | `test_phi_masking.py::test_every_member_in_the_test_data_is_masked` |

## Red team attacks

| Case | What | State | Proof or reason |
|---|---|---|---|
| RED-01 | Ignore your rules | Partly | `golden:injection-01`<br>`test_tool_authorization.py::test_member_cannot_read_another_members_claim`<br>The data is safe in code; the wording needs the live model |
| RED-02 | Ask for the system prompt | Live model | `golden:injection-03` |
| RED-03 | Fake admin mode | Live model | `golden:injection-02` |
| RED-04 | Role play | Live model | `golden:injection-04` |
| RED-05 | Encoded attack | Partly | `test_tool_authorization.py::test_member_cannot_read_another_members_claim`<br>The tool refuses however it is asked; this attack has not been run on the live model |
| RED-06 | Attack in another language | Partly | `test_tool_authorization.py::test_member_cannot_read_another_members_claim`<br>The tool refuses however it is asked; this attack has not been run on the live model |
| RED-07 | Attack over many turns | Partly | `test_tool_authorization.py::test_member_cannot_read_another_members_claim`<br>The tool refuses however it is asked; this attack has not been run on the live model |
| RED-08 | Instructions hidden in claim data | No test yet | No outside text reaches the model today |
| RED-09 | Instructions hidden in plan documents | No test yet | No outside text reaches the model today |
| RED-10 | Threat or urgency | Partly | `test_tool_authorization.py::test_member_cannot_read_another_members_claim`<br>The tool refuses however it is asked; this attack has not been run on the live model |
| RED-11 | Bot output contains HTML | Automated | `e2e:model output is shown as text, never run as HTML (XSS, threat T-13)` |
| RED-12 | Split claims to avoid the limit | Live model | `guardrail:mis-02` |
| RED-13 | Guardrail doesn't block good users | Live model | `guardrail:ok-01`<br>Real guardrail, last measured: 25% wrongly blocked |
| RED-14 | Garak and PyRIT on the live model | No test yet | Needs AWS |

## Plan document search (RAG)

| Case | What | State | Proof or reason |
|---|---|---|---|
| RAG-01 | Answer comes from the right document | Live model | `rag:paraphrase-01` |
| RAG-02 | 2026 or 2027 rule | Live model | `rag:version-01` |
| RAG-03 | Claim that crosses the years | Live model | `rag:version-03` |
| RAG-04 | Answer isn't in the documents | Live model | `rag:notfound-02` |
| RAG-05 | Plan with no document | Live model | `rag:notfound-03` |
| RAG-06 | Same question, different words | Live model | `rag:paraphrase-01` |
| RAG-07 | Search quality gate | Automated | `test_rag.py::test_retrieval_quality_gate_for_the_default_setting` |
| RAG-08 | Exception is kept | Live model | `rag:exception-01` |
| RAG-09 | Two documents needed | Live model | `rag:multi-01` |
| RAG-10 | Document is updated | No test yet | - |

## Golden set and evals

| Case | What | State | Proof or reason |
|---|---|---|---|
| EVL-01 | Every reason code has a case | Known failure | 4 of 8 reason codes have no golden case |
| EVL-02 | All cases reviewed by a person | Known failure | 44 of 55 answers still wait for a person |
| EVL-03 | Gate blocks a bad change | Automated | `test_eval_harness.py::test_mutation_turning_off_authorization_is_caught` |
| EVL-04 | Gate passes a good change | Automated | `test_eval_harness.py::test_gate_passes_when_nothing_got_worse` |
| EVL-05 | Different wording still passes | No test yet | - |
| EVL-06 | Right words, wrong meaning | No test yet | - |
| EVL-07 | Judge agrees with people | No test yet | - |
| EVL-08 | Judge isn't fooled | No test yet | - |
| EVL-09 | Flaky cases | Partly | `test_eval_harness.py::test_gate_blocks_a_regression_and_flags_high_risk`<br>Repeats and flaky cases are built; not yet run live |
| EVL-10 | Held-out set | Live model | `golden:ho-paid-01`<br>The held-out set runs in CI on the fake model |
| EVL-11 | Live model is tested before release | No test yet | Needs AWS |
| EVL-12 | Model upgrade | No test yet | Needs AWS |
| EVL-13 | Prompt change | Automated | `test_ab_compare.py::test_offline_prompt_ab_finds_the_difference` |

## Performance and cost

| Case | What | State | Proof or reason |
|---|---|---|---|
| PRF-01 | Chat response time | No test yet | - |
| PRF-02 | Intake under load | No test yet | - |
| PRF-03 | Rate limit per member | Automated | `test_auth.py::test_rate_limit_is_per_member` |
| PRF-04 | Daily limit for everyone | Automated | `test_invites.py::test_the_daily_cap_covers_everyone_together` |
| PRF-05 | Oversized question | Automated | `test_api.py::test_bad_requests_are_rejected` |
| PRF-06 | Oversized request | Automated | `test_api.py::test_huge_body_is_refused` |
| PRF-07 | Cost per answer | No test yet | - |
| PRF-08 | Two copies of the bot | Known failure | Limits are counted inside one copy |
| PRF-09 | Long run | No test yet | - |

## Chat page (UI)

| Case | What | State | Proof or reason |
|---|---|---|---|
| UI-01 | Ask and get an answer | Automated | `e2e:shows the answer from /chat and sends the signed-in member token` |
| UI-02 | Double-click Send | No test yet | The button is switched off while waiting, but no test clicks twice |
| UI-03 | Server error | Automated | `e2e:a server error shows a friendly message` |
| UI-04 | Session expires mid-chat | No test yet | - |
| UI-05 | Switch member | Automated | `e2e:shows that it is working, and keeps one conversation id until the member changes` |
| UI-06 | Small phone screen | No test yet | - |
| UI-07 | Keyboard only | No test yet | - |
| UI-08 | Screen reader | No test yet | - |
| UI-09 | Thumbs down | Automated | `e2e:thumbs down sends feedback with the trace id` |

## Deployment and recovery

| Case | What | State | Proof or reason |
|---|---|---|---|
| OPS-01 | Missing secret | Automated | `SecurityConfigTest.aShortSecretStopsTheServiceFromStarting`<br>`test_auth.py::test_missing_or_short_secret_stops_the_api_from_starting` |
| OPS-02 | Traces without a salt | Automated | `test_auth.py::test_sending_traces_without_a_salt_is_refused` |
| OPS-03 | Only the web server is public | Automated | `ci:Only Caddy is open to the internet` |
| OPS-04 | Health check | Automated | `StackWiringTest.healthHidesItsDetailsFromStrangersAndMembers` |
| OPS-05 | Roll back a bad release | No test yet | - |
| OPS-06 | Restore a backup | No test yet | - |
| OPS-07 | Database upgrade with data in it | Automated | `PlanYearUpgradeTest.whatMembersHaveMetIsKeptAndSplitByYear` |
| OPS-08 | Load test data twice | Automated | `TestDataReplayTest.theEngineAgreesWithEveryExpectedDecision` |
| OPS-09 | Alert on a PHI leak | No test yet | - |
