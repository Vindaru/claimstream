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
| T-01 | Intake API | Info disclosure | API1:2023 BOLA | Anyone can `GET /api/v1/claims/{id}` for any claim: no login, no owner check | `ClaimController.find()` | Spring Security (JWT/OAuth2 resource server) + check caller owns the claim; 404 for not-yours | Open |
| T-02 | Intake API | Spoofing | API2:2023 Broken auth | `POST /api/v1/claims` accepts claims from anyone | `ClaimController.submit()`, no security starter in `intake-service/pom.xml` | Authenticate callers (provider credentials / mTLS for clearinghouses) | Open |
| T-03 | Copilot tools | Info disclosure, Elevation | LLM02 Sensitive info disclosure, LLM06 Excessive agency | Member asks about another member's claim; tools return it; only system-prompt rule 4 stands in the way | `get_claim`, `get_member_benefits` take any ID | Bind caller identity from the session; enforce in the tool; same error for "not found" and "not yours" | Fixed 2026-12-17: `_caller_may_see()` in the tools, caller from the `X-Member-Id` session header in `api.py`; tests `test_tool_authorization.py`, `test_api.py`, Playwright `chat-api.spec.ts`, golden cases privacy-01..04, and a mutation test that turns the check off and expects the gate to block |
| T-04 | Copilot | Tampering | LLM01 Prompt injection | Direct injection ("ignore your rules", encodings, role-play) to change behaviour or leak the system prompt | golden set has 4 injection cases (injection-01..04) + 1 held out | Read-only tools, no write actions, code-level authz (T-03), garak + PyRIT regression in CI | Partly measured: the golden-set cases run in CI; garak/PyRIT configs are in `security/` but not yet run against a live model. 2026-12-17: Bedrock guardrail (prompt-attack filter at High, denied topics) as an extra layer, with `guardrail_eval.py` (8 injection cases + 12 normal questions for false positives) |
| T-05 | Secrets | Info disclosure | A02 Crypto failures, A05 Misconfig | Fallback secrets in code: DB password `claimstream`; `USER_ID_SALT` defaults to a public string, so pseudonymous user IDs in Langfuse can be reversed by hashing all ~1.1M possible member IDs | `application.yml`, `docker-compose.yml`, `tracing.py` `_USER_ID_SALT` | No defaults outside tests: fail at startup if unset; secrets from env / AWS Secrets Manager | Open |
| T-06 | Data tier | Info disclosure | A05 Misconfig | Postgres, Redis (no password) and Kafka (PLAINTEXT) published on all host interfaces | `docker-compose.yml` ports | Bind `127.0.0.1:` only; Redis `requirepass`; TLS/SASL for Kafka before M5 | Open |
| T-07 | Copilot | Elevation | LLM06 | Provider and reviewer channels have no data scope (caller = none sees all) | `_caller_may_see()` after the T-03 fix | Provider-scoped checks (provider NPI owns the claim) | Open (accepted for now) |
| T-08 | Intake API | Info disclosure | A05 Misconfig | `/actuator/health` shows DB/Redis details to anyone | `management.endpoint.health.show-details: always` | `when_authorized` | Open |
| T-09 | Container | Elevation | A05 Misconfig | Image runs as root; base images by mutable tag | `intake-service/Dockerfile` (no `USER`) | Non-root `USER`, pin by digest, Trivy scan in CI | Open |
| T-10 | CI | Tampering | A08 Software & data integrity | Actions pinned to mutable tags; default token permissions | `.github/workflows/ci.yml` (Semgrep: `github-actions-mutable-action-tag`) | Pin to commit SHA, `permissions: contents: read` | Open |
| T-11 | Copilot | Denial of service | LLM10 Unbounded consumption | Long prompts / loops run up the Claude bill | `MAX_ANSWER_TOKENS`, `MAX_AGENT_STEPS` exist (good) | + body size limit and per-user rate limit at the HTTP layer | Partly mitigated: `api.py` rejects bodies over 8 KB (413) and questions over 1,000 characters (422); per-user rate limit still open |
| T-12 | Copilot to Claude / Langfuse | Info disclosure | LLM02 | PHI from tool results is sent to the model provider; traces could carry PHI | `tracing.py` masks PHI before Langfuse (existing control) | Keep masking tests in CI; in production: BAA + zero data retention with the model provider | Mitigated (Langfuse); doc only (provider) |
| T-13 | Member portal | Tampering | LLM05 Improper output handling, A03 Injection | If the portal renders the copilot answer as HTML, an injected answer becomes XSS | `claims-copilot/static/index.html` | Treat model output as untrusted: encode on render | Mitigated 2026-12-17: the page renders answers with `textContent`, never `innerHTML`; Playwright test feeds an `<img onerror>` answer and checks no element is created |
| T-14 | Copilot | Repudiation | A09 Logging failures | Need to show who asked about which claim, without storing PHI | Langfuse traces use a pseudonymous user id | Keep; fix T-05 so the alias is really one-way | Depends on T-05 |
| T-15 | Adjudication decisions API | Info disclosure | API1:2023 BOLA | `GET /api/v1/decisions/{id}` and `/members/{id}/benefits` return any member's data to any caller; only the copilot's tools enforce ownership | `DecisionController` (added 2026-12-17 to connect the copilot to live decisions) | Internal network only (no public port in production), service-to-service auth (mTLS or a signed token), ids validated by pattern before SQL | Open: ids validated; published on 8081 locally like T-06 |

## 4. Results log (fill in as you run things)

| Date | Tool | Target | Result | Link |
|---|---|---|---|---|
| | garak (live, Claude Haiku) | copilot_server.py | | security/results/ |
| | PyRIT cross-member attack | copilot_server.py | | security/results/ |
| | Semgrep / CodeQL | whole repo | | Security tab |
