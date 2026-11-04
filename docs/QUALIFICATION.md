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
| W1–W9 unit suite | `7d2b8e29b4665e2d22959f53c34601b7815b1106` | `PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 86 tests, OK, 3.708s | 2026-11-04T00:43:40Z |
| GitHub Actions | pending push of this branch | `.github/workflows/ci.yml` | observed after push; see the run URL in the completion report | 2026-11-04T00:43:40Z |
