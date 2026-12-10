"""Isolate independently issued empirical OPEN authority from legacy approvals."""

from alembic import op

revision = "0023_empirical_open_approval"
down_revision = "0022_empirical_demo_policy"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(r"""
        CREATE TABLE mrml_authority.empirical_open_approvals (
            authorization_id uuid PRIMARY KEY,
            scope_id uuid NOT NULL UNIQUE,
            intent_id uuid NOT NULL UNIQUE,
            principal_id uuid NOT NULL,
            policy_id uuid NOT NULL,
            policy_digest text NOT NULL,
            policy_approved_at timestamptz NOT NULL,
            operator text NOT NULL,
            service_name name NOT NULL CHECK (service_name = 'mrml_admission_service'),
            purpose text GENERATED ALWAYS AS ('BOUNDED_DEMO_LIFECYCLE') STORED,
            evidence_lane text GENERATED ALWAYS AS ('connected-synthetic') STORED,
            canonical text NOT NULL,
            fingerprint text NOT NULL,
            wire_digest text NOT NULL CHECK (wire_digest ~ '^[0-9a-f]{64}$'),
            started_at timestamptz NOT NULL,
            issued_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            CHECK (fingerprint = mrml_authority.acquisition_digest(canonical)),
            CHECK (isfinite(started_at) AND isfinite(issued_at) AND isfinite(expires_at)
                AND policy_approved_at <= started_at AND started_at <= issued_at
                AND issued_at < expires_at
                AND expires_at - started_at < interval '120 seconds'),
            FOREIGN KEY (scope_id, intent_id)
                REFERENCES public.execution_intents(scope_id, id),
            FOREIGN KEY (scope_id, principal_id)
                REFERENCES mrml_authority.operator_principals(scope_id, principal_id),
            FOREIGN KEY (scope_id, policy_id, policy_digest, policy_approved_at)
                REFERENCES mrml_authority.mini_policy_approvals
                    (scope_id, policy_id, digest, approved_at)
        );

        CREATE TRIGGER empirical_open_approval_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.empirical_open_approvals
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE FUNCTION mrml_authority.refuse_empirical_legacy_approval()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            PERFORM mrml_authority.lock_account(NEW.scope_id);
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_open_approvals e
                WHERE e.intent_id = NEW.intent_id
                    OR e.authorization_id = NEW.authorization_id
            ) THEN
                RAISE EXCEPTION 'Empirical OPEN cannot enter the legacy approval lane'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION mrml_authority.refuse_empirical_legacy_approval()
            FROM PUBLIC;
        CREATE TRIGGER empirical_legacy_approval_guard BEFORE INSERT
        ON public.execution_approvals FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.refuse_empirical_legacy_approval();

        CREATE FUNCTION mrml_authority.empirical_open_wire(
            account text, direction text, reference text
        ) RETURNS text LANGUAGE sql IMMUTABLE STRICT
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT concat(
                '["IG","demo",', to_json(account)::text,
                ',"POST","https://demo-api.ig.com/gateway/deal/positions/otc",',
                '[["Accept","application/json"],["Content-Type","application/json"],',
                '["VERSION","2"]],"',
                encode(convert_to(concat(
                    '{"currencyCode":"USD","dealReference":', to_json(reference)::text,
                    ',"direction":', to_json(direction)::text,
                    ',"epic":"CS.D.EURUSD.CEEM.IP","expiry":"-","forceOpen"\:true,',
                    '"guaranteedStop"\:false,"orderType":"MARKET","stopDistance"\:100,',
                    '"timeInForce":"FILL_OR_KILL","trailingStop"\:false,"size"\:0.10}'
                ), 'UTF8'), 'hex'), '"]'
            )
        $$;
    """)
    op.execute(r"""
        CREATE FUNCTION public.mrml_present_empirical_open(
            target uuid, account text, issuer text
        ) RETURNS TABLE (
            scope_id uuid, authorization_id uuid, principal_id uuid, policy_id uuid,
            policy_digest text, approved_at timestamptz, canonical text,
            fingerprint text, wire_digest text
        ) LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT a.id, i.authorization_id::uuid, o.principal_id, p.policy_id,
                p.digest, p.approved_at, rendered.canonical, i.fingerprint,
                mrml_authority.acquisition_digest(
                    mrml_authority.empirical_open_wire(
                        a.account_id, i.request->>'side', i.request_reference
                    )
                )
            FROM public.execution_intents i
            JOIN public.execution_accounts a ON a.id = i.scope_id
            JOIN mrml_authority.acquisition_service_scope m ON m.scope_id = a.id
            JOIN mrml_authority.operator_principals o ON o.scope_id = a.id
            JOIN mrml_authority.mini_policy_approvals p ON p.scope_id = a.id
            CROSS JOIN LATERAL (
                SELECT concat(
                    '{"currency":"USD","expiry":"-","force_open"\:true,',
                    '"guaranteed_stop"\:false,"instrument":"CS.D.EURUSD.CEEM.IP",',
                    '"level"\:null,"limit_distance"\:null,"limit_level"\:null,',
                    '"operation":"OPEN","order_type":"MARKET","quantity":"0.1",',
                    '"request_reference":', to_json(i.request_reference)::text,
                    ',"side":', to_json(i.request->>'side')::text,
                    ',"stop_distance":"100","stop_distance_unit":"CONVENTIONAL_PIPS",',
                    '"stop_level"\:null,"target_deal_id"\:null,"time_in_force"\:null,"version"\:2}'
                ) AS canonical
            ) rendered
            WHERE session_user = 'mrml_issuer' AND i.id = target
                AND m.service_name = 'mrml_admission_service'
                AND a.provider = 'IG' AND a.environment = 'demo'
                AND a.account_id = account AND account ~ '^[A-Za-z0-9_-]+$'
                AND o.issuer_operator = issuer AND o.active
                AND p.profile = 'ig-demo-sek-eurusd-mini-rc1'
                AND p.retired_at IS NULL
                AND i.operation = 'OPEN' AND i.request->>'side' IN ('BUY', 'SELL')
                AND i.request_reference ~ '^[A-Za-z0-9_-]{1,30}$'
                AND i.quantity = 0.1 AND i.stop_distance = 100
                AND i.level IS NULL AND i.stop_level IS NULL
                AND i.limit_level IS NULL AND i.limit_distance IS NULL
                AND i.request::text IS JSON OBJECT WITH UNIQUE KEYS
                AND i.request::jsonb = rendered.canonical::jsonb
                AND i.fingerprint =
                    mrml_authority.acquisition_digest(rendered.canonical)
        $$;
    """)
    op.execute("""
        CREATE FUNCTION public.mrml_issue_empirical_open(
            target uuid, account text, issuer text, p_authorization uuid,
            principal uuid, policy uuid, expected_digest text, expected_wire text,
            started timestamptz, expiry timestamptz
        ) RETURNS timestamptz
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            found_scope uuid;
            binding record;
            issued timestamptz;
        BEGIN
            IF session_user <> 'mrml_issuer' THEN
                RAISE EXCEPTION 'Independent issuer required' USING ERRCODE = '42501';
            END IF;
            SELECT e.scope_id INTO STRICT found_scope
                FROM public.mrml_present_empirical_open(target, account, issuer) e;
            PERFORM mrml_authority.lock_account(found_scope);
            SELECT * INTO STRICT binding
                FROM public.mrml_present_empirical_open(target, account, issuer);
            issued := clock_timestamp();
            IF (binding.scope_id, binding.authorization_id, binding.principal_id,
                binding.policy_id, binding.policy_digest, binding.wire_digest)
                IS DISTINCT FROM
                (found_scope, p_authorization, principal, policy, expected_digest,
                 expected_wire)
                OR NOT coalesce(binding.approved_at <= started AND started <= issued
                    AND issued < expiry AND expiry - started < interval '120 seconds',
                    false)
                OR EXISTS (
                    SELECT FROM public.execution_approvals
                    WHERE authorization_id = p_authorization OR intent_id = target
                )
            THEN
                RAISE EXCEPTION 'Exact empirical OPEN approval refused'
                    USING ERRCODE = '22023';
            END IF;
            INSERT INTO mrml_authority.empirical_open_approvals (
                authorization_id, scope_id, intent_id, principal_id, policy_id,
                policy_digest, policy_approved_at, operator, service_name, canonical,
                fingerprint, wire_digest, started_at, issued_at, expires_at
            ) VALUES (
                p_authorization, found_scope, target, principal, policy,
                expected_digest,
                binding.approved_at, issuer, 'mrml_admission_service',
                binding.canonical,
                binding.fingerprint, expected_wire, started, issued, expiry
            );
            RETURN issued;
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.read_empirical_open(
            target uuid, principal uuid
        ) RETURNS TABLE (
            scope_id uuid, account_id text, authorization_id uuid, canonical text,
            fingerprint text, wire_digest text, policy_digest text, policy_bytes text,
            issued_at timestamptz, expires_at timestamptz, policy_id uuid,
            policy_approved_at timestamptz
        ) LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT e.scope_id, a.account_id, e.authorization_id, e.canonical,
                e.fingerprint, e.wire_digest, e.policy_digest, d.canonical,
                e.issued_at, e.expires_at, e.policy_id, e.policy_approved_at
            FROM mrml_authority.empirical_open_approvals e
            JOIN public.execution_accounts a ON a.id = e.scope_id
            JOIN mrml_authority.acquisition_service_scope m
                ON (m.scope_id, m.service_name) = (e.scope_id, e.service_name)
            JOIN mrml_authority.operator_principals o
                ON (o.scope_id, o.principal_id) = (e.scope_id, e.principal_id)
            JOIN mrml_authority.mini_policy_approvals p
                ON (p.scope_id, p.policy_id, p.digest, p.approved_at)
                = (e.scope_id, e.policy_id, e.policy_digest, e.policy_approved_at)
            JOIN mrml_authority.mini_policy_definitions d ON d.id = e.policy_id
            WHERE session_user = 'mrml_admission_service'
                AND NOT pg_is_in_recovery()
                AND e.intent_id = target AND e.principal_id = principal
                AND o.active AND o.issuer_operator = e.operator
                AND p.profile = 'ig-demo-sek-eurusd-mini-rc1'
                AND p.retired_at IS NULL
                AND e.issued_at <= statement_timestamp()
                AND statement_timestamp() < e.expires_at
                AND NOT EXISTS (
                    SELECT FROM mrml_authority.native_recovery_holds h
                    WHERE h.scope_id = e.scope_id
                        AND mrml_authority.native_hold_state(h.id) <> 'cleared'
                )
        $$;

        REVOKE ALL ON mrml_authority.empirical_open_approvals FROM PUBLIC;
        REVOKE ALL ON FUNCTION mrml_authority.empirical_open_wire(text, text, text),
            public.mrml_present_empirical_open(uuid, text, text),
            public.mrml_issue_empirical_open(uuid, text, text, uuid, uuid, uuid, text,
                text, timestamptz, timestamptz),
            mrml_acquisition_api.read_empirical_open(uuid, uuid) FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        LOCK TABLE mrml_authority.empirical_open_approvals IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.empirical_open_approvals) THEN
                RAISE EXCEPTION 'Cannot discard empirical OPEN approval history';
            END IF;
        END $$;
        DROP FUNCTION mrml_acquisition_api.read_empirical_open(uuid, uuid),
            public.mrml_issue_empirical_open(uuid, text, text, uuid, uuid, uuid, text,
                text, timestamptz, timestamptz),
            public.mrml_present_empirical_open(uuid, text, text),
            mrml_authority.empirical_open_wire(text, text, text);
        DROP TRIGGER empirical_legacy_approval_guard ON public.execution_approvals;
        DROP FUNCTION mrml_authority.refuse_empirical_legacy_approval();
        DROP TABLE mrml_authority.empirical_open_approvals;
    """)
