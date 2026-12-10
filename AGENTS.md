# MRML engineering instructions

- Keep MRML platform-first. The initial lifecycle is restricted to the reviewed
  IG demo account and EUR/USD Mini, with one explicitly authorized OPEN, one
  separately approved full CLOSE and independent readback and reconciliation.
- Freeze rc1 scope at the single IG demo lifecycle. Every implementation PR
  must name the release invariant(s) R1–R10 it closes or strengthens, the
  acceptance evidence and non-goals. Defer unrelated infrastructure and
  features until after rc1. Follow the [rc1 release contract](docs/architecture/MRML_RC1_DEMO_LIFECYCLE_CONTRACT.md).
  Empirical demo authority is a separate reviewed purpose, not a bypass of
  normal admission; design approval does not authorize broker access.
- Keep PRs focused and state explicit non-goals. Add a new migration for any
  schema change after release. Preserve historical evidence and dated acceptance
  records. Keep private deployment artifacts outside version control.
- Preserve fail-closed execution, least privilege and immutable authority.
  Missing, stale, conflicting or uncertain evidence must block execution.
  Preserve durable holds and use verified readback to resolve uncertainty.
  Never automatically retry an uncertain authority or broker write.
- Obtain explicit authorization before making broker requests, activating
  operational authority or changing a maintainer database. Use disposable
  PostgreSQL for integration testing and synthetic broker evidence.
- During intermediate implementation, run static checks and focused tests for
  affected behavior. For corrections, run the relevant regressions. Use
  disposable PostgreSQL at subsystem integration checkpoints. See
  [staged CI verification](docs/CI_VERIFICATION.md) for manual draft runs.
- Mark a candidate ready to trigger comprehensive CI. Before requesting
  independent review, verify that acceptance and every required job passed
  for the exact current PR head. Recheck after pushing a new head. Merge only
  once all required acceptance checks have passed.
- At release, consolidate implementation verification, maintainer deployment
  acceptance and operational acceptance evidence.
- Synchronize affected documentation. Record implementation verification,
  maintainer deployment acceptance and operational acceptance as separate
  checkpoints. See the [roadmap](docs/ROADMAP.md) and
  [atomic admission contract](docs/architecture/MRML_ATOMIC_ADMISSION_CONTRACT.md).
