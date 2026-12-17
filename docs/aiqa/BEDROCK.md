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
- Top-right region menu → **US East (N. Virginia) us-east-1** (widest Claude availability). Use it everywhere.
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
  }]
}
```
Name it `ClaimStreamBedrockInvoke`. (`InvokeModel` also covers the Converse API that LangChain uses.)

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

## Sources
- AWS: [Simplified Amazon Bedrock model access](https://aws.amazon.com/blogs/security/simplified-amazon-bedrock-model-access)
- AWS: [Automatic enablement of serverless foundation models (Oct 2025)](https://aws.amazon.com/about-aws/whats-new/2025/10/amazon-bedrock-automatic-enablement-serverless-foundation-models)
- AWS: [Access Amazon Bedrock foundation models](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html)
- Anthropic: [Claude Code on Amazon Bedrock](https://code.claude.com/docs/en/amazon-bedrock)
