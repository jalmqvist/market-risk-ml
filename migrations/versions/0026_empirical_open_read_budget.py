"""Install scoped historical empirical dispatch evidence and durable read credits."""

from alembic import op

revision = "0026_empirical_open_read_budget"
down_revision = "0025_empirical_open_dispatch"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE TABLE mrml_authority.empirical_reconciliation_reads (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            attempt_id uuid NOT NULL,
            kind text NOT NULL CHECK (kind IN (
                'confirmation', 'session', 'accounts', 'positions', 'working_orders'
            )),
            reserved_at timestamptz NOT NULL,
            FOREIGN KEY (scope_id, attempt_id)
                REFERENCES mrml_authority.dispatch_attempts (scope_id, id)
        );
        CREATE INDEX empirical_reconciliation_read_window
        ON mrml_authority.empirical_reconciliation_reads (scope_id, reserved_at);
        CREATE TRIGGER immutable_empirical_reconciliation_reads
        BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.empirical_reconciliation_reads FOR EACH STATEMENT
        EXECUTE FUNCTION public.mrml_execution_immutable();
        REVOKE ALL ON mrml_authority.empirical_reconciliation_reads FROM PUBLIC;

        CREATE FUNCTION mrml_acquisition_api.empirical_reconciliation_snapshot(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text
        ) RETURNS jsonb LANGUAGE sql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT jsonb_build_object(
                'scope', d.scope_id, 'intent', d.intent_id, 'attempt', a.id,
                'principal', d.principal_id, 'authorization', a.authorization_id,
                'decision', d.id, 'claim', d.claim_id, 'reservation', d.reservation_id,
                'acquisition', e.id, 'attestation', e.attestation_id,
                'admission_xid', d.original_xid::text, 'hold', h.id,
                'session', a.session_id, 'fingerprint', a.fingerprint,
                'wire', a.wire_sha256, 'reference', a.broker_reference,
                'policy', a.policy_id, 'policy_digest', a.policy_digest,
                'policy_approved_at', a.policy_approved_at,
                'marker_xid', m.original_xid::text, 'gate_revision', d.gate_revision,
                'anchor', preflight.recorded_at, 'exposure_pending', true,
                'document', e.canonical, 'digest', e.digest,
                'transport_outcome', outcome.outcome
            )
            FROM mrml_authority.dispatch_attempts a
            JOIN mrml_authority.empirical_open_decisions d
                ON (d.scope_id, d.id, d.original_xid, d.hold_id) =
                    (a.scope_id, a.empirical_decision_id, a.admission_xid,
                        a.admission_hold_id)
            JOIN mrml_authority.empirical_open_evidence e
                ON (e.scope_id, e.id, e.session_id, e.digest) =
                    (d.scope_id, d.acquisition_id, a.session_id, a.evidence_digest)
            JOIN mrml_authority.empirical_open_approvals approval
                ON (approval.scope_id, approval.intent_id, approval.authorization_id,
                    approval.principal_id, approval.policy_id, approval.policy_digest,
                    approval.policy_approved_at, approval.fingerprint,
                    approval.wire_digest) =
                    (a.scope_id, a.intent_id, a.authorization_id, a.principal_id,
                        a.policy_id, a.policy_digest, a.policy_approved_at,
                        a.fingerprint, a.wire_sha256)
            JOIN mrml_authority.native_recovery_holds h ON h.id = d.hold_id
            JOIN mrml_authority.dispatch_markers m
                ON (m.scope_id, m.attempt_id) = (a.scope_id, a.id)
            JOIN mrml_authority.empirical_dispatch_preflights preflight
                ON preflight.attempt_id = a.id
            LEFT JOIN mrml_authority.empirical_dispatch_outcomes outcome
                ON outcome.attempt_id = a.id
            JOIN public.execution_accounts account ON account.id = a.scope_id
            JOIN mrml_authority.acquisition_service_scope service
                ON service.scope_id = a.scope_id
            WHERE session_user = 'mrml_admission_service' AND NOT pg_is_in_recovery()
                AND service.service_name = session_user
                AND h.service_name = session_user
                AND a.id = wanted_attempt AND a.principal_id = wanted_principal
                AND account.provider = 'IG' AND account.environment = 'demo'
                AND account.account_id = wanted_account
                AND a.purpose = 'connected-synthetic'
                AND d.evidence_lane = 'connected-synthetic'
                AND d.purpose = 'BOUNDED_DEMO_LIFECYCLE'
                AND a.broker_reference = approval.canonical::jsonb->>'request_reference'
        $$;

        CREATE FUNCTION mrml_acquisition_api.reserve_empirical_reconciliation_read(
            wanted_attempt uuid, principal uuid, account text, read_id uuid, kind text
        ) RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            evidence jsonb;
            scope uuid;
            checked timestamptz;
            earlier integer;
            polls integer;
            latest_poll timestamptz;
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            evidence := mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, principal, account
            );
            IF evidence IS NULL THEN
                RAISE EXCEPTION 'Exact empirical reconciliation predecessor required';
            END IF;
            scope := (evidence->>'scope')::uuid;
            PERFORM mrml_authority.lock_account(scope);
            evidence := mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, principal, account
            );
            IF evidence IS NULL THEN
                RAISE EXCEPTION 'Empirical reconciliation scope changed';
            END IF;
            checked := clock_timestamp();
            -- Counts the original authenticated GETs and the one preflight credit,
            -- including the credit if its I/O acknowledgement was uncertain.
            SELECT count(*) INTO earlier
            FROM jsonb_array_elements(
                (evidence->>'document')::jsonb->'physical_reads'
            ) r WHERE r->>'kind' <> 'authentication'
                AND (r#>>'{timing,started_at}')::timestamptz
                    > checked - interval '60 seconds';
            IF (evidence->>'anchor')::timestamptz > checked - interval '60 seconds' THEN
                earlier := earlier + 1;
            END IF;
            SELECT earlier + count(*) FILTER (
                    WHERE reserved_at > checked - interval '60 seconds'
                ), count(*) FILTER (WHERE rr.kind = 'confirmation'),
                max(reserved_at) FILTER (WHERE rr.kind = 'confirmation')
            INTO earlier, polls, latest_poll
            FROM mrml_authority.empirical_reconciliation_reads rr
            WHERE rr.scope_id = scope;
            IF earlier >= 20 OR
                checked < (evidence->>'anchor')::timestamptz OR
                checked >= (evidence->>'anchor')::timestamptz + interval '20 seconds'
                OR (
                kind = 'confirmation' AND (
                    checked >= (evidence->>'anchor')::timestamptz
                        + interval '20 seconds'
                    OR polls >= 5
                    OR checked < latest_poll + interval '2 seconds'
                )
            ) THEN
                RAISE EXCEPTION 'Frozen empirical reconciliation read budget refused';
            END IF;
            INSERT INTO mrml_authority.empirical_reconciliation_reads
                (id, scope_id, attempt_id, kind, reserved_at)
            VALUES (read_id, scope, wanted_attempt, kind, checked);
            RETURN checked;
        END;
        $$;
        CREATE TABLE mrml_authority.empirical_reconciliation_observations (
            id uuid PRIMARY KEY REFERENCES
                mrml_authority.empirical_reconciliation_reads,
            canonical text NOT NULL CHECK (
                octet_length(canonical) BETWEEN 1 AND 130000
                AND canonical IS JSON OBJECT WITH UNIQUE KEYS
            ),
            digest text NOT NULL CHECK (
                digest = mrml_authority.acquisition_digest(canonical)
            ),
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE TRIGGER immutable_empirical_reconciliation_observations
        BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.empirical_reconciliation_observations FOR EACH STATEMENT
        EXECUTE FUNCTION public.mrml_execution_immutable();
        REVOKE ALL ON mrml_authority.empirical_reconciliation_observations FROM PUBLIC;
        CREATE FUNCTION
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
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.record_empirical_reconciliation_observation(
                uuid,uuid,text,uuid,text
            ),
            mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text),
            mrml_acquisition_api.reserve_empirical_reconciliation_read(
                uuid,uuid,text,uuid,text
            )
        FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        LOCK TABLE mrml_authority.empirical_reconciliation_reads
            IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.empirical_reconciliation_reads) THEN
                RAISE EXCEPTION 'Cannot discard empirical reconciliation read credits';
            END IF;
        END $$;
        DROP FUNCTION mrml_acquisition_api.record_empirical_reconciliation_observation(
            uuid,uuid,text,uuid,text
        ), mrml_acquisition_api.reserve_empirical_reconciliation_read(
            uuid,uuid,text,uuid,text
        ), mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text);
        DROP TABLE mrml_authority.empirical_reconciliation_observations,
            mrml_authority.empirical_reconciliation_reads;
    """)
