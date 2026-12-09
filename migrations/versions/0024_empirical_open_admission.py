"""Bind protected synthetic empirical evidence to the shared admission ledger."""

from alembic import op

revision = "0024_empirical_open_admission"
down_revision = "0023_empirical_open_approval"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        ALTER TABLE mrml_authority.native_recovery_holds
            ADD CONSTRAINT uq_empirical_hold_identity
                UNIQUE (scope_id, id, original_xid);
        CREATE UNIQUE INDEX empirical_open_hold_once
            ON mrml_authority.native_recovery_holds (scope_id)
            WHERE request_context->'version' = '5'::jsonb;
        ALTER TABLE mrml_authority.empirical_open_approvals ADD CONSTRAINT
            uq_empirical_approval_identity UNIQUE
            (scope_id, intent_id, authorization_id, principal_id);
        CREATE TABLE mrml_authority.empirical_open_evidence (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            intent_id uuid NOT NULL,
            authorization_id uuid NOT NULL UNIQUE,
            principal_id uuid NOT NULL,
            session_id uuid NOT NULL UNIQUE,
            attestation_id uuid NOT NULL UNIQUE,
            hold_id uuid NOT NULL UNIQUE,
            original_xid xid8 NOT NULL UNIQUE,
            canonical text NOT NULL CHECK (
                octet_length(canonical) BETWEEN 1 AND 130000
                AND canonical IS JSON OBJECT WITH UNIQUE KEYS
            ),
            digest text NOT NULL CHECK (digest =
                mrml_authority.acquisition_digest(canonical)),
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (scope_id, hold_id, original_xid)
                REFERENCES mrml_authority.native_recovery_holds
                    (scope_id, id, original_xid),
            UNIQUE (scope_id, intent_id, authorization_id, principal_id, id,
                    attestation_id, hold_id, original_xid),
            FOREIGN KEY (scope_id, intent_id, authorization_id, principal_id)
                REFERENCES mrml_authority.empirical_open_approvals
                    (scope_id, intent_id, authorization_id, principal_id)
        );
        CREATE TABLE mrml_authority.empirical_open_decisions (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL UNIQUE,
            intent_id uuid NOT NULL UNIQUE,
            authorization_id uuid NOT NULL UNIQUE,
            principal_id uuid NOT NULL,
            acquisition_id uuid NOT NULL UNIQUE,
            attestation_id uuid NOT NULL UNIQUE,
            hold_id uuid NOT NULL UNIQUE,
            original_xid xid8 NOT NULL UNIQUE,
            claim_id uuid NOT NULL UNIQUE,
            reservation_id uuid NOT NULL UNIQUE,
            gate_revision integer NOT NULL CHECK (gate_revision = 0),
            decided_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            purpose text GENERATED ALWAYS AS ('BOUNDED_DEMO_LIFECYCLE') STORED,
            evidence_lane text GENERATED ALWAYS AS ('connected-synthetic') STORED,
            CHECK (isfinite(expires_at) AND decided_at < expires_at),
            UNIQUE (scope_id, intent_id, claim_id, id),
            UNIQUE
                (scope_id, authorization_id, gate_revision, decided_at,
                    reservation_id, id),
            FOREIGN KEY (scope_id, intent_id, authorization_id, principal_id,
                         acquisition_id, attestation_id, hold_id, original_xid)
                REFERENCES mrml_authority.empirical_open_evidence
                    (scope_id, intent_id, authorization_id, principal_id, id,
                     attestation_id, hold_id, original_xid)
        );
        -- The immutable decision's unique authorization is its consumption record.
        -- Retain the shared claim and reservation, including both legacy barriers.
        ALTER TABLE public.execution_claims ADD COLUMN empirical_decision_id uuid,
            ADD CONSTRAINT uq_claim_empirical_binding
                UNIQUE (scope_id, intent_id, id, empirical_decision_id),
            ADD CHECK (empirical_decision_id IS NULL OR
                (native_decision_id IS NULL AND operational_decision_id IS NULL)),
            ADD CONSTRAINT fk_claim_empirical_decision
                FOREIGN KEY (scope_id, intent_id, id, empirical_decision_id)
                REFERENCES mrml_authority.empirical_open_decisions
                    (scope_id, intent_id, claim_id, id) DEFERRABLE INITIALLY DEFERRED;
        ALTER TABLE public.execution_reservations
            DROP CONSTRAINT execution_reservations_authorization_id_fkey,
            ADD COLUMN empirical_decision_id uuid,
            ADD COLUMN legacy_authorization_id uuid GENERATED ALWAYS AS (
                CASE WHEN empirical_decision_id IS NULL THEN authorization_id END
            ) STORED REFERENCES public.execution_approvals(authorization_id),
            ADD CONSTRAINT uq_reservation_empirical_binding UNIQUE
                (scope_id, authorization_id, gate_revision, decided_at, id,
                    empirical_decision_id),
            ADD CHECK (empirical_decision_id IS NULL OR native_decision_id IS NULL),
            ADD CONSTRAINT fk_reservation_empirical_decision FOREIGN KEY
                (scope_id, authorization_id, gate_revision, decided_at, id,
                    empirical_decision_id)
                REFERENCES mrml_authority.empirical_open_decisions
                    (scope_id, authorization_id, gate_revision, decided_at,
                        reservation_id, id)
                    DEFERRABLE INITIALLY DEFERRED;
        ALTER TABLE mrml_authority.empirical_open_decisions
            ADD FOREIGN KEY (scope_id, intent_id, claim_id, id)
                REFERENCES public.execution_claims
                    (scope_id, intent_id, id, empirical_decision_id)
                    DEFERRABLE INITIALLY DEFERRED,
            ADD FOREIGN KEY
                (scope_id, authorization_id, gate_revision, decided_at,
                    reservation_id, id)
                REFERENCES public.execution_reservations
                    (scope_id, authorization_id, gate_revision, decided_at, id,
                        empirical_decision_id) DEFERRABLE INITIALLY DEFERRED;
        DROP TRIGGER bind_execution_reservation ON public.execution_reservations;
        CREATE TRIGGER bind_execution_reservation BEFORE INSERT
        ON public.execution_reservations FOR EACH ROW
        WHEN (NEW.native_decision_id IS NULL AND NEW.empirical_decision_id IS NULL)
        EXECUTE FUNCTION public.mrml_bind_execution_reservation();

        CREATE OR REPLACE FUNCTION mrml_authority.refuse_native_claim() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NEW.empirical_decision_id IS NOT NULL THEN
                IF session_user <> 'mrml_admission_service' OR NOT EXISTS (
                    SELECT FROM mrml_authority.empirical_open_decisions d
                    WHERE (d.scope_id, d.intent_id, d.claim_id, d.id) =
                        (NEW.scope_id, NEW.intent_id, NEW.id, NEW.empirical_decision_id)
                        AND d.original_xid = pg_current_xact_id()
                        AND NEW.claimed_at = d.decided_at
                ) THEN
                    RAISE EXCEPTION 'Exact empirical decision required for claim';
                END IF;
            ELSIF EXISTS (
                SELECT FROM public.execution_intents i
                WHERE (i.scope_id, i.id) = (NEW.scope_id, NEW.intent_id)
                    AND i.request::jsonb->'version' = '2'::jsonb
            ) THEN
                RAISE EXCEPTION 'Diagnostic intent cannot allocate a dispatch claim'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE FUNCTION mrml_authority.refuse_empirical_legacy_resolution()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NEW.reason IN ('OPENING_RESOLVED', 'REJECTION_RESOLVED') AND EXISTS (
                SELECT FROM public.execution_claims c
                WHERE c.id = NEW.claim_id AND c.scope_id = NEW.scope_id
                    AND c.empirical_decision_id IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'Empirical claim requires protected reconciliation';
            END IF;
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION mrml_authority.refuse_empirical_legacy_resolution()
            FROM PUBLIC;
        CREATE TRIGGER refuse_empirical_legacy_resolution
        BEFORE INSERT ON public.broker_gate_transitions
        FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.refuse_empirical_legacy_resolution();

        CREATE TRIGGER immutable_empirical_open_evidence
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.empirical_open_evidence
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE TRIGGER immutable_empirical_open_decisions
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.empirical_open_decisions
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE FUNCTION mrml_authority.empirical_commit_window() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT (NEW.decided_at <= clock_timestamp()
                AND clock_timestamp() < NEW.expires_at) THEN
                RAISE EXCEPTION 'Empirical admission commit deadline reached'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NULL;
        END;
        $$;
        REVOKE ALL ON FUNCTION mrml_authority.empirical_commit_window() FROM PUBLIC;
        CREATE CONSTRAINT TRIGGER empirical_decision_commit_window AFTER INSERT
        ON mrml_authority.empirical_open_decisions DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.empirical_commit_window();

        -- Preserve the exact historical recovery snapshot format.
        DO $$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.read_native_open(
                    uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,text
                 )'::regprocedure
            ) INTO definition;
            EXECUTE replace(definition, 'to_jsonb(r), to_jsonb(j)',
                'to_jsonb(r) - ''empirical_decision_id'' - ''legacy_authorization_id'','
                || ' to_jsonb(j) - ''empirical_decision_id''');
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.recover_native_hold(uuid,uuid,jsonb,text)'
                    ::regprocedure
            ) INTO definition;
            EXECUTE replace(definition,
                'previous := mrml_authority.native_hold_state(h.id);',
                'IF h.request_context->''version'' <> ''4''::jsonb THEN '
                || 'RAISE EXCEPTION ''Native recovery context required''; END IF; '
                || 'previous := mrml_authority.native_hold_state(h.id);');

        END;
        $$;
        REVOKE ALL ON mrml_authority.empirical_open_evidence,
            mrml_authority.empirical_open_decisions FROM PUBLIC;
    """)
    op.execute("""
        CREATE FUNCTION mrml_acquisition_api.establish_empirical_hold(
            target uuid, principal uuid, wanted_scope uuid, hold uuid,
            original xid8, backend integer, manifest jsonb
        ) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            IF session_user <> 'mrml_admission_service' OR backend =
                pg_backend_pid() THEN
                RAISE EXCEPTION 'Empirical hold requires the protected service';
            END IF;
            PERFORM mrml_authority.lock_account(wanted_scope);
            IF NOT EXISTS (
                SELECT FROM mrml_acquisition_api.read_empirical_open(target, principal)
                WHERE scope_id = wanted_scope
            ) OR pg_xact_status(original) IS DISTINCT FROM 'in progress' OR NOT EXISTS (
                SELECT FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
                WHERE l.pid = backend AND a.usename = session_user
                    AND a.datname = current_database() AND a.leader_pid IS NULL
                    AND l.locktype = 'transactionid' AND l.granted
                    AND l.mode = 'ExclusiveLock' AND l.transactionid = original::xid
            ) THEN
                RAISE EXCEPTION 'Original empirical transaction unavailable';
            END IF;
            IF NOT coalesce(manifest->>'intent' = target::text
                AND manifest->>'principal' = principal::text
                AND manifest->>'scope' = wanted_scope::text
                AND manifest->>'hold' = hold::text AND manifest->>'xid' = original::text
                AND manifest->'version' = '5'::jsonb, false)
            THEN
                RAISE EXCEPTION 'Invalid empirical hold binding';
            END IF;
            INSERT INTO mrml_authority.native_recovery_holds
                (id, scope_id, service_name, original_xid, request_context)
            VALUES (hold, wanted_scope, session_user, original, manifest);
            RETURN hold;
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.write_empirical_open(
            hold uuid, document text, deadline timestamptz
        ) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            h mrml_authority.native_recovery_holds%ROWTYPE;
            a mrml_authority.empirical_open_approvals%ROWTYPE;
            m jsonb;
            evidence jsonb := document::jsonb;
            checked timestamptz;
            decision uuid;
            claim uuid;
            reservation uuid;
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            SELECT * INTO STRICT h FROM mrml_authority.native_recovery_holds
            WHERE id = hold AND service_name = session_user
                AND original_xid = pg_current_xact_id()
                AND request_context->'version' = '5'::jsonb;
            PERFORM mrml_authority.lock_account(h.scope_id);
            m := h.request_context;
            SELECT e.* INTO STRICT a FROM mrml_authority.empirical_open_approvals e
            JOIN mrml_authority.operator_principals p
                ON (p.scope_id, p.principal_id) = (e.scope_id, e.principal_id)
            JOIN mrml_authority.mini_policy_approvals pol
                ON (pol.scope_id, pol.policy_id, pol.digest, pol.approved_at) =
                    (e.scope_id, e.policy_id, e.policy_digest, e.policy_approved_at)
            JOIN mrml_authority.acquisition_service_scope s
                ON (s.scope_id, s.service_name) = (e.scope_id, e.service_name)
            WHERE e.scope_id = h.scope_id AND e.intent_id = (m->>'intent')::uuid
                AND e.principal_id = (m->>'principal')::uuid AND p.active
                AND p.issuer_operator = e.operator AND pol.retired_at IS NULL
                AND e.service_name = session_user;
            checked := clock_timestamp();
            IF NOT coalesce(
                session_user = 'mrml_admission_service'
                AND a.issued_at <= checked AND checked < deadline
                AND deadline <= a.expires_at AND isfinite(deadline)
                AND deadline = (evidence->>'effective_before')::timestamptz
                AND evidence->>'policy_id' = a.policy_id::text
                AND (evidence->>'policy_approved_at')::timestamptz =
                    a.policy_approved_at
                AND evidence->>'purpose' = a.purpose
                AND evidence->>'lane' = a.evidence_lane
                AND evidence->>'evaluator' = 'mini-empirical-eligibility-v1'
                AND evidence->'manifest' = m - 'sha256'
                AND m->>'sha256' = mrml_authority.acquisition_digest(document)
                AND evidence#>>'{action,authorization}' = a.authorization_id::text
                AND evidence#>>'{action,canonical}' = a.canonical
                AND evidence#>>'{action,fingerprint}' = a.fingerprint
                AND evidence#>>'{action,wire_sha256}' = a.wire_digest
                AND evidence#>>'{action,policy_sha256}' = a.policy_digest
                AND mrml_authority.acquisition_digest(evidence->>'policy_canonical')
                    = a.policy_digest
                AND (evidence#>>'{action,issued_at}')::timestamptz = a.issued_at
                AND (evidence#>>'{action,expires_at}')::timestamptz = a.expires_at
                AND evidence#>'{action,consumed}' = 'false'::jsonb
                AND evidence#>>'{capture,scope,provider}' = 'IG'
                AND evidence#>>'{capture,scope,environment}' = 'demo'
                AND evidence#>'{capture,scope}' = evidence#>'{action,scope}'
                AND evidence#>'{eligibility,refusals}' = '[]'::jsonb
                AND deadline <= (evidence#>>'{eligibility,valid_before}')::timestamptz
                AND evidence#>'{capture,exposure,positions}' = '[]'::jsonb
                AND evidence#>'{capture,exposure,working_orders}' = '[]'::jsonb
                AND evidence#>'{capture,quote}' = evidence#>'{capture,fx}'
                AND evidence->'true_source_age_verified' = 'false'::jsonb
                AND evidence->'broker_relative_utc_error_bound' = 'null'::jsonb
                AND jsonb_array_length(evidence->'physical_reads') = 8
                AND jsonb_array_length(evidence#>'{capture,observations}') = 6
                AND (
                    SELECT count(DISTINCT (r->>'receipt_id')::uuid) = 8
                        AND count(DISTINCT (r->>'request_id')::uuid) = 8
                        AND array_agg(r->>'kind' ORDER BY index) = ARRAY[
                            'authentication', 'session_before', 'account', 'market_v2',
                            'quote', 'positions', 'orders', 'session_after'
                        ]
                    FROM jsonb_array_elements(evidence->'physical_reads')
                        WITH ORDINALITY AS reads(r, index)
                )
                AND NOT EXISTS (
                    SELECT FROM (
                        SELECT r->'timing' AS timing,
                            lead(r->'timing') OVER (ORDER BY index) AS next_timing
                        FROM jsonb_array_elements(evidence->'physical_reads')
                            WITH ORDINALITY AS reads(r, index)
                    ) frames
                    WHERE NOT coalesce(
                        (timing->>'started_at')::timestamptz
                            <= (timing->>'received_at')::timestamptz
                        AND (timing->>'started_tick')::numeric
                            <= (timing->>'received_tick')::numeric
                        AND (next_timing IS NULL OR (
                            (timing->>'received_at')::timestamptz
                                <= (next_timing->>'started_at')::timestamptz
                            AND (timing->>'received_tick')::numeric
                                <= (next_timing->>'started_tick')::numeric
                        )), false
                    )
                )
                AND NOT EXISTS (
                    SELECT FROM jsonb_array_elements(
                        evidence#>'{capture,observations}'
                    ) o WHERE NOT EXISTS (
                        SELECT FROM jsonb_array_elements(evidence->'physical_reads') r
                        WHERE r->>'kind' = CASE o->>'kind' WHEN 'fx' THEN 'quote'
                            ELSE o->>'kind' END
                            AND r->>'receipt_id' = o->>'receipt_id'
                    ) OR o->>'session' IS DISTINCT FROM m->>'session'
                )
                AND evidence#>>'{capture,session,generation}' = m->>'session'
                AND evidence#>>'{capture,scope,account_id}' = (
                    SELECT account_id FROM public.execution_accounts WHERE id =
                        h.scope_id
                )
                AND mrml_authority.native_hold_state(h.id) = 'pending'
                AND NOT EXISTS (SELECT FROM mrml_authority.native_recovery_holds x
                    WHERE x.scope_id = h.scope_id AND x.id <> h.id
                    AND mrml_authority.native_hold_state(x.id) <> 'cleared')
                AND NOT EXISTS (SELECT FROM public.execution_claims
                    WHERE scope_id = h.scope_id)
                AND NOT EXISTS (SELECT FROM public.execution_reservations
                    WHERE scope_id = h.scope_id)
                AND NOT EXISTS (SELECT FROM public.broker_gate_transitions
                    WHERE scope_id = h.scope_id), false
            ) THEN
                RAISE EXCEPTION 'Empirical admission binding, gate or deadline refused';
            END IF;

            decision := (m->>'decision')::uuid;
            claim := (m->>'claim')::uuid;
            reservation := (m->>'reservation')::uuid;
            INSERT INTO mrml_authority.empirical_open_evidence (
                id, scope_id, intent_id, authorization_id, principal_id, session_id,
                attestation_id, hold_id, original_xid, canonical, digest
            ) VALUES (
                (m->>'acquisition')::uuid, h.scope_id, a.intent_id, a.authorization_id,
                a.principal_id, (m->>'session')::uuid, (m->>'attestation')::uuid,
                h.id, h.original_xid, document,
                    mrml_authority.acquisition_digest(document)
            );
            INSERT INTO mrml_authority.empirical_open_decisions (
                id, scope_id, intent_id, authorization_id, principal_id, acquisition_id,
                attestation_id, hold_id, original_xid, claim_id, reservation_id,
                gate_revision, decided_at, expires_at
            ) VALUES (
                decision, h.scope_id, a.intent_id, a.authorization_id, a.principal_id,
                (m->>'acquisition')::uuid, (m->>'attestation')::uuid, h.id,
                    h.original_xid,
                claim, reservation, 0, checked, deadline
            );
            INSERT INTO public.execution_reservations (
                id, scope_id, authorization_id, gate_revision, decided_at,
                    empirical_decision_id
            ) VALUES (reservation, h.scope_id, a.authorization_id, 0, checked,
                decision);
            INSERT INTO public.execution_evidence (
                id, scope_id, intent_id, deduplication_key, kind, reason,
                observed_at, recorded_at
            ) VALUES (claim, h.scope_id, a.intent_id, 'operational:' || claim::text,
                'DISPATCH_CLAIM', 'EMPIRICAL_SYNTHETIC_OPEN', checked, checked);
            INSERT INTO public.execution_claims (
                id, scope_id, intent_id, claimed_at, empirical_decision_id
            ) VALUES (claim, h.scope_id, a.intent_id, checked, decision);
            RETURN decision;
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.inspect_empirical_hold(
            wanted_scope uuid, hold uuid, manifest jsonb
        ) RETURNS text LANGUAGE sql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT CASE
                WHEN pg_xact_status(h.original_xid) = 'committed' AND d.id IS NOT NULL
                    AND d.id = (manifest->>'decision')::uuid
                    AND d.claim_id = (manifest->>'claim')::uuid
                    AND d.reservation_id = (manifest->>'reservation')::uuid
                    AND d.acquisition_id = (manifest->>'acquisition')::uuid
                    AND d.attestation_id = (manifest->>'attestation')::uuid
                    AND e.digest = manifest->>'sha256'
                    THEN 'committed'
                WHEN pg_xact_status(h.original_xid) = 'aborted' AND d.id IS NULL
                    THEN 'not_committed'
                ELSE 'unverifiable'
            END
            FROM mrml_authority.native_recovery_holds h
            JOIN mrml_authority.acquisition_service_scope s
                ON (s.scope_id, s.service_name) = (h.scope_id, h.service_name)
            LEFT JOIN mrml_authority.empirical_open_decisions d ON d.hold_id = h.id
                AND d.original_xid = h.original_xid
            LEFT JOIN mrml_authority.empirical_open_evidence e
                ON e.id = d.acquisition_id
            WHERE session_user = 'mrml_admission_service' AND NOT pg_is_in_recovery()
                AND h.id = hold AND h.scope_id = wanted_scope
                AND h.request_context = manifest
                AND h.service_name = session_user
                AND h.request_context->'version'
                    = '5'::jsonb
        $$;

        REVOKE ALL ON FUNCTION
           
                mrml_acquisition_api.establish_empirical_hold(uuid,uuid,uuid,uuid,xid8,integer,jsonb),
            mrml_acquisition_api.write_empirical_open(uuid,text,timestamptz),
            mrml_acquisition_api.inspect_empirical_hold(uuid,uuid,jsonb)
        FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        LOCK TABLE mrml_authority.native_recovery_holds,
            mrml_authority.empirical_open_evidence,
            mrml_authority.empirical_open_decisions IN ACCESS EXCLUSIVE MODE;
        DO $$
        DECLARE definition text;
        BEGIN
            IF EXISTS (SELECT FROM mrml_authority.empirical_open_evidence)
                OR EXISTS (SELECT FROM mrml_authority.native_recovery_holds
                    WHERE request_context->'version' = '5'::jsonb)
            THEN
                RAISE EXCEPTION 'Cannot discard empirical admission recovery history';
            END IF;
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.read_native_open(
                    uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,text
                 )'::regprocedure
            ) INTO definition;
            EXECUTE replace(definition,
                'to_jsonb(r) - ''empirical_decision_id'' - ''legacy_authorization_id'','
                || ' to_jsonb(j) - ''empirical_decision_id''',
                'to_jsonb(r), to_jsonb(j)');
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.recover_native_hold(uuid,uuid,jsonb,text)'
                    ::regprocedure
            ) INTO definition;
            EXECUTE replace(definition,
                'IF h.request_context->''version'' <> ''4''::jsonb THEN '
                || 'RAISE EXCEPTION ''Native recovery context required''; END IF; ',
                '');
        END;
        $$;
        DROP FUNCTION mrml_acquisition_api.inspect_empirical_hold(uuid,uuid,jsonb),
            mrml_acquisition_api.write_empirical_open(uuid,text,timestamptz),
            mrml_acquisition_api.establish_empirical_hold(
                uuid,uuid,uuid,uuid,xid8,integer,jsonb
            );
        DROP TRIGGER refuse_empirical_legacy_resolution
            ON public.broker_gate_transitions;
        DROP FUNCTION mrml_authority.refuse_empirical_legacy_resolution();
        DROP TRIGGER bind_execution_reservation ON public.execution_reservations;
        ALTER TABLE public.execution_claims DROP CONSTRAINT fk_claim_empirical_decision;
        ALTER TABLE public.execution_reservations
            DROP CONSTRAINT fk_reservation_empirical_decision;
        DROP TABLE mrml_authority.empirical_open_decisions;
        DROP TABLE mrml_authority.empirical_open_evidence;
        DROP FUNCTION mrml_authority.empirical_commit_window();
        ALTER TABLE public.execution_claims DROP COLUMN empirical_decision_id;
        ALTER TABLE public.execution_reservations DROP COLUMN legacy_authorization_id,
            DROP COLUMN empirical_decision_id,
            ADD FOREIGN KEY (authorization_id)
                REFERENCES public.execution_approvals(authorization_id);
        ALTER TABLE mrml_authority.empirical_open_approvals
            DROP CONSTRAINT uq_empirical_approval_identity;
        DROP INDEX mrml_authority.empirical_open_hold_once;
        ALTER TABLE mrml_authority.native_recovery_holds
            DROP CONSTRAINT uq_empirical_hold_identity;
        CREATE TRIGGER bind_execution_reservation BEFORE INSERT
        ON public.execution_reservations FOR EACH ROW
        WHEN (NEW.native_decision_id IS NULL)
        EXECUTE FUNCTION public.mrml_bind_execution_reservation();
        CREATE OR REPLACE FUNCTION mrml_authority.refuse_native_claim() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF EXISTS (
                SELECT FROM public.execution_intents i
                WHERE (i.scope_id, i.id) = (NEW.scope_id, NEW.intent_id)
                    AND i.request::jsonb->'version' = '2'::jsonb
            ) THEN
                RAISE EXCEPTION 'Diagnostic intent cannot allocate a dispatch claim'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
