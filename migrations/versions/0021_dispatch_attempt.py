"""Add private wire-bound attempt fences and pre-send markers."""

from alembic import op

revision = "0021_dispatch_attempt"
down_revision = "0020_open_reconciliation"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE TABLE mrml_authority.dispatch_rehearsal_contexts (
            scope_id uuid PRIMARY KEY REFERENCES public.execution_accounts(id),
            state_device bigint NOT NULL,
            state_inode bigint NOT NULL,
            UNIQUE (state_device, state_inode)
        );
        CREATE TRIGGER rehearsal_context_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.dispatch_rehearsal_contexts FOR EACH STATEMENT
        EXECUTE FUNCTION public.mrml_execution_immutable();
        REVOKE ALL ON mrml_authority.dispatch_rehearsal_contexts FROM PUBLIC;

        CREATE TABLE mrml_authority.dispatch_attempts (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            intent_id uuid NOT NULL UNIQUE,
            claim_id uuid NOT NULL UNIQUE REFERENCES public.execution_claims(id),
            reservation_id uuid NOT NULL UNIQUE,
            authorization_id uuid NOT NULL UNIQUE,
            principal_id uuid NOT NULL,
            policy_id uuid NOT NULL,
            policy_digest text NOT NULL,
            policy_approved_at timestamptz NOT NULL,
            native_decision_id uuid UNIQUE,
            purpose text NOT NULL,
            operation text NOT NULL CHECK (operation IN ('OPEN', 'CLOSE')),
            fingerprint text NOT NULL,
            gate_revision integer NOT NULL CHECK (gate_revision >= 0),
            decided_at timestamptz NOT NULL,
            wire_sha256 text NOT NULL CHECK (wire_sha256 ~ '^[0-9a-f]{64}$'),
            broker_reference text,
            worker_id uuid NOT NULL,
            session_id uuid NOT NULL,
            dispatch_before timestamptz NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT dispatch_actual_authority_disabled
                CHECK (purpose = 'offline-rehearsal' AND native_decision_id IS NULL),
            CHECK (wire_sha256 <> fingerprint),
            CHECK ((operation = 'OPEN') = (broker_reference IS NOT NULL)),
            CHECK (isfinite(dispatch_before) AND recorded_at < dispatch_before),
            UNIQUE (scope_id, id),
            FOREIGN KEY (scope_id, intent_id, claim_id, native_decision_id)
                REFERENCES mrml_authority.native_open_decisions
                    (scope_id, intent_id, claim_id, id),
            FOREIGN KEY (scope_id, intent_id, claim_id)
                REFERENCES public.execution_evidence (scope_id, intent_id, id),
            FOREIGN KEY (scope_id, policy_id, policy_digest, policy_approved_at)
                REFERENCES mrml_authority.mini_policy_approvals
                    (scope_id, policy_id, digest, approved_at),
            FOREIGN KEY (scope_id, intent_id, authorization_id, operation, fingerprint)
                REFERENCES public.execution_approvals
                    (scope_id, intent_id, authorization_id, operation, fingerprint),
            FOREIGN KEY (scope_id, authorization_id, principal_id)
                REFERENCES mrml_authority.approval_principals
                    (scope_id, authorization_id, principal_id),
            FOREIGN KEY (reservation_id, scope_id, authorization_id,
                         gate_revision, decided_at)
                REFERENCES public.execution_reservations
                    (id, scope_id, authorization_id, gate_revision, decided_at)
        );

        CREATE TABLE mrml_authority.dispatch_markers (
            attempt_id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            original_xid xid8 NOT NULL DEFAULT pg_current_xact_id() UNIQUE,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (scope_id, attempt_id)
                REFERENCES mrml_authority.dispatch_attempts (scope_id, id)
        );

        CREATE TRIGGER account_serialization BEFORE INSERT
        ON mrml_authority.dispatch_attempts FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.serialize_scoped_insert();
        CREATE TRIGGER account_serialization BEFORE INSERT
        ON mrml_authority.dispatch_markers FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.serialize_scoped_insert();
        CREATE TRIGGER dispatch_attempt_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.dispatch_attempts FOR EACH STATEMENT
        EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE TRIGGER dispatch_marker_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.dispatch_markers FOR EACH STATEMENT
        EXECUTE FUNCTION public.mrml_execution_immutable();
        REVOKE ALL ON mrml_authority.dispatch_attempts,
            mrml_authority.dispatch_markers FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.dispatch_attempts)
                OR EXISTS (SELECT FROM mrml_authority.dispatch_rehearsal_contexts)
            THEN
                RAISE EXCEPTION 'Cannot discard protected dispatch attempt history';
            END IF;
        END $$;
        DROP TABLE mrml_authority.dispatch_markers, mrml_authority.dispatch_attempts,
            mrml_authority.dispatch_rehearsal_contexts;
    """)
