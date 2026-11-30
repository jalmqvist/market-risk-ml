"""Record single-use, non-dispatchable approval reservations."""

import sqlalchemy as sa
from alembic import context, op

revision = "0010_execution_reservations"
down_revision = "0009_exact_action_approvals"
branch_labels = None
depends_on = None


def _schema() -> str:
    conn = op.get_bind()
    identifier = conn.scalar(sa.text("SELECT current_schema()"))
    return conn.dialect.identifier_preparer.quote_schema(identifier)


def upgrade() -> None:
    op.create_table(
        "execution_reservations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "authorization_id",
            sa.Uuid(),
            sa.ForeignKey("execution_approvals.authorization_id"),
            unique=True,
            nullable=False,
        ),
        sa.Column(
            "scope_id",
            sa.Uuid(),
            sa.ForeignKey("execution_accounts.id"),
            nullable=False,
        ),
        sa.Column("gate_revision", sa.Integer(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope_id", "gate_revision"),
        sa.CheckConstraint(
            "gate_revision >= 0", name="ck_execution_reservation_revision"
        ),
    )
    if op.get_context().dialect.name != "postgresql":
        return
    schema = _schema()
    op.execute(f"""
        CREATE FUNCTION {schema}.mrml_bind_execution_reservation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
        AS $$
        DECLARE
            bound_account text;
            issued timestamptz;
            expires timestamptz;
            current_revision integer;
        BEGIN
            -- A fresh snapshot after taking the account lock is required.
            IF current_setting('transaction_isolation') <> 'read committed' THEN
                RAISE EXCEPTION 'Reservation requires read committed'
                    USING ERRCODE = '22023';
            END IF;
            SELECT account_id INTO bound_account
            FROM {schema}.execution_accounts
            WHERE id = NEW.scope_id AND provider = 'IG' AND environment = 'demo'
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Reservation scope refused' USING ERRCODE = '22023';
            END IF;
            SELECT COALESCE(max(revision), 0) INTO current_revision
            FROM {schema}.broker_gate_transitions WHERE scope_id = NEW.scope_id;
            IF NEW.gate_revision IS DISTINCT FROM current_revision THEN
                RAISE EXCEPTION 'Reservation gate revision changed'
                    USING ERRCODE = '22023';
            END IF;
            SELECT a.issued_at, a.expires_at INTO issued, expires
            FROM {schema}.execution_approvals a
            JOIN {schema}.execution_intents i
                ON i.scope_id = a.scope_id AND i.id = a.intent_id
            WHERE a.authorization_id = NEW.authorization_id
                AND a.scope_id = NEW.scope_id
                AND a.account_id = bound_account AND a.confirmation = 'CONFIRMED'
                AND length(a.operator) > 0
                AND i.authorization_id = a.authorization_id::text
                AND i.operation = a.operation AND i.operation IN ('OPEN', 'CLOSE')
                AND i.request->>'operation' = i.operation
                AND i.request->>'instrument' = 'CS.D.EURUSD.CEEM.IP'
                AND i.request->>'version' = '1'
                AND i.request::jsonb = a.canonical_request::jsonb
                AND i.fingerprint = a.fingerprint
                AND a.fingerprint =
                    encode(sha256(convert_to(a.canonical_request, 'UTF8')), 'hex');
            NEW.decided_at := clock_timestamp();
            IF NOT FOUND OR NEW.decided_at < issued OR NEW.decided_at >= expires THEN
                RAISE EXCEPTION 'Reservation approval unavailable or expired'
                    USING ERRCODE = '22023';
            END IF;
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION {schema}.mrml_bind_execution_reservation() FROM PUBLIC;
        REVOKE ALL ON TABLE {schema}.execution_reservations FROM PUBLIC;
        DO $$
        DECLARE
            service_role name;
        BEGIN
            FOR service_role IN
                SELECT rolname FROM pg_roles
                WHERE rolname IN ('mrml_runtime', 'mrml_issuer')
            LOOP
                EXECUTE format(
                    'REVOKE ALL ON TABLE %I.execution_reservations FROM %I',
                    current_schema(), service_role
                );
                EXECUTE format(
                    'REVOKE ALL ON FUNCTION %I.mrml_bind_execution_reservation() '
                    'FROM %I',
                    current_schema(), service_role
                );
            END LOOP;
        END;
        $$;
        CREATE TRIGGER bind_execution_reservation
        BEFORE INSERT ON {schema}.execution_reservations
        FOR EACH ROW EXECUTE FUNCTION {schema}.mrml_bind_execution_reservation();
        CREATE TRIGGER execution_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON {schema}.execution_reservations
        FOR EACH STATEMENT EXECUTE FUNCTION {schema}.mrml_execution_immutable();
    """)


def downgrade() -> None:
    if context.is_offline_mode():
        raise RuntimeError("Reservation downgrade requires an online emptiness check")
    conn = op.get_bind()
    postgres = conn.dialect.name == "postgresql"
    if postgres:
        op.execute(
            f"LOCK TABLE {_schema()}.execution_reservations IN ACCESS EXCLUSIVE MODE"
        )
    if conn.scalar(sa.text("SELECT 1 FROM execution_reservations LIMIT 1")) is not None:
        raise RuntimeError("Cannot downgrade with immutable reservation history")
    op.drop_table("execution_reservations")
    if postgres:
        op.execute(f"DROP FUNCTION {_schema()}.mrml_bind_execution_reservation()")
