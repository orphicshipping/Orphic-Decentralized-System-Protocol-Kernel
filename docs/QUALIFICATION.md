# Qualification

## Baseline

Current `main` after PR #2 and PR #3 merged.

| Merge | SHA |
|---|---|
| PR #3 into main (baseline) | `6b1060757418264df195bd458639c49395ef31df` |
| PR #2 into main | `9b0c9513c382bbfcf308708e8802f719dbd622de` |

Workstreams W1–W9 branch from `6b1060757418264df195bd458639c49395ef31df`. Receipts below name the commit that was actually run.

## Receipts

| Gate | Commit | Command | Result | Timestamp |
|---|---|---|---|---|
| Baseline main | `6b1060757418264df195bd458639c49395ef31df` | PR #2 and PR #3 merged | recorded | 2026-11-03T23:39:00Z |
| W1–W9 unit suite | recorded after the W9 commit below | `PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 69 tests, OK, 3.570s, before the W9 doc commit | 2026-11-03T23:50:00Z |
| GitHub Actions | not run here | `.github/workflows/ci.yml` | BLOCKED on a GitHub-hosted run after the workflow is on the branch GitHub executes | 2026-11-03T23:50:00Z |
