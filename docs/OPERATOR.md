# Operator

Operator commands are not MCP tools. The model facade must not be able to read the operator policy.

## Dedicated uid

Run `admit`, `retain`, `review-resolve`, `recover`, `checkpoint`, and `review-view` as a user that the model uid cannot read. This environment has not been given a second uid, so the split is BLOCKED. Prerequisite: an operator account whose home and policy file are mode `0700` and not readable by the facade uid.

```sh
python3 -m odsp.operator admit --policy OPERATOR_POLICY --evidence-root ROOT \
  --plan-id sha256:... --digest sha256:...
python3 -m odsp.operator recover --policy OPERATOR_POLICY --evidence-root ROOT \
  --attempt-key ATTEMPT
python3 -m odsp.operator checkpoint --policy OPERATOR_POLICY --evidence-root ROOT \
  --output checkpoint.tar
python3 -m odsp.operator review-view --policy OPERATOR_POLICY --evidence-root ROOT \
  --output reviews.html
```

`review-view` is a static localhost file. It has no resolve control. Resolution stays on `review-resolve`.

`admit`, `retain`, `recover`, `review-resolve`, `decide`, `checkpoint`, `recovery release`, and `recovery abandon` commit the state change and the audit event together. `plan_create` and `review_request` do the same. If the journal write fails, the command exits 2 and the state change is not kept. A failed recovery release or abandon leaves the run in `recovery_hold` and writes no audit row. It does not execute the run. A failed checkpoint audit does not replace or delete an earlier checkpoint file. A publish failure after the audit commit leaves that audit row and keeps the previous archive; compare the file digest to the row before restore. If a crash leaves the archive missing and `.previous` present, move `.previous` back onto the archive path. Opening the store does not do that, because the output path is the caller's.

A claimed run marked `recovery_hold` is not resumed by `run_submit`.
