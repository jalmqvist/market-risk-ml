"""Persist immutable exact-action approvals without dispatch authority."""

import sqlalchemy as sa
from alembic import context, op

revision = "0009_exact_action_approvals"
down_revision = "0008_successive_claims"
branch_labels = None
depends_on = None

_SIGNATURE = "uuid, uuid, text, text, text, text, timestamptz"


def _schema() -> str:
    conn = op.get_bind()
    schema = conn.scalar(sa.text("SELECT current_schema()"))
    return conn.dialect.identifier_preparer.quote_schema(schema)


def upgrade() -> None:
    op.create_table(
        "execution_approvals",
        sa.Column("authorization_id", sa.Uuid(), primary_key=True),
        sa.Column("intent_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("scope_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.String(128), nullable=False),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("canonical_request", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("operator", sa.String(128), nullable=False),
        sa.Column("confirmation", sa.String(16), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["scope_id", "intent_id"],
            ["execution_intents.scope_id", "execution_intents.id"],
        ),
        sa.CheckConstraint(
            "confirmation = 'CONFIRMED'", name="ck_approval_confirmation"
        ),
        sa.CheckConstraint("expires_at > issued_at", name="ck_approval_expiry"),
    )
    if op.get_context().dialect.name != "postgresql":
        return
    schema = _schema()
    op.execute(f"""
        CREATE TRIGGER execution_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON {schema}.execution_approvals
        FOR EACH STATEMENT EXECUTE FUNCTION {schema}.mrml_execution_immutable()
    """)
    op.execute(f"""
        CREATE FUNCTION {schema}.mrml_issue_approval(
            p_intent uuid, p_authorization uuid, p_account text, p_canonical text,
            p_fingerprint text, p_operator text, p_started timestamptz
        ) RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
        AS $$
        DECLARE
            bound_scope uuid;
            bound_operation text;
            issued timestamptz;
        BEGIN
            IF session_user <> 'mrml_issuer' THEN
                RAISE EXCEPTION 'Issuer login required' USING ERRCODE = '42501';
            END IF;
            SELECT i.scope_id, i.operation INTO bound_scope, bound_operation
            FROM {schema}.execution_intents i
            JOIN {schema}.execution_accounts a ON a.id = i.scope_id
            WHERE i.id = p_intent AND a.provider = 'IG' AND a.environment = 'demo'
                AND a.account_id = p_account
                AND i.authorization_id = p_authorization::text
                AND i.operation = i.request->>'operation'
                AND i.request->>'version' = '1'
                AND i.request->>'instrument' = 'CS.D.EURUSD.CEEM.IP'
                AND i.request::jsonb = p_canonical::jsonb
                AND i.fingerprint = p_fingerprint
                AND i.fingerprint =
                    encode(sha256(convert_to(p_canonical, 'UTF8')), 'hex');
            IF NOT FOUND OR p_operator IS NULL
                OR length(p_operator) NOT BETWEEN 1 AND 128
            THEN
                RAISE EXCEPTION 'Approval binding refused' USING ERRCODE = '22023';
            END IF;

            -- Serialize concurrent attempts for this intent before checking time.
            PERFORM pg_advisory_xact_lock(hashtextextended(p_intent::text, 51831));
            issued := clock_timestamp();
            IF p_started IS NULL OR issued < p_started
                OR issued >= p_started + interval '60 seconds' THEN
                RAISE EXCEPTION 'Confirmation expired' USING ERRCODE = '22023';
            END IF;
            INSERT INTO {schema}.execution_approvals (
                authorization_id, intent_id, scope_id, account_id, operation,
                canonical_request, fingerprint, operator, confirmation,
                issued_at, expires_at
            ) VALUES (
                p_authorization, p_intent, bound_scope, p_account, bound_operation,
                p_canonical, p_fingerprint, p_operator, 'CONFIRMED', issued,
                p_started + interval '5 minutes'
            ) ON CONFLICT DO NOTHING;
        END;
        $$;
    """)
    op.execute(
        f"REVOKE ALL ON FUNCTION {schema}.mrml_issue_approval({_SIGNATURE}) FROM PUBLIC"
    )


def downgrade() -> None:
    if context.is_offline_mode():
        raise RuntimeError("Approval downgrade requires an online emptiness check")
    conn = op.get_bind()
    if conn.dialect.name == "postgresql":
        schema = _schema()
        op.execute(f"LOCK TABLE {schema}.execution_approvals IN ACCESS EXCLUSIVE MODE")
    if conn.scalar(sa.text("SELECT 1 FROM execution_approvals LIMIT 1")) is not None:
        raise RuntimeError("Cannot downgrade with immutable approval history")
    if conn.dialect.name == "postgresql":
        op.execute(f"DROP FUNCTION {schema}.mrml_issue_approval({_SIGNATURE})")
    op.drop_table("execution_approvals")
