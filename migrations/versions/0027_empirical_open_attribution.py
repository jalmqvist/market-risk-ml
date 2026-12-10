"""Make the exact immutable post-dispatch inputs available to historical replay."""

from alembic import op

revision = "0027_empirical_open_attribution"
down_revision = "0026_empirical_open_read_budget"

_OUTCOME = "'transport_outcome', outcome.outcome"
_OBSERVATIONS = (
    _OUTCOME
    + """,
                'observations', (
                    SELECT coalesce(jsonb_agg(
                        jsonb_build_object(
                            'canonical', o.canonical, 'digest', o.digest
                        ) ORDER BY r.reserved_at, r.id
                    ), '[]'::jsonb)
                    FROM mrml_authority.empirical_reconciliation_reads r
                    JOIN mrml_authority.empirical_reconciliation_observations o
                        ON o.id = r.id
                    WHERE (r.scope_id, r.attempt_id) = (a.scope_id, a.id)
                )"""
)


def _replace(previous: str, replacement: str) -> None:
    op.execute(f"""
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'
                    ::regprocedure
            ) INTO STRICT definition;
            IF strpos(definition, $before${previous}$before$) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical snapshot definition';
            END IF;
            EXECUTE replace(definition, $before${previous}$before$,
                $after${replacement}$after$);
        END;
        $migration$;
    """)


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        _replace(_OUTCOME, _OBSERVATIONS)


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        _replace(_OBSERVATIONS, _OUTCOME)
