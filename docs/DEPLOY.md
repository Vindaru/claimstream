# Putting the pilot online (AWS)

One server runs the whole stack from `docker-compose.yml` + `docker-compose.prod.yml`. Caddy serves the chat page over
HTTPS; every other port stays private to the server. Claude runs on Bedrock through the server's own IAM role, so there
are no AWS keys to copy.

**Synthetic data only.** This is a pilot with made-up members and claims. It is not set up for real health information.

| Item | Rough monthly cost (us-east-1, check the [AWS calculator](https://calculator.aws)) |
|---|---|
| `t3.medium` server, 30 GB disk, public address | about $36 |
| Claude Haiku 4.5, a few hundred questions in total | a few dollars |
| Claude Haiku 4.5, 300 questions every day (the cap) | very roughly $45 |

## Before you start
1. An AWS account with MFA, signed in as an admin user, not root ([BEDROCK.md](aiqa/BEDROCK.md), step 1).
2. Bedrock answers you: open Claude Haiku 4.5 in the Bedrock playground, fill in the one-time form if it appears, and
   send a test message ([BEDROCK.md](aiqa/BEDROCK.md), step 3). Use **us-east-1** or **us-east-2** here and below.
3. The code you want to run is on `main` (or note the branch name for `GitRef`).

## 1. Create the server
1. AWS console, same region → CloudFormation → Create stack → With new resources → Upload a template file →
   `deploy/aws.yaml`.
2. Stack name `claimstream-pilot`, your email in `AlertEmail`, keep the other defaults.
3. Tick "I acknowledge that AWS CloudFormation might create IAM resources" and create it. Wait for `CREATE_COMPLETE`.
4. AWS may email you to confirm the budget alerts. The budget only warns; it does not switch anything off.

It creates the server, its address, the budget, and a role that may only call Claude. There is no SSH port.

## 2. Start ClaimStream
Stack → Outputs → open the `OpenShell` link and press Connect. In that shell:

```bash
ls /opt/claimstream-ready
```

"No such file" means the server is still installing; try again in a few minutes. Then:

```bash
cd /opt/claimstream && sudo ./deploy/setup.sh
```

This makes random secrets, builds the images (allow 10 to 20 minutes the first time), starts everything and submits the sample claims.
It ends with your address, like `https://1-2-3-4.sslip.io`. To use your own domain, point its A record at the
`PublicIp` output first, then run `sudo ./deploy/setup.sh demo.example.com`.

## 3. Check the real model before inviting anyone
CI only tests a free stand-in, so run the 45 golden cases on Claude, with the prompt the server uses (costs well under
a dollar):

```bash
sudo docker compose run --rm --user root -e ADJUDICATION_URL= copilot-api python eval_harness.py --live --no-gate --baseline none | tee ~/eval.txt
```

Look at every failed case. Don't invite testers while a high-risk one (safety, privacy, money) fails. The first live
run scored 36/40 with prompt v1; this server uses v3, which has not been measured on Claude yet.

## 4. Invite testers
One link per person, good for 14 days. Use a code, not a name: it is saved with their feedback. Keep your own list of
who has which code.

```bash
sudo docker compose exec copilot-api python auth.py invite --member-id M-1001 --tester t-01 --site https://YOUR-ADDRESS
```

| Sample member | Good questions |
|---|---|
| `M-1001` Maria | Why is my claim denied? What can I do about it? What will my next $150 visit cost me? |
| `M-2002` James | Why was CLM-5003 denied? |

Anyone with a link can use it, so ask testers not to pass it on.

## 5. Run it

| To | Run in `/opt/claimstream` |
|---|---|
| Read the feedback | `sudo docker compose exec copilot-api cat data/feedback.jsonl` |
| Cut off a tester | add `REVOKED_INVITES=t-01,t-02` to `.env`, then `sudo docker compose up -d` (a session already open lasts up to an hour) |
| Change the limits | set `CHATS_PER_MINUTE` (each tester, default 10) or `CHATS_PER_DAY` (everyone, default 300) in `.env`, then `sudo docker compose up -d` |
| Stop all model spending now | `sudo docker compose stop copilot-api` |
| Use a Bedrock guardrail | set `GUARDRAIL_ID` and `GUARDRAIL_VERSION` in `.env`, then `sudo docker compose up -d` |
| Send traces to Langfuse Cloud | set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` in `.env`, then `sudo docker compose up -d` |
| Send claims through again after an outage or fix | `sudo docker compose exec copilot-api python replay_dead_letters.py` (Kafka keeps them for 7 days) |
| See events that could not be sent | `sudo docker compose exec postgres psql -U claimstream -c "SELECT id, topic, parked_at, park_reason FROM outbox WHERE parked_at IS NOT NULL"` (use `adjudication.outbox` for decisions) |
| See errors | `sudo docker compose logs --tail 100 copilot-api` |
| Update to the latest code | `sudo git pull && sudo ./deploy/setup.sh` |

Members, plans, providers, rates and rule settings are tables in the `adjudication` schema. To see or change them:

```bash
sudo docker compose exec postgres psql -U claimstream -c "SELECT * FROM adjudication.members LIMIT 5"
```

`plan_amendments` holds a plan's new amounts from a year on, for example GOLD-PPO from 2027.

A changed row counts for the next claim and the next question. `rule_settings` and `covered_services` are read when the
adjudication service starts. Use invented people only.

`.env` belongs to root: edit it with `sudo nano .env`.

## 6. Take it down
CloudFormation → `claimstream-pilot` → Delete. This removes the server **and everything on it, including feedback**, so
copy that first. Charges for the server stop.

## What this is not
- One server: if it stops, the demo is down. No backups.
- Invite links stand in for real sign-in (threat model T-02).
- Kafka is a single broker without encryption, reachable only inside the server (T-06).
- Limits are counted in memory, so restarting the copilot resets them (and conversations). The daily one counts questions, not dollars.
