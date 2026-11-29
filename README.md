# guarded-deploy

[![CI](https://github.com/Zeeqie/guarded-deploy/actions/workflows/ci.yml/badge.svg?event=pull_request)](https://github.com/Zeeqie/guarded-deploy/actions/workflows/ci.yml?query=event%3Apull_request)
[![CD](https://github.com/Zeeqie/guarded-deploy/actions/workflows/cd.yml/badge.svg?event=push)](https://github.com/Zeeqie/guarded-deploy/actions/workflows/cd.yml?query=event%3Apush)

The CD badge shows push-triggered deploys only; the deliberate fault-injection runs are manual dispatches (see [Results](#results)).

Every pull request is linted, tested and security-scanned. Every merge to `main` is built, deployed to AWS Lambda, smoke-tested before it gets traffic, checked again after, and **rolled back automatically** if either check fails. No AWS keys are stored anywhere.

The app is a deliberately boring URL shortener (FastAPI on Lambda + DynamoDB). **The pipeline is the product.**

## Demo

**A bad PR goes red in CI.** The failing test is caught by the `test` job, and the PR can't merge ([CI run](https://github.com/Zeeqie/guarded-deploy/actions/runs/46263418717)).

![A PR with a failing test: lint passes, the test job fails, security is skipped](docs/demo/ci-red.gif)

**A release rolls back on its own.** The new version takes traffic, its live check fails (injected on purpose), and the alias goes back to the previous version. Left: CD log. Right: the public `/health` polled once per second. Exposure: 13.936 s; rollback: 2.440 s ([CD run](https://github.com/Zeeqie/guarded-deploy/actions/runs/46264684924); how these were measured, and how the GIFs were made: [docs/demo](docs/demo/README.md)).

![CD log and a /health poller: the version flips to the new SHA, then back to the previous one](docs/demo/rollback.gif)

## Problem

"Merge and hope" deploys fail in three ways: bad code reaches users before anyone notices, rollback is a manual, untested procedure, and the pipeline holds long-lived cloud keys that are one leak away from a compromised account. This project closes all three, and measures how well it does so with real runs rather than claims.

## Architecture

**Pull request path** (`ci.yml`, required checks, enforced for admins too)

```mermaid
flowchart LR
    A[PR opened] --> L[Lint] --> T[Tests + coverage] --> S[Trivy scans] --> M[Merge to main]
```

**Main path** (`cd.yml` + `scripts/deploy.sh`)

```mermaid
flowchart LR
    P[Push to main] --> O[OIDC credentials] --> B[Build + scan] --> V[Publish vN] --> SM{Smoke test vN}
    SM -- fail --> K[Alias stays vN-1]
    SM -- pass --> AL[Move alias] --> LC{Live check}
    LC -- pass --> OK[Deployed]
    LC -- fail --> RB[Rollback to vN-1]
```

| Box | What actually runs |
|---|---|
| Lint | `ruff` (lint + format check), `shellcheck scripts/*.sh` |
| Tests + coverage | `pytest` with moto (no AWS), coverage gate ≥ 80%, `deploy.sh` against a fake `aws` CLI, IAM wildcard text scan, experiment-evidence rebuild |
| Trivy scans | build the `prod` image → `trivy image`; `trivy fs` for deps, secrets, IaC/Dockerfile misconfig + custom check GD-0001; fail on HIGH/CRITICAL |
| OIDC credentials | GitHub OIDC token → STS `AssumeRoleWithWebIdentity` → 1-hour creds; trust policy accepts only `main`, by immutable `sub` |
| Build + scan | skipped if `:<git-SHA>` is already in ECR (tags are immutable); else `docker build --target prod` (arm64, `--provenance=false`) → Trivy image gate → push |
| Publish vN | `aws lambda update-function-code --publish` → new version vN |
| Smoke test vN | `aws lambda invoke --qualifier vN` with a `GET /health` event; `/health` must report this SHA. Fail → `SMOKE_FAIL`, alias never touched, no user sees vN |
| Move alias | `update-alias live`: vN-1 → vN |
| Live check | `curl` the public URL `/health`, 5 attempts, 2 s apart |
| Rollback to vN-1 | `update-alias live` → vN-1, then `get-alias` must equal vN-1; the run goes red (`ALIAS_REVERTED`) |

Infrastructure is Terraform (`bootstrap/` for the state bucket, `infra/` for everything else), applied from a laptop only. Lambda runs a container image from ECR (immutable tags, keep last 10). API Gateway (throttled) routes to the `live` alias, so a deploy or a rollback is a single alias update.

## Quickstart

Runs fully offline: tests use moto and a fake `aws` CLI, so no AWS account is needed.

```bash
git clone https://github.com/Zeeqie/guarded-deploy && cd guarded-deploy
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

Verified on a fresh clone of `aeda665`: `48 passed`, `Total coverage: 100.00%`.

## Results

All numbers come from real runs and are rebuilt from committed raw data by stdlib scripts. CI re-runs both scripts and fails if the tables below drift from the raw files ([`tests/test_experiment_evidence.py`](tests/test_experiment_evidence.py)).

### Rollback and lead time: 15 real deploys (2026-11-28)

Method ([full write-up](experiments/trials.md), [runner](experiments/run_trials.sh), [raw data](experiments/raw/trials/)):
- Every trial merges a one-line PR, so every deploy is a never-deployed SHA.
- **L** trials are normal merges.
- **R** trials merge with `[skip ci]`, then dispatch CD with `inject_live_check_failure=true`. The new version gets traffic, its live check is forced to fail, and the pipeline must roll back on its own.

Rebuild: `python3 -I experiments/analyze_trials.py`

| Metric | n | median | min | max |
|---|---|---|---|---|
| Lead time (merge commit → live check passed) | 10 | 106.689 s | 104.803 s | 112.288 s |
| Rollback time (LIVE_CHECK_FAILED → ALIAS_REVERTED) | 5 | 2.477 s | 2.404 s | 2.648 s |
| Exposure window (ALIAS_MOVED → ALIAS_REVERTED) | 5 | 13.948 s | 13.881 s | 14.399 s |

- **5/5 rollbacks succeeded.** After each R trial, `live` was back on the previous version.
- Rollback is two aws CLI calls (`update-alias`, then a verifying `get-alias`).
- Most of the ~14 s exposure is the detection budget (5 live-check attempts), not the rollback itself.
- Lead time excludes PR CI, which ran before the merge.

### Seeded defects: does the pipeline catch what it claims to? (2026-11-26)

Six defects were planted on purpose, plus one attack on the OIDC trust policy. Method and evidence: [write-up](experiments/seeded-defects.md), [raw data](experiments/raw/seeded-defects/). Rebuild: `python3 -I experiments/seeded_defects_table.py`

| # | Defect | Caught by | Push to red | Users affected |
|---|---|---|---|---|
| 1 | failing unit test | CI `test` ([run](https://github.com/Zeeqie/guarded-deploy/actions/runs/45869092577)) | 62 s | no |
| 2 | coverage 73.08% < 80% | CI `test` coverage gate ([run](https://github.com/Zeeqie/guarded-deploy/actions/runs/45869106368)) | 61 s | no |
| 3 | urllib3 2.5.0 (CVE-2025-66418 HIGH) | CI `security` Trivy image scan ([run](https://github.com/Zeeqie/guarded-deploy/actions/runs/45869116327)) | 114 s | no |
| 4 | IAM `Action = "*"` | **missed** by the original pipeline ([run](https://github.com/Zeeqie/guarded-deploy/actions/runs/45869128891)). After the fix: CI `test` IAM text scan ([run](https://github.com/Zeeqie/guarded-deploy/actions/runs/46149564066)) | 52 s (after fix) | no (never merged) |
| 5 | AWS-format key pair in code | GitHub push protection, before CI | 1.7 s | no |
| 6 | image stops baking `GIT_SHA` (CI is green) | CD pre-traffic smoke test ([run](https://github.com/Zeeqie/guarded-deploy/actions/runs/45869569858)) | 107 s (merge to red) | no: alias v3 before and after |
| OIDC | deploy dispatched from a non-main branch | STS `AccessDenied` ([run](https://github.com/Zeeqie/guarded-deploy/actions/runs/45870598270)) | 34 s | no credentials issued |

**Original pipeline: 5/6. After the #4 fix: 6/6.** The miss is kept in the record on purpose (see [Incidents & lessons](#incidents--lessons)).

## Design decisions & trade-offs

The top six. All of them, in "X over Y because…" form: [DECISIONS.md](DECISIONS.md).

1. **GitHub OIDC with the immutable subject, not stored keys.** The trust policy pins `sub` to `repo:Zeeqie@260482962/guarded-deploy@1431477050:ref:refs/heads/main`. The numeric IDs mean a deleted-and-recreated repo with the same name can't assume the role.
2. **Two health gates, not one.** A pre-traffic `aws lambda invoke --qualifier vN` catches a broken build before any user sees it (defect #6). A post-traffic `curl` of the public URL catches what direct invoke can't, such as routing or the API Gateway integration.
3. **Auto-rollback depth of exactly 1, via the alias.** The previous version is the only one proven to have served traffic most recently. Rolling back is one API call, and the pipeline verifies it afterwards.
4. **Terraform from the laptop only; CD never runs it.** The deploy role then needs no state-bucket, IAM or broad read access. It can only push images, publish versions and move the alias.
5. **Trivy as a sha256-verified CLI tarball, not `aquasecurity/trivy-action`.** The action's tags were force-pushed to malware ([GHSA-69fq-xp46-6x23](https://github.com/advisories/GHSA-69fq-xp46-6x23)). Every other action is pinned by full commit SHA.
6. **API Gateway throttling (burst 10, rate 5) as the cost guard, not Lambda reserved concurrency.** The account's Lambda concurrency limit is 10, and Lambda must keep 10 unreserved, so reserving any is impossible ([infra/main.tf](infra/main.tf#L147)).

## Security

- **No stored AWS keys.** CI never touches AWS. CD gets 1-hour credentials through OIDC, and the laptop uses `aws login`. No access key exists. The repo's only secret is the role ARN (`AWS_DEPLOY_ROLE_ARN`), which is an identifier, not a credential.
- **The trust policy accepts only `main`, by immutable subject**, with `StringEquals` on both `aud` and `sub` ([infra/github_oidc.tf](infra/github_oidc.tf); [explainer](docs/learning/oidc-trust-policy.md)). Proven: a dispatch from another branch got `AccessDenied` (OIDC row above).
- **Least-privilege deploy role: 16 actions.** One is `ecr:GetAuthorizationToken`, which only accepts `Resource = "*"`. The other 15 are scoped to this ECR repo and this Lambda function. Wildcard actions are blocked twice in CI: custom Trivy check GD-0001 and [a text-scan test](tests/test_iam_no_wildcards.py).
- **CD never runs Terraform**, so a compromised workflow can't change IAM, networking or the state bucket.
- **The role ARN is a repo secret.** It isn't a credential, but it contains the account ID, and the credentials action echoes its inputs before masking ([incident](docs/incidents.md)).
- **Supply chain.** Actions are pinned by SHA, the base image by digest, and dependencies are lockfiles compiled with pip-tools. The image is scanned in CI, and again in CD before the push.

## Incidents & lessons

Full write-ups with timelines: [docs/incidents.md](docs/incidents.md).

- **First CD run failed closed (OIDC `sub` mismatch).** The repo uses GitHub's immutable subject format and the trust policy assumed the classic one. No credentials were issued and nothing was deployed. Lesson: check `actions/oidc/customization/sub` before writing a trust policy, and debug from CloudTrail's rejected `principalId`. Secondary finding: the role ARN leaked the account ID into a public log, so it became a secret.
- **Seeded defect #4 slipped past Trivy.** Built-in AWS-0057 is a deprecated empty stub. The custom check GD-0001 then *also* missed it, because Trivy 0.76.1 models only one inline policy per IAM role. A plain text-scan test closed the gap. Lesson: a passing scanner is evidence only for the cases you've proven it sees.
- **Published results couldn't be reproduced from the repo.** The template `.gitignore`'s `*.log` silently dropped all 22 cited logs, so a fresh clone reported n=0. Fixed with a negation rule plus a CI test that rebuilds the tables. Lesson: reproducible means reproducible from a fresh clone.

## Limitations

- **Low concurrency ceiling.** The account's Lambda concurrency limit is 10, and the API is throttled to burst 10 / rate 5 req/s. Excess requests get 429. That's a deliberate cost guard, not a scalable setup.
- **`AL2023_RELEASE` is bumped by hand.** The Dockerfile pins an exact Amazon Linux 2023 release to pick up OS patches. Someone has to bump it (and re-scan) when new patches ship, and again whenever the base image digest changes.
- **Rollback restores code, not data.** Moving the alias back can't undo DynamoDB writes made by the bad version during its exposure window (median 13.948 s above). DynamoDB point-in-time recovery is on (restore to any second in the last 35 days), but restoring is a manual operation.
- **Rollback depth.** Auto-rollback goes exactly 1 version back. Manual rollback is safe up to 9 versions back only if every pushed image went live: ECR keeps the 10 most recently pushed images, and failed deploys use up slots too.
- **Small n.** 10 lead-time and 5 rollback trials, on one runner type, in one region, on one day. These are medians of this setup, not benchmarks.
- **`/health` can lag `main`.** Docs-only merges use `[skip ci]` to skip a pointless deploy, so the live SHA is the last deployed commit, not always `main` HEAD.

## Next steps

- An ECR lifecycle rule that never expires the image `live` points to. Keep-last-10 only counts pushes, so a long run of failed deploys could still expire it.
- Automate the `AL2023_RELEASE` bump: a scheduled job that opens a PR when a new release appears.
- Hash-pinned lockfiles (`pip-compile --generate-hashes`).
- Clean up unused published Lambda versions (failed deploys stay published).

## Learn the pipeline line by line

[CI workflow](docs/learning/ci.yml.md) · [CD workflow](docs/learning/cd.yml.md) · [OIDC trust policy](docs/learning/oidc-trust-policy.md) · [Lambda alias](docs/learning/lambda-alias.md) · [deploy.sh: smoke test + rollback](docs/learning/deploy.sh.md)

License: [MIT](LICENSE)
