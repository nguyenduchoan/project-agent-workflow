# Risk, architecture and evidence

Use a single task record. Match the level to the cost of an incorrect result and the difficulty of
undoing it. A concise task can still be high risk. No model name, effort setting, second agent or
specific hosting service is required.

## Pick and reassess the level

`start` and `adopt` default to `STANDARD` for new tasks. Request `--mode light` for a narrow correction.
Use `--mode strict` for semantic risks such as a change to public behavior hidden in a utility file.
The helper can recognize paths, not intent. Raise `mode` in the task header if investigation reveals
more risk. The registered level remains a lower bound.

- `LIGHT` uses a compact checklist. For a whitespace bug, reproduce the failing input and check that
  already valid input stays intact. Keep custom project templates when present.
- `STANDARD` covers ordinary feature and integration changes. Exercise both a successful and an
  unsuccessful interaction. Identify who consumes a changed interface.
- `STRICT` covers changes that can lose data, weaken access controls, break a public contract or
  disrupt deployment. Verify failure handling and a credible path back. If a check is unsafe in the
  current environment, use an authorized substitute and describe what it cannot establish.

The helper checks declared scope and actual changed paths, including untracked files and both sides
of renames. The stricter of the base and current policies applies. Configuration, infrastructure,
dependency manifests and service boundaries can raise work to `STANDARD`. Authentication, security and
migration paths raise it to `STRICT`. Add project patterns in [policy](policy.md). For a broad scope,
`check --id ID --owner OWNER` reports the current level and matching paths. If it rises, supply the
additional evidence before preparing closure. A higher risk detected after preparation blocks completion.
Preserve the branch, inspect the new changes and coordinate a fresh review before claiming integration.

## Record only what matters

Read the architecture overview and relevant implementation first. When durable project records
already exist, follow the affected flow from the manifest to its branch and decision notes. Check
the recorded revision and verification date against the current code. Resolve uncertainty before
closing. Preserve any stricter project requirements for reviews or linked decisions.

Use `architecture: "unchanged: reason"` for an internal change that preserves the contract. If a public
interface, event, data invariant, trust boundary or operational lifecycle changes, update a tracked
architecture document and use `architecture: "updated: decision"`. Record the invariant, affected
consumers, chosen trade-off and how to verify it. Link to a durable change note when its scope
warrants one. Avoid copying task logs or maintaining two competing sets of records.

For `STRICT` add the following string fields to the existing header. Use real results for the change.
A project-specific rollout may be inapplicable. Explain why and describe how to revert the change.

```text
mode: "STRICT"
risks: "Older clients may omit the field. Retain the original default."
rollout: "Deploy readers first and monitor rejected payloads before enabling writers."
rollback: "Disable the new writer and keep accepting both formats."
validation: "python3 -m unittest tests.test_contract — PASS, old and new payloads"
architecture: "updated: both payload formats are accepted during the transition"
```

`prepare-close` requires complete criteria, a validation summary and architecture impact at every
level. Strict evidence also requires a named passing check with the literal result `PASS`, the three
risk fields and no unresolved `FAIL` result. Explain skipped checks and residual risk. Keep the task
open if essential evidence is missing. A passing string cannot establish correctness by itself.
The helper carries the effective level and strict evidence into the local registry and review draft.
Only publish a reviewed draft with the required authorization.

## Verify the result

Derive a counterexample from the promised behavior independently of the implementation.
For instance, an optional field may be absent, explicitly null, empty or of the wrong type.
A test with one integer cannot establish rejection of every invalid input. Look for values that
the implementation treats as equivalent but the contract distinguishes. Run the check and compare
the observed result with the claim. Fix the discrepancy or state the narrower verified behavior.

Inspect the final diff, account for omitted checks and revalidate affected behavior if the change
evolves. Reuse the validation summary in the review draft. Keep the body for decisions, exceptions
and remaining work instead of repeating commands or claiming checks were performed twice.
