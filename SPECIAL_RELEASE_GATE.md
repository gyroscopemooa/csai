# SPECIAL verification and release gate

## Verified offline snapshot
Source commit: bc005455b010ada4b23a04c1f89c6a1fda31e49d.
The 19 listed offline test files, their imported SPECIAL modules and the test runner were copied into an isolated Python environment and their Git blob hashes matched the branch. Running `python scripts/special_offline_checks.py` collected 155 tests; all 155 passed, no skips. Python compilation passed for the copied source set. No real API or payment provider was invoked. This is a test result for this snapshot, not a production quality or completion percentage.

The GitHub Actions run 46126121237 failed before reporting test steps. Its cause is not established. The isolated environment could not clone the full repository because github.com DNS resolution failed. These limitations prevent claiming full application regression coverage.

## Remaining gates (not passed)
- Integrate the current feature branch with the latest local application changes, resolving app.py and web assets without discarding concurrent edits.
- Run full app dependencies and SQLite/PostgreSQL regression tests, including tests/test_special_preview_api.py, and verify the local developer preview in a browser.
- Keep pilot/default-off behavior and existing basic features/pricing intact. Add verified payment-to-entitlement synchronization, transaction-safe production credit accounting and reconciliation before enabling purchase.
- Connect and validate real provider adapters, durable indexes, tenant/brand/customer isolation, consent/retention, approved tool permissions and audit controls. No external mutations without validated authorization.
- Measure real answer quality, latency, provider usage and full costs before activating individual packages. The synthetic check pass rate is not an AI accuracy or profitability metric.
- Implement and verify any remaining advertised capabilities before sale; preview descriptions are planned scope, not a promise of availability.
- Review the final diff and deployment separately. No main merge, live payment, production activation or deployment has occurred here.

For local validation, run the offline runner first, then the full application test suite in an isolated test environment with provider credentials disabled. Fix failures before advancing the release gate.

## Local integration review (2026-11-28)

The review branch includes the feature commit and two snapshots of local work. The original main worktree was left in place. The local SPECIAL screen uses shared form, table, status and action components. The existing service plan assets, routing, and pricing stayed in place.

- Source and integrated offline suites: 155 passed each.
- Integrated SQLite application regression: 337 passed plus 3 subtests.
- Chrome over real loopback HTTP at 1280 and 390 px: local developer-only preview, policy acceptance, keyboard focus, lookup validation and results, fixture evaluation and saved history passed. The existing landing, navigation, education draft and chat input smoke passed on both the existing server and the integration preview.
- Python compile, browser JavaScript syntax and diff whitespace checks passed.
- GitHub annotated run 46126121237 with an account billing lock. The job did not start. Account unlock and a successful rerun are pending.
- The preview runs on 127.0.0.1:3001. The existing 3000 listener was retained.

The connected preview covers approved FAQ diagnostics, lexical candidate comparison and deterministic fixture search evaluation. Contextual retrieval hooks in the existing answer path stay disabled by default. Vector/hybrid indexing and reuse, graph and scoped memory, vector cache, simulation, workflow authorization and usage accounting have standalone pilot coverage. Production adapters, durable vector indexes, semantic/prompt response caches, agentic or multimodal retrieval, live education/quality measurement, multi-agent execution, real checkout/refund/entitlements, PostgreSQL and measured margin are pending release gates. No paid or external provider calls were made for this review.
