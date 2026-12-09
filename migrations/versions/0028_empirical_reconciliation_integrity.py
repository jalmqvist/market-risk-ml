"""Bind empirical reconciliation receipts to durable read reservations."""

from alembic import op

revision = "0028_empirical_reconciliation_integrity"
down_revision = "0027_empirical_open_attribution"

_OUTCOME = "'transport_outcome', outcome.outcome"
_INTEGRITY = (
    _OUTCOME
    + """,
                'observations', (
                    SELECT coalesce(jsonb_agg(
                        jsonb_build_object(
                            'id', r.id,
                            'scope', r.scope_id,
                            'attempt', r.attempt_id,
                            'kind', r.kind,
                            'reserved_at', r.reserved_at,
                            'recorded_at', o.recorded_at,
                            'canonical', o.canonical,
                            'digest', o.digest
                        ) ORDER BY r.reserved_at, r.id
                    ), '[]'::jsonb)
                    FROM mrml_authority.empirical_reconciliation_reads r
                    LEFT JOIN mrml_authority.empirical_reconciliation_observations o
                        ON o.id = r.id
                    WHERE (r.scope_id, r.attempt_id) = (a.scope_id, a.id)
                )"""
)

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


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'
                    ::regprocedure
            ) INTO STRICT definition;
            IF strpos(definition, $before${_OBSERVATIONS}$before$) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical snapshot definition';
            END IF;
            EXECUTE replace(definition, $before${_OBSERVATIONS}$before$,
                $after${_INTEGRITY}$after$);
        END;
        $migration$;

        CREATE OR REPLACE FUNCTION
            mrml_acquisition_api.record_empirical_reconciliation_observation(
            wanted_attempt uuid, principal uuid, account text, read_id uuid,
                document text
        ) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            historical jsonb;
            value jsonb := document::jsonb;
            receipt jsonb;
            scope uuid;
            anchor timestamptz;
            checked timestamptz;
            prior_received timestamptz;
            prior_tick numeric;
            started timestamptz;
            received timestamptz;
            started_tick numeric;
            received_tick numeric;
            reserved timestamptz;
            physical_id uuid;
            physical_kind text;
            ordinal integer := 0;
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            historical := mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, principal, account
            );
            IF historical IS NULL THEN
                RAISE EXCEPTION 'Exact empirical reconciliation predecessor required';
            END IF;
            scope := (historical->>'scope')::uuid;
            PERFORM mrml_authority.lock_account(scope);
            historical := mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, principal, account
            );
            IF historical IS NULL THEN
                RAISE EXCEPTION 'Empirical reconciliation scope changed';
            END IF;
            anchor := (historical->>'anchor')::timestamptz;
            checked := clock_timestamp();
            IF value->>'contract' IS DISTINCT FROM 'empirical-open-observation-v1'
                OR value->>'session' IS DISTINCT FROM historical->>'session'
                OR value->>'reference' IS DISTINCT FROM historical->>'reference'
                OR value->>'attempt' IS DISTINCT FROM historical->>'attempt'
                OR jsonb_typeof(value->'receipts') IS DISTINCT FROM 'array'
                OR jsonb_array_length(value->'receipts') = 0
                OR checked >= anchor + interval '20 seconds'
                OR EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(value->'receipts') AS items(receipt)
                    GROUP BY receipt->>'request_id'
                    HAVING count(*) > 1
                )
            THEN
                RAISE EXCEPTION 'Empirical reconciliation observation binding refused';
            END IF;
            FOR receipt IN
                SELECT item FROM jsonb_array_elements(value->'receipts') AS reads(item)
            LOOP
                ordinal := ordinal + 1;
                physical_id := (receipt->>'request_id')::uuid;
                physical_kind := receipt->>'kind';
                started := (receipt#>>'{{timing,started_at}}')::timestamptz;
                received := (receipt#>>'{{timing,received_at}}')::timestamptz;
                started_tick := (receipt#>>'{{timing,started_tick}}')::numeric;
                received_tick := (receipt#>>'{{timing,received_tick}}')::numeric;
                SELECT r.reserved_at INTO reserved
                FROM mrml_authority.empirical_reconciliation_reads r
                WHERE r.id = physical_id AND r.scope_id = scope
                    AND r.attempt_id = wanted_attempt AND r.kind = physical_kind;
                IF NOT FOUND OR reserved > started OR started < anchor
                    OR started > received
                    OR received > checked
                    OR received >= anchor + interval '20 seconds'
                    OR received - started >= interval '2 seconds'
                    OR received_tick < started_tick
                    OR received_tick - started_tick >= 2
                    OR (ordinal > 1 AND (
                        prior_received > started OR prior_tick > started_tick
                    ))
                    OR EXISTS (
                        SELECT FROM
                            mrml_authority.empirical_reconciliation_observations o
                        CROSS JOIN LATERAL jsonb_array_elements(
                            o.canonical::jsonb->'receipts'
                        ) AS prior(old_receipt)
                        WHERE old_receipt->>'request_id' = physical_id::text
                    )
                THEN
                    RAISE EXCEPTION 'Empirical physical read reservation or timing '
                        'refused';
                END IF;
                prior_received := received;
                prior_tick := received_tick;
            END LOOP;
            IF (value->>'last_kind') IS DISTINCT FROM physical_kind
                OR physical_id IS DISTINCT FROM read_id
                OR NOT EXISTS (
                    SELECT FROM mrml_authority.empirical_reconciliation_reads r
                    WHERE r.id = read_id AND r.scope_id = scope
                        AND r.attempt_id = wanted_attempt
                        AND r.kind = value->>'last_kind'
                )
            THEN
                RAISE EXCEPTION 'Empirical final receipt reservation refused';
            END IF;
            INSERT INTO mrml_authority.empirical_reconciliation_observations
                VALUES (read_id, document, mrml_authority.acquisition_digest(document));
            checked := clock_timestamp();
            IF checked >= anchor + interval '20 seconds' THEN
                RAISE EXCEPTION 'Empirical reconciliation observation deadline reached';
            END IF;
            RETURN read_id;
        END;
        $$;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'
                    ::regprocedure
            ) INTO STRICT definition;
            IF strpos(definition, $before${_INTEGRITY}$before$) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical snapshot definition';
            END IF;
            EXECUTE replace(definition, $before${_INTEGRITY}$before$,
                $after${_OBSERVATIONS}$after$);
        END;
        $migration$;
        CREATE OR REPLACE FUNCTION
            mrml_acquisition_api.record_empirical_reconciliation_observation(
            wanted_attempt uuid, principal uuid, account text, read_id uuid,
                document text
        ) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            historical jsonb;
            value jsonb := document::jsonb;
            scope uuid;
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            historical := mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, principal, account
            );
            IF historical IS NULL THEN
                RAISE EXCEPTION 'Exact empirical reconciliation predecessor required';
            END IF;
            scope := (historical->>'scope')::uuid;
            PERFORM mrml_authority.lock_account(scope);
            IF NOT EXISTS (
                SELECT FROM mrml_authority.empirical_reconciliation_reads r
                WHERE r.id = read_id AND r.attempt_id = wanted_attempt
                    AND r.scope_id = scope
                    AND r.kind = value->>'last_kind'
            ) OR NOT coalesce(
                value->>'contract' = 'empirical-open-observation-v1'
                AND value->>'session' = historical->>'session'
                AND value->>'reference' = historical->>'reference'
                AND value->>'attempt' = historical->>'attempt', false
            ) THEN
                RAISE EXCEPTION 'Empirical reconciliation observation binding refused';
            END IF;
            INSERT INTO mrml_authority.empirical_reconciliation_observations
                VALUES (read_id, document, mrml_authority.acquisition_digest(document));
            RETURN read_id;
        END;
        $$;
    """)
