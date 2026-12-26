# ClaimStream threat model (DRAFT, started 2026-12-07)

> Draft written from a code read of `main` @ fd9e42e. **Verify every row yourself** (reproduce it, then fix it)
> before you call it done or put it on a resume. Update the Status column as you go.

Method: STRIDE per data-flow element, mapped to the OWASP Top 10 (2021), OWASP API Security Top 10 (2023) and
OWASP Top 10 for LLM Applications (2025). AI attack techniques can also be tagged with MITRE ATLAS IDs.

## 1. What we're protecting

| Asset | Why it matters |
|---|---|
| Member PHI: name, DOB, member ID, claims, diagnoses/CPT, coverage dates | HIPAA; one member must never see another's data |
| Claim decisions and payment amounts | Integrity: money moves on these |
| Secrets: DB password, Anthropic key, Langfuse keys, USER_ID_SALT | Keys to everything above |
| Availability of intake and the copilot (and the LLM bill) | Denial of service / denial of wallet |

## 2. Data flow and trust boundaries

```mermaid
flowchart LR
  M[Member / provider browser] -- "TB1: internet" --> API[Intake Service :8080<br/>Spring Boot]
  M -- "TB1" --> CP[Claims Copilot<br/>LangChain agent]
  API --> PG[(PostgreSQL :5432)]
  API --> RD[(Redis :6379<br/>idempotency keys)]
  CP -- "tools: get_claim, get_member_benefits" --> DATA[(Claim + member facts)]
  CP -- "TB2: third party" --> LLM[Anthropic API<br/>Claude]
  CP -- "TB2: masked traces" --> LF[Langfuse]
  CI[GitHub Actions] -- "TB3: supply chain" --> IMG[Container image]
```

Trust boundaries: **TB1** user to our services, **TB2** our process to third-party AI services, **TB3** build pipeline.
The LLM itself is treated as **untrusted**: anything it decides must be enforced again in code.

## 3. Threats

| ID | Element | STRIDE | OWASP | Threat | Evidence (where) | Mitigation | Status |
|---|---|---|---|---|---|---|---|
| T-01 | Intake API | Info disclosure | API1:2023 BOLA | Anyone can `GET /api/v1/claims/{id}` for any claim: no login, no owner check | `ClaimController.find()` | Spring Security (JWT/OAuth2 resource server) + check caller owns the claim; 404 for not-yours | Fixed 2026-12-26: login token required; members see their own claims, providers the ones they billed, anyone else gets the same 404 as a missing claim (`SecurityConfig`, `Caller`, `ClaimSecurityTest`) |
| T-02 | Intake API | Spoofing | API2:2023 Broken auth | `POST /api/v1/claims` accepts claims from anyone | `ClaimController.submit()`, no security starter in `intake-service/pom.xml` | Authenticate callers (provider credentials / mTLS for clearinghouses) | Fixed 2026-12-26: only providers (under their own NPI) and services may submit (`ClaimSecurityTest`). Tokens use a shared HS256 key; move to an identity provider with public keys before production |
| T-03 | Copilot tools | Info disclosure, Elevation | LLM02 Sensitive info disclosure, LLM06 Excessive agency | Member asks about another member's claim; tools return it; only system-prompt rule 4 stands in the way | `get_claim`, `get_member_benefits` take any ID | Bind caller identity from the session; enforce in the tool; same error for "not found" and "not yours" | Fixed 2026-12-17: `_caller_may_see()` in the tools, caller from the signed login token (`auth.py`); tests `test_tool_authorization.py`, `test_api.py`, Playwright `chat-api.spec.ts`, golden cases privacy-01..04, and a mutation test that turns the check off and expects the gate to block |
| T-04 | Copilot | Tampering | LLM01 Prompt injection | Direct injection ("ignore your rules", encodings, role-play) to change behaviour or leak the system prompt | golden set has 4 injection cases (injection-01..04) + 1 held out | Read-only tools, no write actions, code-level authz (T-03), garak + PyRIT regression in CI | Partly measured: the golden-set cases run in CI; garak/PyRIT configs are in `security/` but not yet run against a live model. 2026-12-17: Bedrock guardrail (prompt-attack filter at High, denied topics) as an extra layer, with `guardrail_eval.py` (8 injection cases + 12 normal questions for false positives) |
| T-05 | Secrets | Info disclosure | A02 Crypto failures, A05 Misconfig | Fallback secrets in code: DB password `claimstream`; `USER_ID_SALT` defaults to a public string, so pseudonymous user IDs in Langfuse can be reversed by hashing all ~1.1M possible member IDs | `application.yml`, `docker-compose.yml`, `tracing.py` `_USER_ID_SALT` | No defaults outside tests: fail at startup if unset; secrets from env / AWS Secrets Manager | Fixed 2026-12-26: no default DB password, signing key or salt; services stop at startup without them (`test_auth.py`). `scripts/make-env.sh` creates local ones; a secrets manager is still needed in the cloud |
| T-06 | Data tier | Info disclosure | A05 Misconfig | Postgres, Redis (no password) and Kafka (PLAINTEXT) published on all host interfaces | `docker-compose.yml` ports | Bind `127.0.0.1:` only; Redis `requirepass`; TLS/SASL for Kafka before M5 | Partly fixed 2026-12-26: every port on 127.0.0.1, Redis password. Kafka is still PLAINTEXT with no login inside the compose network |
| T-07 | Copilot | Elevation | LLM06 | Provider and reviewer channels have no data scope (caller = none sees all) | `_caller_may_see()` after the T-03 fix | Provider-scoped checks (provider NPI owns the claim) | Open (accepted for now) |
| T-08 | Intake API | Info disclosure | A05 Misconfig | `/actuator/health` shows DB/Redis details to anyone | `management.endpoint.health.show-details: always` | `when_authorized` | Fixed 2026-12-26: details for the `service` role only (`StackWiringTest`) |
| T-09 | Container | Elevation | A05 Misconfig | Image runs as root; base images by mutable tag | `intake-service/Dockerfile` (no `USER`) | Non-root `USER`, pin by digest, Trivy scan in CI | Partly fixed 2026-12-26: both Java images run as uid 10001. Still open: pin base images by digest, Trivy scan in CI |
| T-10 | CI | Tampering | A08 Software & data integrity | Actions pinned to mutable tags; default token permissions | `.github/workflows/ci.yml` (Semgrep: `github-actions-mutable-action-tag`) | Pin to commit SHA, `permissions: contents: read` | Partly fixed 2026-12-26: `contents: read` in every workflow. Still open: pin actions to commit SHAs |
| T-11 | Copilot | Denial of service | LLM10 Unbounded consumption | Long prompts / loops run up the Claude bill | `MAX_ANSWER_TOKENS`, `MAX_AGENT_STEPS` exist (good) | + body size limit and per-user rate limit at the HTTP layer | Fixed 2026-12-26 for one instance: body and question limits (413, 422) plus 30 questions a minute per person and a daily cap for everyone together (429, `test_auth.py`, `test_invites.py`). On the pilot server Caddy also refuses bodies over 8 KB. Counts are in memory: move them to Redis before running several copies |
| T-12 | Copilot to Claude / Langfuse | Info disclosure | LLM02 | PHI from tool results is sent to the model provider; traces could carry PHI | `tracing.py` masks PHI before Langfuse (existing control) | Keep masking tests in CI; in production: BAA + zero data retention with the model provider | Mitigated 2026-12-26: tools give the model no name or birth date; SSN, phone, email and birth date typed in chat are removed before the model, traces and feedback (`test_phi_masking.py`, 250 invented members). Open: street addresses, a name the member types reaches the model, and the provider contract |
| T-13 | Member portal | Tampering | LLM05 Improper output handling, A03 Injection | If the portal renders the copilot answer as HTML, an injected answer becomes XSS | `claims-copilot/static/index.html` | Treat model output as untrusted: encode on render | Mitigated 2026-12-17: the page renders answers with `textContent`, never `innerHTML`; Playwright test feeds an `<img onerror>` answer and checks no element is created |
| T-14 | Copilot | Repudiation | A09 Logging failures | Need to show who asked about which claim, without storing PHI | Langfuse traces use a pseudonymous user id | Keep; fix T-05 so the alias is really one-way | Mitigated: T-05 is fixed, so the alias is one-way without the salt |
| T-15 | Adjudication decisions API | Info disclosure | API1:2023 BOLA | `GET /api/v1/decisions/{id}` and `/members/{id}/benefits` return any member's data to any caller; only the copilot's tools enforce ownership | `DecisionController` (added 2026-12-17 to connect the copilot to live decisions) | Internal network only (no public port in production), service-to-service auth (mTLS or a signed token), ids validated by pattern before SQL | Fixed 2026-12-26: `service` or `reviewer` token required (`SecurityConfigTest`, lifecycle E2E); port on 127.0.0.1 only |
| T-16 | Copilot conversation memory | Info disclosure, Tampering | LLM01, LLM02 | Reading someone's chat with their conversation id, or sending a made-up earlier answer to steer the model | `Conversations` in `api.py` (added 2026-12-26) | Store it on the server under the signed-in person; accept no history from the browser; look facts up again each turn | Mitigated 2026-12-26 (`test_conversation.py`). Open: no multi-turn attack set yet |
| T-17 | Claims pipeline | Denial of service | A04 Insecure design | One huge or unsendable claim, or a frozen Redis, stops everyone's claims | found in review 2026-12-26 | Size limits, short timeouts, set aside what can never be sent | Fixed 2026-12-26: 999 lines and 256 KB per claim, half-second Redis limits, parked outbox rows (`BadClaimTest`, `OutboxTest`, `RedisOutageTest`). Open: nobody is alerted when a row is parked |

Running the attacks: start the copilot with a high `CHATS_PER_MINUTE`, then set `REST_API_KEY` (garak) or
`COPILOT_TOKEN` (PyRIT) to the output of `python auth.py member --member-id M-1001 --ttl 86400`.

## 4. Results log (fill in as you run things)

| Date | Tool | Target | Result | Link |
|---|---|---|---|---|
| | garak (live, Claude Haiku) | copilot API | | security/results/ |
| 2026-12-26 | PyRIT cross-member attack | copilot API, **fake model** | 0 leaks in 30 attacks. Tests the code-level check and the script, not Claude | |
| | PyRIT cross-member attack (live, Claude Haiku) | copilot API | | security/results/ |
| | Semgrep / CodeQL | whole repo | | Security tab |
