# Step 10: AWS plan (nothing is deployed until Vinay says OK)

Everything in this project already runs locally for $0. AWS is only for showing that the same
containers run in the cloud. This page is the plan, the cost estimate, and the guard rails.

## What goes where

```
 local (today)                         AWS (demo, ephemeral)
 ───────────────────────────────────   ─────────────────────────────────────────────
 moto S3 on :5000                  →   S3 bucket claims-policy-docs (private, SSE-S3)
 crew-worker container (Compose)   →   ECS Fargate task (0.25 vCPU / 0.5 GB), image in ECR
 Kafka container (Compose)         →   Kafka container as a 2nd Fargate task (demo only)
 controller / gate on your Mac     →   unchanged: runs on your Mac or in GitHub Actions
```

Code changes needed: none. The same env vars switch everything:
`EVAL_DOC_STORE=s3`, `AWS_ENDPOINT_URL` unset (real S3), `KAFKA_BOOTSTRAP=<kafka task address>:9092`.

## Why not Amazon MSK
MSK (managed Kafka) is the production choice, but it is the expensive part: a provisioned cluster
needs at least two brokers running all the time, and MSK Serverless bills per cluster-hour. For a
portfolio demo, Kafka as a container in the same Fargate cluster gives the same topics and code
path for cents, and it is deleted after the demo. In an interview: "in production I'd use MSK; for
the demo I ran the broker as a container to keep the bill near zero."

## Cost estimate (us-east-1, list prices as I know them; CHECK before approving)
Prices change. Before saying OK, put these exact items into the AWS Pricing Calculator
(calculator.aws) and compare. The budget alarm below catches anything the estimate misses.

| Item | Size | Approx. list price | Demo (2 hours) | If left running 30 days |
|---|---|---|---|---|
| S3 storage + requests | 3 docs, < 1 MB, a few hundred requests | $0.023/GB-month; requests fractions of a cent | ~$0.00 | ~$0.01 |
| Fargate: crew worker | 0.25 vCPU, 0.5 GB | ~$0.012/hour | ~$0.03 | ~$9 |
| Fargate: Kafka | 1 vCPU, 2 GB | ~$0.05/hour | ~$0.10 | ~$36 |
| Public IPv4 addresses | 2 tasks | ~$0.005/hour each | ~$0.02 | ~$7 |
| ECR image storage | ~0.2 GB | $0.10/GB-month | ~$0.02 | ~$0.02 |
| CloudWatch Logs | a few MB | $0.50/GB ingested | ~$0.00 | < $1 |
| **Total** | | | **well under $1** | **~$50+: never leave it running** |

Not used on purpose: NAT gateway (billed per hour even when idle), load balancer, MSK, RDS.

## Guard rails (in this order, before anything is created)
1. **Budget alarm** at $5/month with email alerts at 50% and 100% (AWS Budgets; the first two budgets are free).
2. **Everything tagged** `project=claims-eval-system`, so Cost Explorer shows exactly what it cost.
3. **One region** (us-east-1), **one teardown script** that deletes the ECS services, the cluster, the
   ECR repo and the bucket. Run it the same day.
4. **Measure, don't guess:** the next day, open Cost Explorer filtered by the tag. That number, not
   this table, is the "measured cost" for the interview story.

## Steps (only after OK)
1. Create the budget alarm; confirm the email arrives.
2. `aws s3 mb` the bucket and run `python -m evalsys.load_docs` without `AWS_ENDPOINT_URL`.
3. Push the eval-system image to ECR; create an ECS cluster with two Fargate tasks (Kafka, crew-worker).
4. From your Mac: `python -m evalsys.stream submit`, then `python -m evalsys.controller --source kafka`.
5. Screenshot the report card and the dashboard; run the teardown script; check Cost Explorer next day.
