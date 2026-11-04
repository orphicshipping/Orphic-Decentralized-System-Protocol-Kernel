# Orphic-Decentralized-System-Protocol-Kernel

Internal ODSP kernel for the firm's own models. The only client is MCP, behind a principal that is bound when the process starts. The model can inspect retained captures, propose a plan, run an admitted plan, and request review. It cannot write canonical evidence or actuate equipment.

This repository is not a deployment of the pilot at `orphicsystems/Orphic-Decentralized-Systems-Protocol`. That corpus was not readable here. The freeze note is `docs/PHASE0_REFERENCE_FREEZE.md`. The operator and architecture note is `docs/ARCHITECTURE.md`.

Licence: AGPL-3.0-or-later (`LICENSE`, `NOTICE`).

```sh
scripts/qualify.sh
scripts/odsp-launch deploy/example-launch-policy.json /var/odsp/evidence
```

The sample model policy cannot admit its own plans. Admission is `deploy/example-operator-policy.json` on the same evidence root. Stdio is newline-delimited JSON-RPC at protocol `2025-06-18`.

The example policy is a sample. Point the launcher at an evidence root and a policy that you choose outside the model.
