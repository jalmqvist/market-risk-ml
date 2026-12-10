"""Establish the staged native-backed empirical successor boundary."""

from alembic import op

revision = "0033_empirical_native_successor"
down_revision = "0032_empirical_recon_uncertain"

_READER = "mrml_acquisition_api.read_empirical_reconciliation_source(uuid,uuid,text)"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        CREATE TABLE mrml_authority.empirical_native_reconciliation_lineage (
            attempt_id uuid PRIMARY KEY
                REFERENCES mrml_authority.dispatch_attempts(id),
            scope_id uuid NOT NULL REFERENCES public.execution_accounts(id),
            principal_id uuid NOT NULL,
            account_id text NOT NULL,
            source_sha256 text NOT NULL
                CHECK (source_sha256 ~ '^[0-9a-f]{{64}}$'),
            predicate_version text NOT NULL
                CHECK (predicate_version = 'empirical-native-successor-v1'),
            outcome text NOT NULL
                CHECK (outcome IN ('expected', 'abnormal', 'rejected', 'unresolved')),
            attribution jsonb NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        REVOKE ALL ON mrml_authority.empirical_native_reconciliation_lineage
            FROM PUBLIC;
        CREATE TRIGGER immutable_empirical_native_reconciliation_lineage
        BEFORE UPDATE OR DELETE ON
            mrml_authority.empirical_native_reconciliation_lineage
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        DO $reader$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'
                    ::regprocedure
            ) INTO STRICT definition;
            definition := replace(
                definition,
                'empirical_reconciliation_snapshot',
                'read_empirical_reconciliation_source'
            );
            definition := replace(
                definition,
                'session_user = ''mrml_admission_service''',
                'session_user = ''mrml_reconciliation_service'''
            );
            definition := replace(
                definition,
                'service.service_name = session_user',
                'service.service_name = ''mrml_admission_service'''
            );
            definition := replace(
                definition,
                'h.service_name = session_user',
                'h.service_name = ''mrml_admission_service'''
            );
            IF strpos(
                definition,
                'session_user = ''mrml_reconciliation_service'''
            ) = 0 OR strpos(
                definition,
                'service.service_name = ''mrml_admission_service'''
            ) = 0 OR strpos(
                definition,
                'h.service_name = ''mrml_admission_service'''
            ) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical source reader definition';
            END IF;
            EXECUTE definition;
        END;
        $reader$;
        REVOKE ALL ON FUNCTION {_READER} FROM PUBLIC;

        DO $legacy$
        BEGIN
            IF EXISTS (
                SELECT FROM pg_roles WHERE rolname = 'mrml_admission_service'
            ) THEN
                REVOKE ALL ON FUNCTION
                    mrml_acquisition_api.record_empirical_open_reconciliation(
                        uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                        timestamptz,timestamptz,jsonb,jsonb
                    ) FROM mrml_admission_service;
                REVOKE ALL ON FUNCTION
                    mrml_acquisition_api.record_empirical_open_attribution(
                        uuid,uuid,text,text,text
                    ) FROM mrml_admission_service;
            END IF;
        END;
        $legacy$;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        DO $rollback$
        BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_native_reconciliation_lineage
            ) THEN
                RAISE EXCEPTION
                    'Cannot discard immutable empirical reconciliation lineage';
            END IF;
        END;
        $rollback$;
        DROP FUNCTION {_READER};
        DROP TABLE mrml_authority.empirical_native_reconciliation_lineage;
    """)
