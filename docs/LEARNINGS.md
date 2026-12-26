# What we learned

Things that went wrong or surprised us, what we changed, and the rule we took from it. Newest first.

## The first real session (2026-12-26, live on AWS)

| What happened | Why | What we changed | Rule |
|---|---|---|---|
| "What will my next $150 visit cost me?" was answered with "what is your member ID?" | The tools demanded an ID and nothing told the model who was signed in. **Every golden question about the member's own claims or costs typed an ID**, so no test could show it. | Tools use the signed-in member. Five cases worded like real users. | Take test questions from real users. Clean questions hide the worst gaps. |
| "Why is my claim denied" asked for a claim number | There was no way to list a member's claims | `list_member_claims` and an endpoint behind it | Try the product as a user who knows no IDs |
| "What can I do about it?" had no idea what "it" was | Every question was sent alone | The server remembers the last six turns for an hour | Chat means follow-ups. Test at least two turns. |
| First answer took about 10 seconds | An extra LLM call only to label the trace, a new client per question, AWS libraries loading on the first one | Label by simple rules, one client, loaded at startup, "Looking that up…" on the page. **Not re-timed on the server yet.** | Every LLM call must earn its wait |
| The page showed `**DUPLICATE_CLAIM**` with the stars | The page only shows plain text, for safety | Bold is built from text pieces; other markup stays text | Look at real output, not only at mocked output |
| A denied duplicate didn't say what it duplicated | The engine didn't pass it on | The decision names the original, and each reason has a next step | An explanation must answer "so what do I do?" |

## Hardcoded data (2026-12-26)

- **Data written in code spreads.** Members lived in Java, in Python, in the web page and in the list of names that
  traces must hide. Moving only the first would have broken the last: a member added in the database would have had
  their name sent to the tracing tool unmasked. Before moving data, search for every copy of it.
- **Facts go in a database, logic goes in code.** A coverage date is a fact. "Deny if coverage ended" is logic.
- **Trying to break it finds more than planned.** A load script with a wrong field name showed that the API answered
  with internal Java error text.

## Outages, money and privacy (2026-12-26, second review)

| What happened | Why | What we changed | Rule |
|---|---|---|---|
| With Redis frozen, one claim took two minutes | Our "Redis is down" test used a mock that failed **at once**. A real one goes silent, and the client waits a minute per command. | Half-second limits, and a test that freezes a real Redis | A mock fails politely. Test the outage with the real thing. |
| One event too large for Kafka stopped every claim behind it | The batch was sent or not sent as a whole, for ever | Limits at the door (999 lines, 256 KB), and an event that can never go is set aside with the reason | Tell "not now" from "never", and never let one block all |
| Claims sent during a database outage ended as dead letters after 4 seconds | Every error was treated alike | Wait for the database as long as it takes; only bad messages are set aside; a command to send them again | Retry what will heal. Set aside what won't. |
| The deductible never started again in January | It was one number per member | One per member and plan year, by the date of the visit | Put New Year, leap day and "sent late" in every money test |
| Two claims at once could use one deductible twice, or pay one visit twice | Each read the total before the other had saved | They wait for each other, per member and per provider and day | If two can read before one writes, test two at once |
| An SSN typed into the chat went to Claude, the traces and the feedback file | We masked what **our system** knew, not what a **person** may type | Cleaned at the door. The tools no longer give Claude a name or birth date. | The best place to protect data is before it is sent |

Two about the tests themselves:

- **A new test that passes before the fix proves nothing.** The Redis test was green at once, because it was talking to a
  different, healthy Redis. Now it first checks that it uses the one it is about to freeze.
- **A flaky test is a bug too.** One UI test passed for hours, then failed every time: it released a gate that did not
  exist yet. The page was fine. Find the race; don't press re-run.
- **Someone else's expected answers are worth more than your own.** 1,918 decisions worked out separately, compared to
  the cent, say more than a hundred tests written by the person who wrote the rules.

## Deploying

| What happened | Why | What we changed | Rule |
|---|---|---|---|
| Setup failed: connection refused | The containers were "up" but Java was still starting | Retry until the service listens | "Container started" is not "service ready" |
| Then it failed again: read timeout | The server had used up its CPU credit building images, so everything crawled (about a third of CPU time was withheld by AWS) | Timeouts are retried too. Safe, because each claim carries an idempotency key. | Fixing one error isn't fixing its kind. Later: build images in CI, not on the small server. |
| The server used prompt v1, but the rule for cost questions was only in v2 | The prompt version was a default nobody had checked | Version set in the compose file; the eval uses the served one | Evaluate exactly what you serve |
| Empty Langfuse keys switched on tracing without masking | "Set but empty" was read as "set" | Empty counts as missing, with a test | Test settings as missing, empty and wrong |
| A restart would have reset every deductible | They were kept in memory. The comment in the code said so; it wasn't raised before going live. | Kept in Postgres, in the same transaction as the decision | Go through the known shortcuts before a deployment |
| `YOUR_EMAIL` was pasted into a command as it was | The instructions had a placeholder | Commands that ask for the value | Write commands that work when pasted |

## Testing

- **The key can be wrong.** Two of the first live failures were errors in the answer key, and a third was a grader that
  read list numbering as invented amounts. The opposite happened too: "80" passed on "80%" while the total was wrong.
- **Money math belongs in code.** Claude got two of three deductible sums wrong. A tool now calculates and the model
  explains.
- **Privacy belongs in code too.** Asked about someone else's claim, the live copilot said it couldn't find it. That
  held because the tool refused, whatever the model intended.
- **A free fake model proves the harness, not the quality.** It runs on every push. Only a live run says anything
  about Claude.
- **Two test servers on one port** made good tests fail. Check what is already running before blaming the code.
- **Upgrade with old data in place.** Rehearse on a stack that already holds claims, then restart it. An empty database
  hides migration mistakes.
- **Order of checks matters.** A malformed provider number got "forbidden" instead of "bad request", because the
  ownership check ran before validation.

## Still not true

- The sample answers say a claim waiting for eligibility "is retried automatically". Nothing retries it yet (planned
  with M6).
- Prompt v3 has not been measured on real Claude.
