# Operator

Operator commands are not MCP tools. The model facade must not be able to read the operator policy.

## Dedicated uid

Run `admit`, `retain`, `review-resolve`, `recover`, `checkpoint`, `review-view`, `release-seal`, `release-attest`, and `release-activate` as a user that the model uid cannot read. This environment has not been given a second uid, so the split is BLOCKED. Prerequisite: an operator account whose home and policy file are mode `0700` and not readable by the facade uid.

```sh
python3 -m odsp.operator admit --policy OPERATOR_POLICY --evidence-root ROOT \
  --plan-id sha256:... --digest sha256:...
python3 -m odsp.operator recover --policy OPERATOR_POLICY --evidence-root ROOT \
  --attempt-key ATTEMPT
python3 -m odsp.operator checkpoint --policy OPERATOR_POLICY --evidence-root ROOT \
  --output checkpoint.tar
python3 -m odsp.operator review-view --policy OPERATOR_POLICY --evidence-root ROOT \
  --output reviews.html
python3 -m odsp.operator release-seal --policy OPERATOR_POLICY --evidence-root ROOT \
  --body release.json
python3 -m odsp.operator release-attest --policy OPERATOR_POLICY --evidence-root ROOT \
  --digest sha256:... --grade attested --evidence sha256:...
python3 -m odsp.operator release-activate --policy OPERATOR_POLICY --evidence-root ROOT \
  --scope movement.logistics --digest sha256:... --minimum-grade sealed
python3 -m odsp.operator release-supersede --policy OPERATOR_POLICY --evidence-root ROOT \
  --scope movement.logistics --digest sha256:...
python3 -m odsp.operator release-recall --policy OPERATOR_POLICY --evidence-root ROOT \
  --scope movement.logistics
python3 -m odsp.operator release-join --policy OPERATOR_POLICY --evidence-root ROOT \
  --left sha256:... --right sha256:... --evidence sha256:...
```

`review-view` is a static localhost file. It has no resolve control. Resolution stays on `review-resolve`.

## Seal, attest, and activate

`release-seal`, `release-attest`, and `release-activate` each require their own grant on the authenticated principal: `operator.release_seal`, `operator.release_attest`, or `operator.release_activate`. The payload's `agent_id`, `owner`, and principal fields are ignored. `sealed_by` is the policy principal. A model policy cannot carry these grants. The body must include an observation envelope that references a member, and `unresolved_uncertainty` must name every envelope field that is `UNRESOLVED`. `authorizes_equipment` must be false. A release confers no equipment authority. A repeated seal is `release_already_sealed`, exit 2, and writes no audit row. A repeated attest is a refusal, exit 2, and writes no audit row. A recalled or superseded release cannot be attested.

## Supersede and recall

`release-supersede` requires `operator.release_supersede`. `release-recall` requires `operator.release_recall`. `release-session-clear` requires `operator.release_session_clear`. Supersede notifies holders found through the provenance graph and carries the predecessor's minimum grade forward. Notifications are store records. They are not email and they do not open a network connection. A session pinned to the old digest is refused on its next read and is not upgraded. The retrieval rows and the session pin are written in the same transaction as a fresh read of the pointer. If that pointer has moved and the read presented a session id, the session is pinned stale, a notice is written, and the read is refused. A recall notice is labeled `recall`. A read with no session id is served from the release that is active at the commit. A locked store is `store_busy` and may be retried.

## Join

`release-join` requires `operator.release_join`. Without an authorized mapping the join is `UNRESOLVED`. The two release digests stay distinct. The evidence set must include retained evidence of both releases.

A claimed run marked `recovery_hold` is not resumed by `run_submit`.
