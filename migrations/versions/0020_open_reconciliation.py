"""Bind protected OPEN reconciliation to an exact synthetic attempt."""

from alembic import op

revision = "0020_open_reconciliation"
down_revision = "0019_protected_recovery"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE TABLE mrml_authority.synthetic_open_attempts (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL UNIQUE,
            intent_id uuid NOT NULL,
            decision_id uuid NOT NULL UNIQUE,
            claim_id uuid NOT NULL UNIQUE,
            request_sha256 text NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64}$'),
            request_reference text NOT NULL
                CHECK (request_reference ~ '^[A-Za-z0-9_-]{1,30}$'),
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (scope_id, intent_id, id),
            FOREIGN KEY (scope_id, intent_id, claim_id, decision_id)
                REFERENCES mrml_authority.native_open_decisions
                    (scope_id, intent_id, claim_id, id)
        );
        CREATE TABLE mrml_authority.synthetic_open_resolutions (
            attempt_id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            intent_id uuid NOT NULL,
            successor_revision integer NOT NULL CHECK (successor_revision > 0),
            acknowledgement_id uuid NOT NULL,
            confirmation_id uuid NOT NULL,
            positions_id uuid NOT NULL,
            positions_kind text GENERATED ALWAYS AS ('POSITIONS') STORED,
            orders_id uuid NOT NULL,
            orders_kind text GENERATED ALWAYS AS ('WORKING_ORDERS') STORED,
            outcome text NOT NULL CHECK (outcome IN ('accepted', 'rejected')),
            deal_id text,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (scope_id, successor_revision),
            FOREIGN KEY (scope_id, successor_revision)
                REFERENCES public.broker_gate_transitions (scope_id, revision),
            FOREIGN KEY (scope_id, intent_id, acknowledgement_id)
                REFERENCES public.broker_observations (scope_id, intent_id, id),
            FOREIGN KEY (scope_id, intent_id, confirmation_id)
                REFERENCES public.broker_observations (scope_id, intent_id, id),
            FOREIGN KEY (scope_id, positions_id, positions_kind)
                REFERENCES public.broker_observations (scope_id, id, kind),
            FOREIGN KEY (scope_id, orders_id, orders_kind)
                REFERENCES public.broker_observations (scope_id, id, kind),
            CHECK ((outcome = 'accepted') = (deal_id IS NOT NULL)),
            FOREIGN KEY (scope_id, intent_id, attempt_id)
                REFERENCES mrml_authority.synthetic_open_attempts
                    (scope_id, intent_id, id)
        );
        CREATE TRIGGER account_serialization BEFORE INSERT
        ON mrml_authority.synthetic_open_attempts FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.serialize_scoped_insert();
        CREATE TRIGGER account_serialization BEFORE INSERT
        ON mrml_authority.synthetic_open_resolutions FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.serialize_scoped_insert();
        CREATE TRIGGER immutable_synthetic_open_attempts
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.synthetic_open_attempts
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE TRIGGER immutable_synthetic_open_resolutions
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.synthetic_open_resolutions
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
        REVOKE ALL ON mrml_authority.synthetic_open_attempts,
            mrml_authority.synthetic_open_resolutions FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.synthetic_open_attempts) THEN
                RAISE EXCEPTION 'Cannot discard protected OPEN reconciliation history';
            END IF;
        END $$;
        DROP TABLE mrml_authority.synthetic_open_resolutions,
            mrml_authority.synthetic_open_attempts;
    """)
