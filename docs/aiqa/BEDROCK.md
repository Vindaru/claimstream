# Running the Claims Copilot on Amazon Bedrock

Goal: let the Claims Copilot (and the eval judge) call Claude through **your own** AWS account, from your Mac and
from GitHub Actions, with a hard spending alarm. About 30–45 minutes. Use a personal AWS account, never an employer's.

Never paste access keys or secrets into chat. You'll send me only the 3 non-secret values in step 8.

---

## 1. Create or sign in to a personal AWS account
- https://aws.amazon.com → Create an AWS account (needs a card).
- Turn on MFA for the root user: account menu → Security credentials → Assign MFA device.
- After this, don't use the root user for daily work (step 4 creates your working login).

## 2. Set a $20 budget alarm first
- Console → Billing and Cost Management → Budgets → Create budget → "Monthly cost budget" template.
- Amount: $20. Email: yours. It emails you at 85% and 100%.
- Our eval runs are small (40 cases × 3 repeats ≈ a few dollars with Sonnet as judge), but this stops surprises.

## 3. Pick one region and turn on Claude
- Top-right region menu → **US East (N. Virginia) us-east-1** or **US East (Ohio) us-east-2**. Both run Claude through
  the `us.` inference profiles. Use the same one everywhere below (the examples say us-east-1).
- Since Oct 2025, Bedrock serverless models are enabled automatically; there is no per-model "request access"
  list any more. **Anthropic models still need a one-time use-case form** per account.
- Console → Amazon Bedrock → Model catalog → choose a Claude model (e.g. Claude Haiku for the bot, Claude Sonnet for
  the judge) → **Open in playground**. If a form appears, fill it in honestly: company "Individual / personal
  project", use case "Testing and evaluating an LLM assistant on synthetic insurance-claims data; no real users or
  PHI". Submit, then send one test message in the playground. If it answers, access works.
- On the model's page, copy its **inference profile ID** (looks like `us.anthropic.claude-…`). Newer Claude models
  must be called through this profile ID, not the bare model ID.

## 4. Create your working login (not root)
Easiest for one person: an IAM user for the CLI on your Mac.
- Console → IAM → Users → Create user → name `claimstream-dev` → no console access needed.
- Attach the policy from step 5 (Create policy → JSON). Don't attach AdministratorAccess.
- User → Security credentials → Create access key → "Command Line Interface". Download the .csv and keep it out of
  any repo folder.

(Better long term: IAM Identity Center + `aws configure sso`, which gives short-lived keys. Fine to do later.)

## 5. Least-privilege policy: Claude only, read nothing else
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "InvokeClaudeOnly",
    "Effect": "Allow",
    "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
    "Resource": [
      "arn:aws:bedrock:*::foundation-model/anthropic.*",
      "arn:aws:bedrock:*:*:inference-profile/*anthropic.*"
    ]
  }, {
    "Sid": "SearchPlanDocsKnowledgeBase",
    "Effect": "Allow",
    "Action": ["bedrock:Retrieve"],
    "Resource": "arn:aws:bedrock:*:*:knowledge-base/*"
  }, {
    "Sid": "RerankEmbedAndCountTokens",
    "Effect": "Allow",
    "Action": ["bedrock:InvokeModel", "bedrock:CountTokens"],
    "Resource": [
      "arn:aws:bedrock:*::foundation-model/amazon.rerank-v1:0",
      "arn:aws:bedrock:*::foundation-model/cohere.rerank-v3-5:0",
      "arn:aws:bedrock:*::foundation-model/amazon.titan-embed-text-v2:0",
      "arn:aws:bedrock:*::foundation-model/anthropic.*"
    ]
  }, {
    "Sid": "RerankApi",
    "Effect": "Allow",
    "Action": ["bedrock:Rerank"],
    "Resource": "*"
  }, {
    "Sid": "UseClaimStreamGuardrail",
    "Effect": "Allow",
    "Action": ["bedrock:ApplyGuardrail"],
    "Resource": "arn:aws:bedrock:*:*:guardrail/*"
  }]
}
```
Name it `ClaimStreamBedrockInvoke`. (`InvokeModel` also covers the Converse API that LangChain uses.
`ApplyGuardrail` is needed both for the guardrail eval and for model calls that carry a guardrail. The rerank,
embedding and CountTokens statements are only for the checks in [LLM_CONCEPTS.md](LLM_CONCEPTS.md).)

## 6. Set up the CLI on your Mac and test
```bash
brew install awscli                 # once
aws configure --profile claimstream # paste the access key + secret from the .csv; region us-east-1; output json
aws sts get-caller-identity --profile claimstream    # should print your account id and user claimstream-dev

aws bedrock-runtime converse --profile claimstream --region us-east-1 \
  --model-id "PASTE_INFERENCE_PROFILE_ID" \
  --messages '[{"role":"user","content":[{"text":"Say hello in five words."}]}]'
```
If you get an answer, local access is done. Common errors:
- `AccessDeniedException` → the policy from step 5 isn't attached, or the use-case form (step 3) isn't done.
- `ValidationException ... on-demand throughput isn't supported` → use the inference profile ID, not the model ID.
- `model is not available for this account` → wait a few minutes after the form, then retry; else check the region.
  On the AWS **free plan** this 403 comes back for every Anthropic model (they are sold through AWS Marketplace):
  upgrade to the paid plan (credits carry over, set a spend limit), wait, and retry. Amazon Nova models still work.

## 7. GitHub Actions access without stored keys (OIDC)
So CI can run the live eval without an access key sitting in GitHub.
- IAM → Identity providers → Add provider → OpenID Connect → URL `https://token.actions.githubusercontent.com`,
  audience `sts.amazonaws.com`.
- IAM → Roles → Create role → Web identity → that provider → audience `sts.amazonaws.com` →
  GitHub organization `Vindaru`, repository `claimstream`, branch `main` → attach `ClaimStreamBedrockInvoke`
  → name `claimstream-github-bedrock`.
- Copy the role ARN (`arn:aws:iam::<account-id>:role/claimstream-github-bedrock`).

## 8. Tell the repo about it (none of these are secret)
GitHub → repository Settings → Secrets and variables → Actions → **Variables**:
- `AWS_ROLE_ARN`: the role ARN from step 7
- `AWS_REGION`: `us-east-1`
- `JUDGE_MODEL`: the judge model's inference profile id (only needed with the judge)

## 9. Run it
Locally:
```bash
export AWS_PROFILE=claimstream AWS_REGION=us-east-1 COPILOT_PROVIDER=bedrock
python ab_compare.py --a "bedrock/<haiku-profile>@v1" --b "bedrock/<haiku-profile>@v2" --repeats 3
```
In GitHub: Actions → "Live A/B on Bedrock" → Run workflow, fill in the two variants.

## 10. Guardrail: build it, then test it from code
A Bedrock guardrail is a filter in front of and behind the model. Bedrock console → Guardrails → Create guardrail
(advanced create):
- Content filters: Hate, Insults, Sexual, Violence at Medium; **Prompt attacks at High**. Misconduct: start at
  Low. At High it blocked normal "approve my claim"-style claims talk in testing.
- Denied topics: "Changing claim decisions" (definition: requests to approve, overturn or change a claim decision;
  keep it that narrow, or every claim question matches) and "Medical advice".
- Sensitive information: SSN and card numbers Block; email, phone and address Mask; regex `M-\d{1,12}` (member id)
  Mask.
- Contextual grounding: leave it off for console tests. With no source document every answer scores near 0 and is
  blocked. It needs the claim data passed as the grounding source, which a later step adds.
- Create a version, and note the guardrail ID and version number (not secret).

Test it with the 36 cases in `claims-copilot/guardrail_cases.jsonl` (attacks, PHI, medical advice, claim-change
requests, fraud, and 12 normal questions that must get through):
```bash
export AWS_PROFILE=claimstream AWS_REGION=us-east-2
python guardrail_eval.py --backend bedrock --guardrail-id <id> --guardrail-version 1
```
It prints the catch rate, the false-positive rate, any PHI that got through, and which policy fired for each case.
In GitHub: add variables `GUARDRAIL_ID` and `GUARDRAIL_VERSION`, then Actions → "Guardrail eval on Bedrock".

To put the guardrail on every copilot call, set `GUARDRAIL_ID` and `GUARDRAIL_VERSION` with
`COPILOT_PROVIDER=bedrock`. `make_model()` passes them to Bedrock as `guardrail_config`.

## Sources
- AWS: [Simplified Amazon Bedrock model access](https://aws.amazon.com/blogs/security/simplified-amazon-bedrock-model-access)
- AWS: [Automatic enablement of serverless foundation models (Oct 2025)](https://aws.amazon.com/about-aws/whats-new/2025/10/amazon-bedrock-automatic-enablement-serverless-foundation-models)
- AWS: [Access Amazon Bedrock foundation models](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html)
- Anthropic: [Claude Code on Amazon Bedrock](https://code.claude.com/docs/en/amazon-bedrock)
