# ClaimStream: What Claim Reason Codes Mean

All content is synthetic, written for testing.

## DUPLICATE_CLAIM

The claim matches another claim already processed for the same member, provider, date of service and service.
It is denied so the same service is not paid twice. If it was a real second service, the provider sends a
corrected claim; members do not need to appeal.

## COVERAGE_TERMINATED

The member's coverage had ended before the date of service. The claim is denied. If you believe your coverage
was active, contact member services with proof of coverage; you can also appeal within 180 days.

## PROVIDER_VISIT_LIMIT

The provider billed more visits in one day than the review limit of 25. The claim is pended, not denied, and a
claims reviewer checks it, usually within 10 business days.

## ELIGIBILITY_UNAVAILABLE

The eligibility system could not be reached when the claim arrived. The claim is pended, not denied, and is
retried automatically every 6 hours for up to 3 days.

## PRIOR_AUTH_REQUIRED

The service needed prior authorization and none was on file. See the Prior Authorization guide for who pays.
