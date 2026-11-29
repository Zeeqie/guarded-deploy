# Incidents

One entry per production-affecting or pipeline-blocking event. Times are UTC and come from real output; the command that produced them is noted.

## 2026-11-26: first CD run failed closed (OIDC `sub` mismatch)

**Impact: none.** The pipeline failed *before* getting any AWS credentials. Nothing was built, pushed, or deployed. `live` stayed on v1 (`aws lambda get-alias`), and `/health` kept returning 200 with the bootstrap SHA throughout. Users were never exposed to a broken version.

**Timeline** (GitHub run 45826414969 via `gh run view --json`/`--log`; CloudTrail `lookup-events`)

| Time (UTC) | Event |
|---|---|
| 13:09:31 | PR #3 merged (merge commit `46df2c3`); CD run 45826414969 created |
| 13:09:41.678 | `configure-aws-credentials` attempt 1: "Not authorized to perform sts:AssumeRoleWithWebIdentity" |
| 13:11:07.935 | Attempt 12 failed: "reached max retries (12); giving up" |
| 13:11:10 | Run concluded `failure`; build, scan, push, and deploy steps all skipped |
| after 13:11 | Diagnosis (read-only): live trust policy vs. repo OIDC settings vs. CloudTrail |
| before 13:17:38 | Fix applied: `terraform apply` (1 in-place change, trust policy `sub`), confirmed with `aws iam get-role` |
| 13:17 | Run 45826414969 deleted (its log exposed the account ID, see below) |

**Root cause.** The repo has GitHub's **immutable OIDC subject** turned on (`gh api repos/Zeeqie/guarded-deploy/actions/oidc/customization/sub` → `"use_immutable_subject": true`), so the token's `sub` was:

```
repo:Zeeqie@260482962/guarded-deploy@1431477050:ref:refs/heads/main   <- sent (CloudTrail principalId, errorCode AccessDenied)
repo:Zeeqie/guarded-deploy:ref:refs/heads/main                        <- trust policy required
```

The original trust policy assumed the classic `sub` format without checking this repo's setting. `StringEquals` did exactly its job and rejected the mismatch.

**Fix.** The trust policy's `sub` is now the exact claim from CloudTrail, still `StringEquals`, with `aud` unchanged (`infra/github_oidc.tf`, variable `github_oidc_subject_repo`).

**Secondary finding: account ID in a public log.** The action echoes its `with:` inputs before `mask-aws-account-id` can take effect, and `role-to-assume` came from a repo *variable*, which is not masked. Fix: the role ARN moved to a repo **secret** (prints as `***`), and the failed run was deleted. Every later account-ID appearance (docker login/push, trivy, aws errors) comes after the mask is registered.

**Lessons**
- Check `gh api repos/<owner>/<repo>/actions/oidc/customization/sub` before writing any OIDC trust policy; don't assume the default `sub` format.
- Failing closed works: a bad trust policy cost one red run and zero user impact. The pipeline never had credentials it shouldn't have had.
- CloudTrail records the *rejected* claim (`userIdentity.principalId` on the `AccessDenied` `AssumeRoleWithWebIdentity` event). That's the fastest way to debug OIDC, faster than guessing claim formats.
- Anything a step echoes before masking is public on a public repo. Identifiers that reveal the account go in secrets.

## 2026-11-29: published results could not be reproduced from the repo (`*.log` gitignored)

**Impact: no users or deploys affected; the credibility of every published number was.** Found by the project owner reviewing the trial results: on a fresh clone, `python3 -I experiments/analyze_trials.py` returned **n=0** for lead time, rollback and exposure (all 15 trials discarded: `no deploy-sh.log`). `seeded_defects_table.py` crashed (`FileNotFoundError` on `defect-6-deploy-sh.log`).

**Timeline** (`git log --diff-filter=A --format='%h %cI %s'`, times converted to UTC)

| Time (UTC) | Event |
|---|---|
| 2026-10-23 19:41 | Initial commit `c2d5108`: GitHub's Python `.gitignore` template, which includes `*.log` (line 60, under "Django stuff") |
| 2026-11-26 17:49 | `6505179` commits seeded-defects raw data. 7 `.log` files cited in `seeded-defects.md` silently left out |
| 2026-11-28 16:12 | `bf7253f` commits trials raw data. All 15 `deploy-sh.log` files silently left out (PR #33 merged 16:14) |
| 2026-11-29 | Reported; reproduced on a fresh clone of `9ef5243` (n=0; new evidence test: 6 failed, 1 passed) |

**Root cause.** `git add experiments/raw/` skips ignored files without a word, and every check ran on the laptop, where the logs existed. The tables were correct; only their evidence was missing from the repo.

**Fix.** `.gitignore` negation `!experiments/raw/**` (`*.log` stays ignored elsewhere), the 22 missing logs committed after a scan for sensitive strings, and `tests/test_experiment_evidence.py` in CI. That test re-runs both analysis scripts on the committed data and asserts n=10/5/5 and 5/6 → 6/6. It checks that every block the scripts print appears verbatim in the write-ups, and that every evidence file the write-ups cite exists.

**Lessons**
- "Reproducible" means reproducible from a fresh clone, not from my working tree. Verify evidence where a reviewer would: clone, run, compare.
- `git status --ignored` before committing evidence. A template `.gitignore` carries rules nobody chose on purpose.
- A test that rebuilds the published numbers from committed data turns "trust me" into a CI check.
