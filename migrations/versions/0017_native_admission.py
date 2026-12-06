"""Park a native-v1 atomic OPEN decision without enabling admission."""

from alembic import context, op

revision = "0017_native_admission"
down_revision = "0016_approval_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        ALTER TABLE public.execution_claims ADD COLUMN native_decision_id uuid,
            ADD CONSTRAINT uq_claim_native_binding
                UNIQUE (scope_id, intent_id, id, native_decision_id),
            ADD CONSTRAINT ck_claim_single_decision CHECK (
                native_decision_id IS NULL OR operational_decision_id IS NULL
            );
        ALTER TABLE public.execution_reservations ADD COLUMN native_decision_id uuid,
            ADD CONSTRAINT uq_reservation_native_binding UNIQUE
                (id, scope_id, authorization_id, gate_revision, decided_at,
                    native_decision_id),
            ADD CONSTRAINT ck_native_reservation_id CHECK (
                native_decision_id IS NULL OR id = native_decision_id
            );
        ALTER TABLE mrml_authority.native_evidence
            ADD COLUMN recording_transaction xid8,
            ADD CONSTRAINT uq_native_admission_evidence UNIQUE
                (scope_id, intent_id, id, operator_id, intent_sha256, policy_sha256,
                    evidence_sha256, recorded_at, record_before);
        CREATE FUNCTION mrml_authority.tag_native_recording_transaction()
        RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            NEW.recording_transaction := pg_current_xact_id();
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER tag_native_recording_transaction BEFORE INSERT
        ON mrml_authority.native_evidence FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.tag_native_recording_transaction();
        REVOKE ALL ON FUNCTION mrml_authority.tag_native_recording_transaction()
            FROM PUBLIC;
        ALTER TABLE mrml_authority.approval_mini_policies
            ADD CONSTRAINT uq_native_admission_approval UNIQUE
                (scope_id, authorization_id, principal_id, policy_id, digest);

        CREATE TABLE mrml_authority.native_open_decisions (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL UNIQUE,
            intent_id uuid NOT NULL UNIQUE,
            authorization_id uuid NOT NULL UNIQUE,
            principal_id uuid NOT NULL,
            policy_id uuid NOT NULL,
            policy_digest text NOT NULL,
            fingerprint text NOT NULL,
            operation text GENERATED ALWAYS AS ('OPEN') STORED,
            native_id uuid NOT NULL UNIQUE,
            native_digest text NOT NULL,
            native_recorded_at timestamptz NOT NULL,
            native_record_before timestamptz NOT NULL,
            claim_id uuid NOT NULL UNIQUE,
            reservation_id uuid NOT NULL CHECK (reservation_id = id),
            gate_revision integer NOT NULL CHECK (gate_revision >= 0),
            approval_issued_at timestamptz NOT NULL,
            approval_expires_at timestamptz NOT NULL,
            positions_id uuid NOT NULL,
            positions_digest text NOT NULL,
            positions_kind text GENERATED ALWAYS AS ('POSITIONS') STORED,
            orders_id uuid NOT NULL,
            orders_digest text NOT NULL,
            orders_kind text GENERATED ALWAYS AS ('WORKING_ORDERS') STORED,
            decided_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            exposure_valid_until timestamptz NOT NULL,
            monotonic_valid_until timestamptz NOT NULL,
            risk_evaluated_at timestamptz NOT NULL,
            risk_context text NOT NULL CHECK (
                octet_length(risk_context) BETWEEN 1 AND 16000
                AND risk_context IS JSON ARRAY WITH UNIQUE KEYS
            ),
            manifest_version integer NOT NULL DEFAULT 1 CHECK (manifest_version = 1),
            UNIQUE (scope_id, intent_id, claim_id, id),
            FOREIGN KEY (scope_id, intent_id, authorization_id, operation, fingerprint)
                REFERENCES public.execution_approvals
                    (scope_id, intent_id, authorization_id, operation, fingerprint),
            FOREIGN KEY (scope_id, authorization_id, approval_issued_at,
                approval_expires_at)
                REFERENCES public.execution_approvals
                    (scope_id, authorization_id, issued_at, expires_at),
            FOREIGN KEY (scope_id, authorization_id, principal_id, policy_id,
                policy_digest)
                REFERENCES mrml_authority.approval_mini_policies
                    (scope_id, authorization_id, principal_id, policy_id, digest),
            FOREIGN KEY (scope_id, intent_id, native_id, principal_id, fingerprint,
                policy_digest, native_digest, native_recorded_at, native_record_before)
                REFERENCES mrml_authority.native_evidence
                    (scope_id, intent_id, id, operator_id, intent_sha256, policy_sha256,
                        evidence_sha256, recorded_at, record_before),
            FOREIGN KEY (scope_id, positions_id, positions_kind, positions_digest)
                REFERENCES public.broker_observations (scope_id, id, kind, digest),
            FOREIGN KEY (scope_id, orders_id, orders_kind, orders_digest)
                REFERENCES public.broker_observations (scope_id, id, kind, digest),
            FOREIGN KEY (reservation_id, scope_id, authorization_id, gate_revision,
                decided_at, id) REFERENCES public.execution_reservations
                    (id, scope_id, authorization_id, gate_revision, decided_at,
                        native_decision_id),
            CONSTRAINT fk_native_decision_claim
            FOREIGN KEY (scope_id, intent_id, claim_id, id)
                REFERENCES public.execution_claims
                    (scope_id, intent_id, id, native_decision_id)
                DEFERRABLE INITIALLY DEFERRED,
            CHECK (isfinite(decided_at) AND isfinite(expires_at)
                AND approval_issued_at <= decided_at
                AND native_recorded_at <= decided_at
                AND decided_at <= risk_evaluated_at AND risk_evaluated_at < expires_at
                AND expires_at <= approval_expires_at
                AND expires_at <= native_record_before
                AND isfinite(exposure_valid_until)
                AND expires_at <= exposure_valid_until
                AND isfinite(monotonic_valid_until)
                AND expires_at <= monotonic_valid_until
            ),
            CONSTRAINT native_operational_decisions_disabled CHECK (false)
        );
        ALTER TABLE public.execution_claims ADD CONSTRAINT fk_claim_native_decision
            FOREIGN KEY (scope_id, intent_id, id, native_decision_id)
            REFERENCES mrml_authority.native_open_decisions
                (scope_id, intent_id, claim_id, id)
            DEFERRABLE INITIALLY DEFERRED;
        ALTER TABLE public.execution_reservations
            ADD CONSTRAINT fk_reservation_native_decision
            FOREIGN KEY (native_decision_id)
            REFERENCES mrml_authority.native_open_decisions (id)
            DEFERRABLE INITIALLY DEFERRED;

        CREATE FUNCTION mrml_authority.prepare_native_reservation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            PERFORM mrml_authority.lock_account(NEW.scope_id);
            IF NEW.gate_revision IS DISTINCT FROM (
                SELECT coalesce(max(revision), 0) FROM public.broker_gate_transitions
                WHERE scope_id = NEW.scope_id
            ) THEN
                RAISE EXCEPTION 'Native reservation gate revision changed';
            END IF;
            NEW.decided_at := clock_timestamp();
            RETURN NEW;
        END;
        $$;
        DROP TRIGGER bind_execution_reservation ON public.execution_reservations;
        CREATE TRIGGER bind_execution_reservation BEFORE INSERT
        ON public.execution_reservations FOR EACH ROW
        WHEN (NEW.native_decision_id IS NULL)
        EXECUTE FUNCTION public.mrml_bind_execution_reservation();
        CREATE TRIGGER bind_native_reservation BEFORE INSERT
        ON public.execution_reservations FOR EACH ROW
        WHEN (NEW.native_decision_id IS NOT NULL)
        EXECUTE FUNCTION mrml_authority.prepare_native_reservation();

        CREATE FUNCTION mrml_authority.bind_fresh_native_decision() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            PERFORM mrml_authority.lock_account(NEW.scope_id);
            IF NOT EXISTS (
                SELECT FROM mrml_authority.native_evidence n
                WHERE n.id = NEW.native_id
                    AND n.recording_transaction = pg_current_xact_id()
            ) THEN
                RAISE EXCEPTION 'Native capture must be recorded with the decision';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER bind_fresh_native_decision BEFORE INSERT
        ON mrml_authority.native_open_decisions FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.bind_fresh_native_decision();
        CREATE TRIGGER execution_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.native_open_decisions FOR EACH STATEMENT
        EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE FUNCTION mrml_authority.native_decision_commit_window() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT (NEW.decided_at <= clock_timestamp()
                AND clock_timestamp() < NEW.expires_at) THEN
                RAISE EXCEPTION 'Native admission commit deadline reached';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE CONSTRAINT TRIGGER native_decision_commit_window AFTER INSERT
        ON mrml_authority.native_open_decisions DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.native_decision_commit_window();

        REVOKE ALL ON mrml_authority.native_open_decisions FROM PUBLIC;
        REVOKE ALL ON FUNCTION mrml_authority.prepare_native_reservation(),
            mrml_authority.bind_fresh_native_decision(),
            mrml_authority.native_decision_commit_window() FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    if context.is_offline_mode():
        raise RuntimeError(
            "Native admission downgrade requires an online history check"
        )
    op.execute("""
        LOCK TABLE public.execution_claims, public.execution_reservations,
            mrml_authority.native_open_decisions IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.native_open_decisions)
                OR EXISTS (SELECT FROM public.execution_claims
                    WHERE native_decision_id IS NOT NULL)
                OR EXISTS (SELECT FROM public.execution_reservations
                    WHERE native_decision_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade with native admission history';
            END IF;
        END $$;
        ALTER TABLE public.execution_claims DROP CONSTRAINT fk_claim_native_decision;
        ALTER TABLE public.execution_reservations
            DROP CONSTRAINT fk_reservation_native_decision;
        DROP TABLE mrml_authority.native_open_decisions;
        DROP TRIGGER bind_native_reservation ON public.execution_reservations;
        DROP TRIGGER bind_execution_reservation ON public.execution_reservations;
        CREATE TRIGGER bind_execution_reservation BEFORE INSERT
        ON public.execution_reservations FOR EACH ROW
        EXECUTE FUNCTION public.mrml_bind_execution_reservation();
        ALTER TABLE public.execution_claims DROP COLUMN native_decision_id;
        ALTER TABLE public.execution_reservations DROP COLUMN native_decision_id;
        DROP TRIGGER tag_native_recording_transaction ON mrml_authority.native_evidence;
        DROP FUNCTION mrml_authority.tag_native_recording_transaction();
        ALTER TABLE mrml_authority.native_evidence
            DROP CONSTRAINT uq_native_admission_evidence,
            DROP COLUMN recording_transaction;
        ALTER TABLE mrml_authority.approval_mini_policies
            DROP CONSTRAINT uq_native_admission_approval;
        DROP FUNCTION mrml_authority.prepare_native_reservation();
        DROP FUNCTION mrml_authority.bind_fresh_native_decision();
        DROP FUNCTION mrml_authority.native_decision_commit_window();
    """)
