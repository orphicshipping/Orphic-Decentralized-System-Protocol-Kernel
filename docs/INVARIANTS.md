# Invariants

These rows are the checks on `main` plus this branch. A transition may change only what the row allows. Lie groups, topology, and fuzzy sets are not used.

Preserved means the named value is the same after the step. Allowed to change means a new stage identity or a declared frame may differ. The source bytes of an observation are not rewritten.

| Transition | Preserved | May change | Guard |
|---|---|---|---|
| evidence → admitted_state | `entity_id`; host actor; source bytes | stage name, `record_type`, new identity | `record_type` must match the stage. The body cannot name a principal. |
| admitted_state → representation | `entity_id`; host actor | coordinate frame in the body, new identity | Same record-type and principal guards. |
| representation → computation | `entity_id` | computation body, new identity | A computation record cannot be retained as evidence or admitted state. |
| computation → result | `entity_id` | result body, new identity | `record_type` must match. |
| result → verification | `entity_id` | verification outcome, new identity | `record_type` must match. |
| verification → decision | `entity_id`; citation digests are required | decision text, new identity | Operator grant, and at least one result digest and one verification digest. |
| no job → intent, same key again with the same request | request digest; `executions` stays 1 | `replayed` | Submit compares the stored request digest. |
| same key, different request | no second job body | refusal | `idempotency_key_conflict` |
| published job → `recover_lost` | status stays `running`; no `UPDATE` | refusal `not_a_lost_intent` | Lost-intent guard |
| second exclusive holder | one exclusive row | refusal `exclusive_resource_busy` | Insert is not issued |

Coordinator `resume` applies the same canonical request digest as `submit` (`_request_digest` of the operation and the arguments). A mismatch is refused with `idempotency_key_conflict` and writes nothing. Key order does not change the digest.

Order is not assumed to commute. `canonical_object` and `coordinator_request_digest` are order-independent because the canonical bytes sort keys. `stage_citation_order` is order-sensitive: reversing cited digests changes the decision identity.

The provenance graph is read-only. It is not wired to a release. A later recall can call `affected` with a superseded digest.
