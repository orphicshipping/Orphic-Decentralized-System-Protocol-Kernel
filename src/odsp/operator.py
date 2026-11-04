# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operator commands. These are not MCP tools and are not reachable by a model."""

from __future__ import annotations

import argparse
import html
import json
import sqlite3
import sys
from pathlib import Path

from odsp.facade import Facade
from odsp.panel import stage_rows, views
from odsp.instruments.covariance import CaptureRejected
from odsp.policy import PolicyError, load_policy
from odsp.refusals import MISSING_GRANT, Refusal
from odsp.store import JournalError, Store, is_sqlite_busy
from odsp.transport_stub import stream_transport_status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ODSP operator tools")
    sub = parser.add_subparsers(dest="command", required=True)

    retain = sub.add_parser("retain")
    retain.add_argument("--policy", required=True)
    retain.add_argument("--evidence-root", required=True)
    retain.add_argument("--payload", required=True)

    admit = sub.add_parser("admit")
    admit.add_argument("--policy", required=True)
    admit.add_argument("--evidence-root", required=True)
    admit.add_argument("--plan-id", required=True)
    admit.add_argument("--digest", required=True)

    resolve = sub.add_parser("review-resolve")
    resolve.add_argument("--policy", required=True)
    resolve.add_argument("--evidence-root", required=True)
    resolve.add_argument("--review-id", required=True)
    resolve.add_argument("--outcome", required=True, choices=("accepted", "rejected"))
    resolve.add_argument("--note", default="")

    review = sub.add_parser("review")
    review_sub = review.add_subparsers(dest="review_command", required=True)
    review_resolve = review_sub.add_parser("resolve")
    review_resolve.add_argument("--policy", required=True)
    review_resolve.add_argument("--evidence-root", required=True)
    review_resolve.add_argument("--review-id", required=True)
    review_resolve.add_argument("--outcome", required=True, choices=("accepted", "rejected"))
    review_resolve.add_argument("--note", default="")

    audit = sub.add_parser("audit")
    audit.add_argument("--policy", required=True)
    audit.add_argument("--evidence-root", required=True)

    transport = sub.add_parser("transport-status")

    recover = sub.add_parser("recover")
    recover.add_argument("--policy", required=True)
    recover.add_argument("--evidence-root", required=True)
    recover.add_argument("--attempt-key", required=True)

    recovery = sub.add_parser("recovery")
    recovery_sub = recovery.add_subparsers(dest="recovery_command", required=True)
    for name in ("release", "abandon"):
        command = recovery_sub.add_parser(name)
        command.add_argument("--policy", required=True)
        command.add_argument("--evidence-root", required=True)
        command.add_argument("--attempt-key", required=True)

    checkpoint = sub.add_parser("checkpoint")
    checkpoint.add_argument("--policy", required=True)
    checkpoint.add_argument("--evidence-root", required=True)
    checkpoint.add_argument("--output", required=True)

    decide = sub.add_parser("decide")
    decide.add_argument("--policy", required=True)
    decide.add_argument("--evidence-root", required=True)
    decide.add_argument("--entity-id", required=True)
    decide.add_argument("--body", required=True)
    decide.add_argument("--cited-result", action="append", required=True)
    decide.add_argument("--cited-verification", action="append", required=True)

    review_view = sub.add_parser("review-view")
    review_view.add_argument("--policy", required=True)
    review_view.add_argument("--evidence-root", required=True)
    review_view.add_argument("--output", required=True)

    panel = sub.add_parser("panel")
    panel.add_argument("--policy", required=True)
    panel.add_argument("--evidence-root", required=True)
    panel.add_argument("--output", required=True)

    release_seal = sub.add_parser("release-seal")
    release_seal.add_argument("--policy", required=True)
    release_seal.add_argument("--evidence-root", required=True)
    release_seal.add_argument("--body", required=True)

    release_attest = sub.add_parser("release-attest")
    release_attest.add_argument("--policy", required=True)
    release_attest.add_argument("--evidence-root", required=True)
    release_attest.add_argument("--digest", required=True)
    release_attest.add_argument("--grade", required=True)
    release_attest.add_argument("--evidence", required=True)

    release_activate = sub.add_parser("release-activate")
    release_activate.add_argument("--policy", required=True)
    release_activate.add_argument("--evidence-root", required=True)
    release_activate.add_argument("--scope", required=True)
    release_activate.add_argument("--digest", required=True)
    release_activate.add_argument("--minimum-grade", required=True)

    release_supersede = sub.add_parser("release-supersede")
    release_supersede.add_argument("--policy", required=True)
    release_supersede.add_argument("--evidence-root", required=True)
    release_supersede.add_argument("--scope", required=True)
    release_supersede.add_argument("--digest", required=True)

    release_recall = sub.add_parser("release-recall")
    release_recall.add_argument("--policy", required=True)
    release_recall.add_argument("--evidence-root", required=True)
    release_recall.add_argument("--scope", required=True)

    release_join = sub.add_parser("release-join")
    release_join.add_argument("--policy", required=True)
    release_join.add_argument("--evidence-root", required=True)
    release_join.add_argument("--left", required=True)
    release_join.add_argument("--right", required=True)
    release_join.add_argument("--evidence", action="append", required=True)

    release_clear = sub.add_parser("release-session-clear")
    release_clear.add_argument("--policy", required=True)
    release_clear.add_argument("--evidence-root", required=True)
    release_clear.add_argument("--principal", required=True)

    args = parser.parse_args(argv)
    if args.command == "transport-status":
        json.dump(stream_transport_status(), sys.stdout)
        sys.stdout.write("\n")
        return 0
    store = None
    try:
        policy = load_policy(Path(args.policy))
        store = Store(Path(args.evidence_root))
        if args.command == "admit":
            facade = Facade(policy, store)
            receipt = facade.admit_plan(args.plan_id, args.digest)
            json.dump(
                {"plan_id": receipt["plan_id"], "status": receipt["status"], "replay": receipt["replay"]},
                sys.stdout,
            )
            sys.stdout.write("\n")
            return 0
        if args.command == "retain":
            if not policy.has("operator.retain"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot retain evidence.")
            payload = json.loads(Path(args.payload).read_text(encoding="utf-8"))
            from odsp.canonical import canonical_bytes, sha256_digest
            from odsp.records import validate_observation

            digest = sha256_digest(canonical_bytes(validate_observation(payload)))
            store.audit(
                principal_id=policy.principal_id,
                kind="retain",
                tool="operator.retain",
                code=None,
                subject_digest=digest,
                detail={"kind": "observation", "phase": "before_retain"},
            )
            receipt = store.retain_observation(payload, operator_id=policy.principal_id)
            json.dump({"evidence_id": receipt["digest"], "kind": "observation"}, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command in {"review-resolve", "review"}:
            if args.command == "review" and args.review_command != "resolve":
                raise Refusal("invalid_argument", "review resolve is the operator path")
            facade = Facade(policy, store)
            receipt = facade.resolve_review(args.review_id, args.outcome, args.note)
            json.dump({"review_id": receipt["review_id"], "status": receipt["status"]}, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "recover":
            if not policy.has("operator.recover"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot hold a run.")
            receipt = store.hold_for_recovery(args.attempt_key, actor=policy.principal_id)
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "recovery":
            if not policy.has("operator.recover"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot recover a run.")
            if args.recovery_command == "release":
                receipt = store.release_recovery(args.attempt_key, actor=policy.principal_id)
            else:
                receipt = store.abandon_recovery(args.attempt_key, actor=policy.principal_id)
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "checkpoint":
            if not policy.has("operator.checkpoint"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot write a checkpoint.")
            digest = store.write_checkpoint(Path(args.output))
            json.dump({"checkpoint_digest": digest}, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "decide":
            if not policy.has("operator.decision"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot write a decision.")
            payload = json.loads(Path(args.body).read_text(encoding="utf-8"))
            receipt = store.retain_stage(
                "decision",
                args.entity_id,
                payload,
                actor=policy.principal_id,
                grants=policy.grants,
                policy=policy,
                cited_results=list(args.cited_result),
                cited_verifications=list(args.cited_verification),
            )
            json.dump({"identity": receipt["identity"], "stage": "decision"}, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "review-view":
            rows = store.list_reviews()
            lines = [
                "<!DOCTYPE html><html><head><title>ODSP reviews</title></head><body>",
                "<h1>Held reviews</h1><p>Resolution is the operator CLI only.</p><ul>",
            ]
            for row in rows:
                lines.append(
                    "<li>{review} {status} {subject}</li>".format(
                        review=html.escape(str(row["review_id"]), quote=True),
                        status=html.escape(str(row["status"]), quote=True),
                        subject=html.escape(str(row["subject_digest"]), quote=True),
                    )
                )
            lines.append("</ul><h2>Stage chain</h2><ul>")
            for stage in stage_rows(store):
                lines.append(
                    "<li>{entity} {name} {identity}</li>".format(
                        entity=html.escape(str(stage["entity_id"]), quote=True),
                        name=html.escape(str(stage["stage"]), quote=True),
                        identity=html.escape(str(stage["identity"]), quote=True),
                    )
                )
            lines.append("</ul></body></html>")
            Path(args.output).write_text("".join(lines), encoding="utf-8")
            json.dump({"reviews": len(rows)}, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "panel":
            document = views(store)
            Path(args.output).write_text(json.dumps(document, sort_keys=True), encoding="utf-8")
            json.dump({"views": ["map", "graph", "timeline"], "resolves_reviews": False}, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "release-seal":
            if not policy.has("operator.release_seal"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot seal a release.")
            from odsp.release import seal

            body = json.loads(Path(args.body).read_text(encoding="utf-8"))
            receipt = seal(store, body, actor=policy.principal_id)
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "release-attest":
            if not policy.has("operator.release_attest"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot attest a release.")
            from odsp.release import attest

            receipt = attest(
                store,
                digest=args.digest,
                grade=args.grade,
                evidence_digest=args.evidence,
                actor=policy.principal_id,
            )
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "release-activate":
            if not policy.has("operator.release_activate"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot activate a release.")
            from odsp.release import activate

            receipt = activate(
                store,
                scope=args.scope,
                digest=args.digest,
                minimum_grade=args.minimum_grade,
                actor=policy.principal_id,
            )
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "release-supersede":
            if not policy.has("operator.release_supersede"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot supersede a release.")
            from odsp.release import supersede

            receipt = supersede(store, scope=args.scope, digest=args.digest, actor=policy.principal_id)
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "release-recall":
            if not policy.has("operator.release_recall"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot recall a release.")
            from odsp.release import recall

            receipt = recall(store, scope=args.scope, actor=policy.principal_id)
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "release-join":
            if not policy.has("operator.release_join"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot authorize a join.")
            from odsp.release import authorize_join

            receipt = authorize_join(
                store,
                left_digest=args.left,
                right_digest=args.right,
                evidence=list(args.evidence),
                actor=policy.principal_id,
            )
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "release-session-clear":
            if not policy.has("operator.release_session_clear"):
                raise Refusal(MISSING_GRANT, "The authenticated principal cannot clear a stale release pin.")
            from odsp.release import clear_stale_principal

            receipt = clear_stale_principal(store, args.principal, actor=policy.principal_id)
            json.dump(receipt, sys.stdout)
            sys.stdout.write("\n")
            return 0
        if args.command == "audit":
            for event in store.audit_events():
                sys.stdout.write(json.dumps(event, sort_keys=True) + "\n")
            return 0
    except sqlite3.OperationalError as exc:
        if is_sqlite_busy(exc):
            sys.stderr.write("odsp-operator: store_busy: The store is busy. Retry the request.\n")
            return 2
        raise
    except Refusal as exc:
        sys.stderr.write(f"odsp-operator: {exc.code}: {exc}\n")
        return 2
    except (PolicyError, CaptureRejected, JournalError, json.JSONDecodeError, OSError) as exc:
        sys.stderr.write(f"odsp-operator: {exc}\n")
        return 2
    finally:
        if store is not None:
            store.close()
    return 2


if __name__ == "__main__":
    sys.exit(main())
