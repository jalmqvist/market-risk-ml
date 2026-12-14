"""Allow fresh empirical issuance after unused expiry, retaining decision budgets."""

from alembic import op

revision = "0038_empirical_unused_approval"
down_revision = "0037_empirical_actual_demo"

_TABLE = "mrml_authority.empirical_open_approvals"
_KEY = "empirical_open_approvals_scope_id_operation_key"
_HISTORY = "WHERE approval.scope_id = a.id AND approval.operation = 'CLOSE'"
_ACTIVE = _HISTORY + " AND approval.expires_at > statement_timestamp()"


def _close_presentation(old: str, new: str) -> None:
    # Preserve the distinct lane and predecessor checks in both 0037 bodies.
    for suffix in ("", "_actual"):
        name = f"public.mrml_present_empirical_close{suffix}(uuid,text,text)"
        op.execute(f"""
            DO $patch$
            DECLARE body text := pg_get_functiondef('{name}'::regprocedure);
            BEGIN
                IF strpos(body, $old${old}$old$) = 0 THEN
                    RAISE EXCEPTION 'Unexpected empirical CLOSE presentation';
                END IF;
                EXECUTE replace(body, $old${old}$old$, $new${new}$new$);
            END;
            $patch$;
        """)


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT {_KEY}")
    _close_presentation(_HISTORY, _ACTIVE)
    op.execute("""
        CREATE FUNCTION mrml_authority.guard_empirical_issuance()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE checked timestamptz;
        BEGIN
            -- All four issuers take this same READ COMMITTED account lock.
            -- Read a new snapshot after any wait, including concurrent credits.
            PERFORM mrml_authority.lock_account(NEW.scope_id);
            checked := clock_timestamp();
            IF checked >= NEW.expires_at OR EXISTS (
                SELECT FROM mrml_authority.empirical_open_approvals a
                WHERE a.scope_id = NEW.scope_id AND a.operation = NEW.operation
                  AND (
                    a.expires_at > checked
                    OR a.evidence_lane <> NEW.evidence_lane
                    OR a.principal_id <> NEW.principal_id
                    OR a.policy_id <> NEW.policy_id
                    OR EXISTS (
                        SELECT FROM mrml_authority.empirical_close_capture_credits c
                        WHERE c.authorization_id = a.authorization_id)
                    OR EXISTS (
                        SELECT FROM mrml_authority.empirical_open_evidence e
                        WHERE e.authorization_id = a.authorization_id)
                    OR EXISTS (
                        SELECT FROM public.execution_reservations r
                        WHERE r.authorization_id = a.authorization_id)
                    OR EXISTS (
                        SELECT FROM public.execution_claims c
                        WHERE c.intent_id = a.intent_id)
                    OR EXISTS (
                        SELECT FROM public.execution_evidence e
                        WHERE e.intent_id = a.intent_id AND e.kind = 'DISPATCH_CLAIM')
                  )
            ) OR EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds h
                WHERE h.scope_id = NEW.scope_id AND (
                    (h.request_context->'version' = '5'::jsonb
                     AND coalesce(h.request_context->>'operation','OPEN')
                         = NEW.operation)
                    OR (NEW.operation = 'OPEN'
                        AND mrml_authority.native_hold_state(h.id) <> 'cleared')
                )
            ) OR EXISTS (
                SELECT FROM mrml_authority.empirical_open_decisions d
                WHERE d.scope_id = NEW.scope_id AND d.operation = NEW.operation
            ) OR EXISTS (
                SELECT FROM mrml_authority.dispatch_attempts d
                WHERE d.scope_id = NEW.scope_id AND d.operation = NEW.operation
            ) THEN
                RAISE EXCEPTION 'Empirical issuance refused' USING ERRCODE = '22023';
            END IF;
            -- CLOSE presentation already excludes unrelated pending holds and
            -- requires the exact reconciled OPEN. Keep the original identity keys.
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION mrml_authority.guard_empirical_issuance() FROM PUBLIC;
        CREATE TRIGGER guard_empirical_issuance
        BEFORE INSERT ON mrml_authority.empirical_open_approvals
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.guard_empirical_issuance();
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    # Restore uniqueness first. Multiple historical rows must abort downgrade.
    op.execute(
        f"ALTER TABLE {_TABLE} ADD CONSTRAINT {_KEY} UNIQUE (scope_id, operation)"
    )
    op.execute(f"DROP TRIGGER guard_empirical_issuance ON {_TABLE}")
    op.execute("DROP FUNCTION mrml_authority.guard_empirical_issuance()")
    _close_presentation(_ACTIVE, _HISTORY)
