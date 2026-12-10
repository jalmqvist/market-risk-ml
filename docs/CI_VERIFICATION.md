# Staged CI verification

Use Ruff lint, Ruff formatting, mypy and affected pytest cases for intermediate
implementation. Run the relevant regression cases for a correction. For a
database integration checkpoint, run the affected subsystem against a disposable
PostgreSQL 16 instance. Use the complete acceptance run when the candidate is
ready for independent review. Consolidate implementation, deployment and
operational acceptance evidence at release.

| Event or mode | Verification |
| --- | --- |
| Draft PR opens, reopens, updates or converts back to draft | Ruff lint and format, mypy and non-parity tests from `test_config.py`, `test_mpml_binding.py` and `test_replay_parity.py`. All other tests, PostgreSQL and real MPML are outside this run. The acceptance check reports failure deliberately. |
| Manual `postgres` | PostgreSQL 16 with both test URLs set. Selects `test_provisioned_runtime_and_issuer` and the `test_postgres_*` storage cases from `test_postgres_roles.py` and `test_market_data_storage.py`. |
| Manual `full` | Ruff, mypy, complete default pytest, complete pytest with PostgreSQL 16 and both database URLs, and pinned real MPML integration. |
| Ready PR opens, reopens, becomes ready, or receives a push | Full acceptance. |
| Push to `main` | Full acceptance. |

Documentation-only changes follow the same rules as other changes. Ordinary
feature-branch pushes outside a PR do not trigger CI. Runs for the same PR
supersede one another, including draft transitions. Manual runs and updates to
`main` run independently.

In **Actions → CI → Run workflow**, select the candidate branch or tag and
choose `postgres` or `full`. From the CLI, use
`gh workflow run ci.yml --ref <branch-or-tag> -f verification=postgres` or use
`verification=full`. Check the run's head SHA against the intended candidate.
The workflow must exist on the repository's default branch before it can receive
manual dispatches. Manual runs use distinct check names.

Default pytest collects parity tests and includes the frozen replay artifact
checks. The runtime parity cases require the pinned MPML runtime checkout and
must pass without skips in the MPML job. Canonical regeneration of the frozen
artifacts remains opt-in at its own historical MPML revision, as documented
in [the parity fixtures](../PARITY/). The database-enabled and default suites
overlap. Both remain intact to cover behavior with and without database
configuration.

## Independent review and merge

Mark the PR ready to trigger acceptance, then request independent review after
`acceptance`, `test`, `postgres` and `mpml-runtime` all pass. In the acceptance
job summary, confirm that **Candidate head** matches the PR's current head SHA.
On a PR, **Tested revision** is GitHub's synthetic merge commit for that event,
and all verification jobs check out that revision. On a main push or manual run,
the tested revision is the selected commit itself. Manual full verification
provides intermediate evidence under its own check name. A new PR head needs a
new passing PR run. A missing, skipped, cancelled or failed required job cannot
establish acceptance.

The three existing automatic job names are preserved. The GitHub branch API
reported `main` as unprotected and returned no effective rules during the audit.
The full branch-protection endpoint returned HTTP 403. A maintainer can confirm
effective settings in **Settings → Branches** and **Settings → Rules → Rulesets**.
If making the new aggregate check required, keep any existing checks required
while merging the workflow PR under the current review rules. Once the workflow
lands, run it on a ready PR and confirm the exact `acceptance` check succeeds.
Add `acceptance` as a required GitHub Actions check before retiring any existing
required contexts. Keep the existing protection active throughout the change.
Use strict up-to-date checks if acceptance must reflect the latest base. If a
merge queue is enabled later, add and validate `merge_group` coverage before
requiring CI in that queue.

## Zero-job `action_required` runs

The 30 sampled CI runs were 15 push/PR pairs for the same heads. All 22 runs
with `action_required` had zero jobs. The latest PR run's check suite exposed no
check runs, and the Actions settings API returned HTTP 403. The API evidence
establishes that no runner job started. It does not identify the cause.

1. Open the latest failed-to-start [PR run](https://github.com/jalmqvist/market-risk-ml/actions/runs/48513766058)
   and its paired [push run](https://github.com/jalmqvist/market-risk-ml/actions/runs/48513752633)
   as a maintainer. Record the run banners, annotations and any approval controls.
2. Check **Settings → Actions → General** for Actions availability, allowed
   actions and runner or contributor approval policy. The sampled PR head was
   in the same repository and the push run was also affected.
3. In the repository owner's **Billing & licensing**, check Actions usage,
   applicable budgets and stop-usage limits, payment status, and any spending
   restriction shown for GitHub-hosted runners. If the run pages and settings
   show no reason, send both run IDs and timestamps to GitHub Support.

## Runner-time estimate

For the successful pair on `cbdb2a06`, GitHub job timestamps show 448 runner
seconds for the PR run and 560 for the push run, or 16.8 runner-minutes
combined. The separate parity step took 2 seconds in each run. Assuming
similar runner timings, no requested manual runs, and negligible aggregate-job
overhead, a ready PR update would cost roughly 7.4 runner-minutes, about 56%
less than that pair. A draft update should cost roughly half a runner-minute
for dependency setup, static checks and smoke tests, plus the small aggregate
job. That puts a draft update near 1 runner-minute before cancellation savings.
A main push still performs full verification. These estimates are summed job
wall times, independent of billing rounding, queue time, and jobs cancelled
early. Zero-job runs contribute zero observed job time.
