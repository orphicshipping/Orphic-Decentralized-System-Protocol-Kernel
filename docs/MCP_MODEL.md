# Model contract

The model reaches twelve tools. `plan_admit` is not one of them. Admission is `python -m odsp.operator admit`.

`capabilities_list`, `evidence_list`, `evidence_get`, `capture_inspect`, `artifact_read`, `observe`, `plan_create`, `run_submit`, `run_get`, `compare`, `review_request`, `review_status`.

Arguments cannot carry a path, endpoint, grant, principal, `agent_id`, `owner`, or `pin`. Refusals are final except `store_busy`, which is retryable. A result is not canonical evidence until an operator retains it, and a computation result is retained by the facade only as a held result bound to the creating principal.

Stdio is newline-delimited JSON-RPC at protocol `2025-06-18`. The official client pin is `mcp==2.3.0` in `requirements-test.txt`. `tests/test_mcp.py` drives that client.

Catalogs: `deploy/model-catalog.json`, `deploy/capability-map.json`, `deploy/plug-in.json`.
