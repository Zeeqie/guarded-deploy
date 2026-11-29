# Demo GIFs

Both clips are screen recordings of real runs on 2026-11-29. Nothing is staged or re-enacted. The source `.mp4` files stay on the owner's laptop (not committed).

| GIF | What it shows | Real run | Rebuild |
|---|---|---|---|
| [`ci-red.gif`](ci-red.gif) | PR #36 adds a failing test → CI `test` job goes red (lint passed, security skipped). Closed unmerged. | [CI run 46263418717](https://github.com/Zeeqie/guarded-deploy/actions/runs/46263418717) | `COLORS=128 docs/demo/make_gif.sh clip1.mp4 docs/demo/ci-red.gif none 0:8:1 8:36:4 36:48.86:1` |
| [`rollback.gif`](rollback.gif) | `5217ec2` (merged with `[skip ci]`, never deployed) dispatched with `inject_live_check_failure=true`. Left: CD log. Right: a terminal polling the public `/health` once per second (UTC time + first 7 chars of the version). Live flips to `5217ec2`, then back to `9ef5243`. | [CD run 46264684924](https://github.com/Zeeqie/guarded-deploy/actions/runs/46264684924) | `COLORS=12 docs/demo/make_gif.sh clip2.mp4 docs/demo/rollback.gif 1800:1664:0:0 0:60:4 62:83:1` |

Every sped-up part carries a burned-in "4x speed" label. The `ALIAS_MOVED` → `ALIAS_REVERTED` window in `rollback.gif` plays at real speed ("real time").

**Timings for run 46264684924**, from its METRIC lines (`gh run view 46264684924 --log`):
- Exposure: `alias_reverted_at − alias_moved_at` = 1795956986294 − 1795956972358 = **13,936 ms**.
- Rollback: `alias_reverted_at − live_check_failed_at` = 1795956986294 − 1795956983854 = **2,440 ms**, which equals the script's own `rollback_duration_ms=2440`.

The browser's live log view stopped refreshing at line 39 (`ROLLBACK`). The full run log continues with `ALIAS_REVERTED: live -> 24 (verified with get-alias)` and `EXIT code=1 alias_state=reverted`.

**Sensitive-data check before commit.**
- Sampled 1 frame per second (27 + 37 frames, upscaled to 2000 px) and ran macOS Vision OCR on each.
- Searched the text for the AWS account ID, `arn:aws`, `execute-api` (API URL host), `API_URL`, role names, and any 12-digit number: 0 hits.
- The only `amazonaws.com` text is the masked `***.dkr.ecr…` registry.
- The env group that contains the API URL stays collapsed in every frame.
- Also reviewed by eye.
