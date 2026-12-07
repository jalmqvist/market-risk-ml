"""Fence native admission with an immutable account recovery journal."""

from alembic import op

revision = "0019_protected_recovery"
down_revision = "0018_native_authority"

_API = (
    "establish_native_hold(jsonb, xid8, integer)",
    "inspect_native_hold(uuid, uuid)",
    "recover_native_hold(uuid, uuid, jsonb, text)",
)


_WRITER = (
    "mrml_acquisition_api.write_native_open(uuid, uuid, uuid, uuid, uuid, uuid, text, "
    "uuid, uuid, timestamptz, timestamptz, timestamptz, text)"
)
_WRITER_ANCHOR = (
    "            -- The canonical record's DB timestamp is the decision anchor."
)
_WRITER_FENCE = """            PERFORM mrml_authority.require_original_native_hold(
                wanted_scope, target, principal, decision, claim, capture
            );

"""


def _replace_writer_fence(*, install: bool) -> None:
    # Preserve the reviewed 0018 routine and its ACL. Fail the migration if
    # the expected insertion point is missing or ambiguous.
    original = _WRITER_ANCHOR if install else _WRITER_FENCE + _WRITER_ANCHOR
    replacement = _WRITER_FENCE + _WRITER_ANCHOR if install else _WRITER_ANCHOR
    op.execute(f"""
        DO $migration$
        DECLARE definition text := pg_get_functiondef('{_WRITER}'::regprocedure);
        BEGIN
            IF length(definition) - length(replace(definition, $anchor$
{original}$anchor$, '')) <> length($anchor$
{original}$anchor$) THEN
                RAISE EXCEPTION 'Unexpected native guarded writer definition';
            END IF;
            EXECUTE replace(definition, $anchor$
{original}$anchor$, $replacement$
{replacement}$replacement$);
        END;
        $migration$;
    """)


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE TABLE mrml_authority.native_recovery_holds (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL REFERENCES public.execution_accounts(id),
            service_name name NOT NULL,
            original_xid xid8 NOT NULL UNIQUE,
            request_context jsonb NOT NULL,
            established_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX native_recovery_scope
            ON mrml_authority.native_recovery_holds (scope_id);

        CREATE TABLE mrml_authority.native_recovery_events (
            hold_id uuid NOT NULL REFERENCES mrml_authority.native_recovery_holds(id),
            revision integer NOT NULL CHECK (revision > 0),
            state text NOT NULL CHECK (
                state IN (
                    'committed', 'not_committed', 'conflict', 'unverifiable', 'cleared'
                )
            ),
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            actor name NOT NULL DEFAULT session_user,
            original_xact_status text CHECK (
                original_xact_status IN ('committed', 'aborted')
            ),
            primary_snapshot_sha256 text,
            marker_snapshot_sha256 text,
            administrator text,
            reason text,
            PRIMARY KEY (hold_id, revision),
            CHECK ((state = 'cleared') =
                (administrator IS NOT NULL AND reason IS NOT NULL)),
            CHECK (state NOT IN ('not_committed', 'cleared')
                OR original_xact_status IS NOT DISTINCT FROM 'aborted'),
            CHECK (state NOT IN ('not_committed', 'cleared')
                OR primary_snapshot_sha256 IS NULL),
            CHECK (state <> 'committed' OR (
                original_xact_status IS DISTINCT FROM 'aborted'
                AND primary_snapshot_sha256 IS NOT NULL
                AND primary_snapshot_sha256 IS NOT DISTINCT FROM marker_snapshot_sha256
            ))
        );
        CREATE TRIGGER immutable_recovery_holds BEFORE UPDATE OR DELETE OR TRUNCATE
            ON mrml_authority.native_recovery_holds FOR EACH STATEMENT
            EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE TRIGGER immutable_recovery_events BEFORE UPDATE OR DELETE OR TRUNCATE
            ON mrml_authority.native_recovery_events FOR EACH STATEMENT
            EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE FUNCTION mrml_authority.require_recovery_transaction(mutating boolean)
        RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF pg_is_in_recovery()
                OR current_setting('transaction_isolation') <> 'read committed'
                OR (mutating AND (
                    current_setting('transaction_read_only') <> 'off'
                    OR current_setting('synchronous_commit') <> 'on'
                ))
            THEN
                RAISE EXCEPTION 'Unsupported native recovery transaction configuration';
            END IF;
        END;
        $$;

        CREATE FUNCTION mrml_authority.native_xact_status(original xid8) RETURNS text
        LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
            SELECT pg_xact_status(original)
        $$;

        CREATE FUNCTION mrml_authority.native_hold_state(target uuid) RETURNS text
        LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
            SELECT coalesce((
                SELECT state FROM mrml_authority.native_recovery_events
                WHERE hold_id = target ORDER BY revision DESC LIMIT 1
            ), 'pending')
        $$;

        CREATE FUNCTION mrml_authority.native_hold_has_history(context jsonb)
        RETURNS boolean
        LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
            SELECT EXISTS (
                SELECT FROM mrml_authority.native_open_decisions
                WHERE id = (context->>'decision')::uuid
                   OR claim_id = (context->>'claim')::uuid
                   OR native_id = (context->>'attestation')::uuid
                   OR intent_id = (context->>'intent')::uuid
            ) OR EXISTS (
                SELECT FROM mrml_authority.native_evidence
                WHERE id = (context->>'attestation')::uuid
                   OR acquisition_id = (context->>'acquisition')::uuid
                   OR request_id = (context->>'request')::uuid
                   OR session_id = (context->>'session')::uuid
            ) OR EXISTS (
                SELECT FROM public.execution_reservations r
                WHERE r.id = (context->>'decision')::uuid
                   OR r.native_decision_id = (context->>'decision')::uuid
                   OR EXISTS (
                        SELECT FROM public.execution_approvals a
                        WHERE a.intent_id = (context->>'intent')::uuid
                            AND (a.scope_id, a.authorization_id)
                                = (r.scope_id, r.authorization_id)
                   )
            ) OR EXISTS (
                SELECT FROM public.execution_claims
                WHERE id = (context->>'claim')::uuid
                   OR intent_id = (context->>'intent')::uuid
                   OR native_decision_id = (context->>'decision')::uuid
            ) OR EXISTS (
                SELECT FROM public.execution_evidence
                WHERE id = (context->>'claim')::uuid
            )
        $$;

        CREATE FUNCTION mrml_authority.scoped_native_recovery(target uuid)
        RETURNS boolean
        LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
            SELECT session_user = 'mrml_admission_service'
                AND NOT pg_is_in_recovery()
                AND EXISTS (
                    SELECT FROM mrml_authority.acquisition_service_scope
                    WHERE service_name = session_user AND scope_id = target
                )
        $$;
    """)
    # Keep identity reuse forbidden after clearance, including reuse of any
    # original write-set identity with a different hold UUID.
    for field in (
        "intent",
        "decision",
        "claim",
        "attestation",
        "acquisition",
        "request",
        "session",
    ):
        op.execute(f"""
            CREATE UNIQUE INDEX native_recovery_{field}
            ON mrml_authority.native_recovery_holds
            (((request_context->>'{field}')::uuid))
        """)
    op.execute("""
        CREATE FUNCTION mrml_acquisition_api.establish_native_hold(
            context jsonb, original xid8, backend integer
        ) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            scope uuid := (context->>'scope')::uuid;
            hold uuid := (context->>'hold')::uuid;
            field text;
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            IF NOT mrml_authority.scoped_native_recovery(scope)
                OR context->'version' IS DISTINCT FROM '4'::jsonb
                OR context->>'service' IS DISTINCT FROM session_user::text
                OR context->>'xid' IS DISTINCT FROM original::text
                OR context->>'sha256' IS NULL OR context->>'sha256' !~ '^[0-9a-f]{64}$'
                OR backend IS NULL OR backend = pg_backend_pid()
            THEN
                RAISE EXCEPTION 'Invalid native recovery context';
            END IF;
            FOREACH field IN ARRAY ARRAY[
                'hold', 'scope', 'intent', 'principal', 'decision', 'claim',
                'attestation', 'acquisition', 'request', 'session'
            ] LOOP
                IF context->>field IS NULL OR
                    (context->>field)::uuid::text <> context->>field THEN
                    RAISE EXCEPTION 'Invalid native recovery identity';
                END IF;
            END LOOP;
            IF context - ARRAY[
                'hold', 'scope', 'intent', 'principal', 'decision', 'claim',
                'attestation', 'acquisition', 'request', 'session',
                'xid', 'service', 'version', 'sha256'
            ] <> '{}'::jsonb THEN
                RAISE EXCEPTION 'Unexpected native recovery context fields';
            END IF;
            PERFORM mrml_authority.lock_account(scope);
            IF NOT mrml_authority.scoped_native_recovery(scope) OR EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds h
                WHERE h.scope_id = scope
                    AND mrml_authority.native_hold_state(h.id) <> 'cleared'
            ) THEN
                RAISE EXCEPTION 'Account recovery hold exists or scope unavailable';
            END IF;
            -- Inspect a live top-level transaction in another authenticated
            -- service backend. The full XID, rather than a PID or low XID,
            -- is the durable fence checked by the writer.
            IF pg_xact_status(original) IS DISTINCT FROM 'in progress' OR NOT EXISTS (
                SELECT FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
                WHERE l.pid = backend AND a.usename = session_user
                    AND a.datname = current_database() AND a.leader_pid IS NULL
                    AND l.locktype = 'transactionid' AND l.granted
                    AND l.mode = 'ExclusiveLock' AND l.transactionid = original::xid
            ) THEN
                RAISE EXCEPTION 'Original native transaction unavailable';
            END IF;
            PERFORM FROM mrml_acquisition_api.resolve_native_intent(
                (context->>'intent')::uuid, (context->>'principal')::uuid
            ) r WHERE r.scope_id = scope;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Native hold intent scope refused';
            END IF;
            IF mrml_authority.native_hold_has_history(context) THEN
                RAISE EXCEPTION 'Original native attempt already has authority history';
            END IF;
            INSERT INTO mrml_authority.native_recovery_holds
                (id, scope_id, service_name, original_xid, request_context)
            VALUES (hold, scope, session_user, original, context);
            RETURN hold;
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.inspect_native_hold(
            wanted_scope uuid, target uuid
        )
        RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(false);
            RETURN (
                SELECT jsonb_build_object(
                    'context', h.request_context,
                    'state', mrml_authority.native_hold_state(h.id)
                )
                FROM mrml_authority.native_recovery_holds h
                WHERE mrml_authority.scoped_native_recovery(wanted_scope)
                    AND h.scope_id = wanted_scope AND h.service_name = session_user
                    AND (h.id = target OR (
                        target IS NULL
                        AND mrml_authority.native_hold_state(h.id) <> 'cleared'
                    ))
            );
        END;
        $$;

        CREATE FUNCTION mrml_authority.require_original_native_hold(
            scope uuid, intent uuid, principal uuid, decision uuid, claim uuid,
            capture mrml_authority.native_evidence
        ) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            PERFORM mrml_authority.lock_account(scope);
            IF NOT mrml_authority.scoped_native_recovery(scope) OR NOT EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds h
                WHERE h.scope_id = scope AND h.original_xid = pg_current_xact_id()
                    AND h.service_name = session_user
                    AND mrml_authority.native_hold_state(h.id) = 'pending'
                    AND h.request_context @> jsonb_build_object(
                        'intent', intent, 'principal', principal, 'decision', decision,
                        'claim', claim, 'attestation', capture.id,
                        'acquisition', capture.acquisition_id,
                        'request', capture.request_id,
                        'session', capture.session_id, 'sha256', capture.evidence_sha256
                    )
            ) THEN
                RAISE EXCEPTION 'Native write requires original held transaction';
            END IF;
        END;
        $$;

        CREATE FUNCTION mrml_authority.fence_native_decision() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            capture mrml_authority.native_evidence%ROWTYPE;
            row_xid xid;
        BEGIN
            SELECT * INTO STRICT capture
            FROM mrml_authority.native_evidence WHERE id = NEW.native_id;
            PERFORM mrml_authority.require_original_native_hold(
                NEW.scope_id, NEW.intent_id, NEW.principal_id,
                NEW.id, NEW.claim_id, capture
            );
            SELECT xmin INTO row_xid
            FROM mrml_authority.native_open_decisions WHERE id = NEW.id;
            IF row_xid IS DISTINCT FROM pg_current_xact_id()::xid THEN
                RAISE EXCEPTION 'Native write requires the top-level held transaction';
            END IF;
            RETURN NULL;
        END;
        $$;
        CREATE TRIGGER fence_native_decision AFTER INSERT
            ON mrml_authority.native_open_decisions
            FOR EACH ROW EXECUTE FUNCTION mrml_authority.fence_native_decision();
    """)
    op.execute("""
        CREATE FUNCTION mrml_acquisition_api.recover_native_hold(
            wanted_scope uuid, target uuid, context jsonb, expected text
        ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            h mrml_authority.native_recovery_holds%ROWTYPE;
            previous text;
            outcome text;
            actual text;
            transaction_status text;
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            IF NOT mrml_authority.scoped_native_recovery(wanted_scope) THEN
                RAISE EXCEPTION 'Native recovery scope unavailable';
            END IF;
            PERFORM mrml_authority.lock_account(wanted_scope);
            IF NOT mrml_authority.scoped_native_recovery(wanted_scope) THEN
                RAISE EXCEPTION 'Native recovery scope unavailable';
            END IF;
            SELECT * INTO STRICT h FROM mrml_authority.native_recovery_holds
            WHERE id = target AND scope_id = wanted_scope
                AND service_name = session_user;
            previous := mrml_authority.native_hold_state(h.id);
            IF previous IN ('cleared', 'conflict') THEN
                RETURN previous;
            END IF;
            transaction_status := mrml_authority.native_xact_status(h.original_xid);
            IF transaction_status = 'in progress' THEN
                RETURN 'pending';
            END IF;
            actual := mrml_acquisition_api.read_native_open(
                (h.request_context->>'decision')::uuid, wanted_scope,
                (h.request_context->>'intent')::uuid,
                (h.request_context->>'principal')::uuid,
                (h.request_context->>'claim')::uuid,
                (h.request_context->>'attestation')::uuid,
                (h.request_context->>'acquisition')::uuid,
                (h.request_context->>'request')::uuid,
                (h.request_context->>'session')::uuid,
                h.request_context->>'sha256'
            );
            IF (context IS NOT NULL AND context IS DISTINCT FROM h.request_context)
                OR (previous = 'not_committed' AND transaction_status = 'committed')
                OR (actual IS NOT NULL AND (
                    transaction_status = 'aborted' OR previous = 'not_committed'
                ))
                OR (actual IS NULL AND (
                    previous = 'committed'
                    OR mrml_authority.native_hold_has_history(h.request_context)
                ))
            THEN
                outcome := 'conflict';
            ELSIF context IS NULL THEN
                outcome := 'unverifiable';
            ELSIF actual IS NOT NULL THEN
                outcome := CASE WHEN expected IS NULL THEN 'unverifiable'
                    WHEN expected COLLATE "C" = actual COLLATE "C" THEN 'committed'
                    ELSE 'conflict' END;
            ELSIF transaction_status = 'aborted' THEN
                outcome := 'not_committed';
            ELSE
                outcome := 'unverifiable';
            END IF;
            IF outcome = 'unverifiable'
                AND previous IN ('committed', 'not_committed')
            THEN
                RETURN previous;
            END IF;
            IF previous <> outcome THEN
                INSERT INTO mrml_authority.native_recovery_events
                    (hold_id, revision, state, original_xact_status,
                     primary_snapshot_sha256, marker_snapshot_sha256)
                SELECT h.id, coalesce(max(revision), 0) + 1, outcome,
                    transaction_status,
                    encode(sha256(convert_to(actual, 'UTF8')), 'hex'),
                    encode(sha256(convert_to(expected, 'UTF8')), 'hex')
                FROM mrml_authority.native_recovery_events WHERE hold_id = h.id;
            END IF;
            RETURN outcome;
        END;
        $$;

        CREATE FUNCTION mrml_authority.clear_native_hold(
            target uuid, reviewed_by text, review_reason text
        ) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            h mrml_authority.native_recovery_holds%ROWTYPE;
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            IF length(btrim(coalesce(reviewed_by, ''))) NOT BETWEEN 1 AND 128
                OR length(btrim(coalesce(review_reason, ''))) NOT BETWEEN 12 AND 1000
                OR NOT EXISTS (
                    SELECT FROM pg_database WHERE datname = current_database()
                        AND datdba = (
                            SELECT oid FROM pg_roles WHERE rolname = session_user
                        )
                )
            THEN
                RAISE EXCEPTION 'Explicit database owner clearance and reason required';
            END IF;
            SELECT * INTO STRICT h
            FROM mrml_authority.native_recovery_holds WHERE id = target;
            PERFORM mrml_authority.lock_account(h.scope_id);
            IF mrml_authority.native_hold_state(h.id) <> 'not_committed'
                OR mrml_authority.native_xact_status(h.original_xid)
                    IS DISTINCT FROM 'aborted'
                OR mrml_authority.native_hold_has_history(h.request_context)
            THEN
                RAISE EXCEPTION 'Native recovery hold is not eligible for clearance';
            END IF;
            INSERT INTO mrml_authority.native_recovery_events
                (hold_id, revision, state, original_xact_status, administrator, reason)
            SELECT h.id, max(revision) + 1, 'cleared', 'aborted',
                btrim(reviewed_by), btrim(review_reason)
            FROM mrml_authority.native_recovery_events WHERE hold_id = h.id;
        END;
        $$;

        REVOKE ALL ON FUNCTION
            mrml_authority.native_hold_state(uuid),
            mrml_authority.require_recovery_transaction(boolean),
            mrml_authority.native_xact_status(xid8),
            mrml_authority.require_original_native_hold(
                uuid, uuid, uuid, uuid, uuid, mrml_authority.native_evidence
            ),
            mrml_authority.native_hold_has_history(jsonb),
            mrml_authority.scoped_native_recovery(uuid),
            mrml_authority.fence_native_decision(),
            mrml_authority.clear_native_hold(uuid, text, text)
        FROM PUBLIC;
    """)
    _replace_writer_fence(install=True)
    for signature in _API:
        op.execute(
            f"REVOKE ALL ON FUNCTION mrml_acquisition_api.{signature} FROM PUBLIC"
        )


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.native_recovery_holds) THEN
                RAISE EXCEPTION 'Native recovery history prevents downgrade';
            END IF;
        END $$;
        DROP TRIGGER fence_native_decision ON mrml_authority.native_open_decisions;
        DROP FUNCTION mrml_authority.fence_native_decision();
        DROP FUNCTION mrml_authority.clear_native_hold(uuid, text, text);
    """)
    for signature in _API:
        op.execute(f"DROP FUNCTION mrml_acquisition_api.{signature}")
    _replace_writer_fence(install=False)
    op.execute("""
        DROP FUNCTION mrml_authority.require_recovery_transaction(boolean);
        DROP FUNCTION mrml_authority.native_xact_status(xid8);
        DROP FUNCTION mrml_authority.require_original_native_hold(
            uuid, uuid, uuid, uuid, uuid, mrml_authority.native_evidence
        );
        DROP FUNCTION mrml_authority.native_hold_state(uuid);
        DROP FUNCTION mrml_authority.native_hold_has_history(jsonb);
        DROP FUNCTION mrml_authority.scoped_native_recovery(uuid);
        DROP TABLE mrml_authority.native_recovery_events,
            mrml_authority.native_recovery_holds;
    """)
