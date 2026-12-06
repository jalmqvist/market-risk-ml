"""Bind protected v2 action approvals to independently approved Mini policies."""

from alembic import context, op

revision = "0016_approval_policy"
down_revision = "0015_native_evidence"
branch_labels = None
depends_on = None

_APIS = (
    "mrml_present_approval_policy(text,text)",
    "mrml_issue_approval_v2(uuid,uuid,text,text,text,text,timestamptz,uuid,uuid,text)",
    "mrml_read_approval_v2(uuid,text,text)",
)


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE TABLE mrml_authority.mini_policy_definitions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            scope_id uuid NOT NULL REFERENCES public.execution_accounts(id),
            profile text NOT NULL DEFAULT 'ig-demo-sek-eurusd-mini-open-v2'
                CHECK (profile = 'ig-demo-sek-eurusd-mini-open-v2'),
            assessment_contract text NOT NULL DEFAULT 'mini-diagnostic-risk-v1'
                CHECK (assessment_contract = 'mini-diagnostic-risk-v1'),
            encoding text NOT NULL DEFAULT 'mini-diagnostic-policy-v1'
                CHECK (encoding = 'mini-diagnostic-policy-v1'),
            canonical text NOT NULL CHECK (
                octet_length(canonical) <= 4000000
                AND canonical IS JSON ARRAY WITH UNIQUE KEYS
                AND (canonical::jsonb->>0) IS NOT DISTINCT FROM encoding
                AND jsonb_array_length(canonical::jsonb) = 2
                AND mrml_authority.acquisition_keys(canonical::jsonb->1, ARRAY[
                    'policy_id', 'max_gross_eur', 'max_margin_sek',
                    'max_stressed_stop_sek', 'max_spread_points', 'price_stress_points',
                    'fx_stress_fraction', 'reserve_sek', 'balance_tolerance_sek',
                    'max_quote_age', 'max_receipt_age', 'max_fx_receipt_age',
                    'max_acquisition_span', 'max_clock_error'
                ])
            ),
            digest text GENERATED ALWAYS AS
                (mrml_authority.acquisition_digest(canonical)) STORED,
            published_at timestamptz NOT NULL DEFAULT clock_timestamp()
                CHECK (isfinite(published_at)),
            UNIQUE (scope_id, profile, digest),
            UNIQUE (scope_id, profile, id, digest)
        );

        CREATE TABLE mrml_authority.mini_policy_approvals (
            policy_id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            profile text NOT NULL,
            digest text NOT NULL,
            approved_by name NOT NULL,
            approved_at timestamptz NOT NULL CHECK (isfinite(approved_at)),
            retired_by name,
            retired_at timestamptz,
            CHECK ((retired_at IS NULL AND retired_by IS NULL)
                OR (retired_by IS NOT NULL AND retired_at >= approved_at
                    AND retired_at IS NOT NULL AND isfinite(retired_at))),
            FOREIGN KEY (scope_id, profile, policy_id, digest)
                REFERENCES mrml_authority.mini_policy_definitions
                    (scope_id, profile, id, digest),
            UNIQUE (scope_id, policy_id, digest, approved_at)
        );
        CREATE UNIQUE INDEX uq_applicable_mini_policy
            ON mrml_authority.mini_policy_approvals (scope_id, profile)
            WHERE retired_at IS NULL;

        CREATE FUNCTION mrml_authority.mini_policy_lifecycle() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT FROM pg_database d
                JOIN pg_roles r ON r.oid = d.datdba
                WHERE d.datname = current_database() AND r.rolname = session_user
            ) THEN
                RAISE EXCEPTION 'Policy administration requires the database owner'
                    USING ERRCODE = '42501';
            END IF;
            PERFORM mrml_authority.lock_account(NEW.scope_id);
            IF TG_TABLE_NAME = 'mini_policy_definitions' THEN
                IF NOT EXISTS (
                    SELECT FROM public.execution_accounts
                    WHERE id = NEW.scope_id AND provider = 'IG' AND environment = 'demo'
                ) THEN
                    RAISE EXCEPTION 'Mini policy scope refused' USING ERRCODE = '23514';
                END IF;
                NEW.published_at := clock_timestamp();
            ELSIF TG_OP = 'INSERT' THEN
                IF NEW.retired_at IS NOT NULL OR NEW.retired_by IS NOT NULL THEN
                    RAISE EXCEPTION 'New policy approval must be applicable'
                        USING ERRCODE = '23514';
                END IF;
                NEW.approved_by := session_user;
                NEW.approved_at := clock_timestamp();
                IF NOT EXISTS (
                    SELECT FROM mrml_authority.mini_policy_definitions d
                    WHERE (d.scope_id, d.profile, d.id, d.digest) =
                        (NEW.scope_id, NEW.profile, NEW.policy_id, NEW.digest)
                        AND d.published_at <= NEW.approved_at
                ) THEN
                    RAISE EXCEPTION 'Exact policy must already be published'
                        USING ERRCODE = '23514';
                END IF;
            ELSE
                IF OLD.retired_at IS NOT NULL OR NEW.retired_at IS NULL OR
                    (OLD.scope_id, OLD.profile, OLD.policy_id, OLD.digest,
                        OLD.approved_by, OLD.approved_at)
                    IS DISTINCT FROM
                    (NEW.scope_id, NEW.profile, NEW.policy_id, NEW.digest,
                        NEW.approved_by, NEW.approved_at)
                THEN
                    RAISE EXCEPTION 'Policy approval permits permanent retirement only'
                        USING ERRCODE = '23514';
                END IF;
                NEW.retired_by := session_user;
                NEW.retired_at := clock_timestamp();
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER mini_policy_publish BEFORE INSERT
        ON mrml_authority.mini_policy_definitions
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.mini_policy_lifecycle();
        CREATE TRIGGER execution_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.mini_policy_definitions
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE TRIGGER mini_policy_approval BEFORE INSERT OR UPDATE
        ON mrml_authority.mini_policy_approvals
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.mini_policy_lifecycle();
        CREATE TRIGGER execution_immutable BEFORE DELETE OR TRUNCATE
        ON mrml_authority.mini_policy_approvals
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE TABLE mrml_authority.approval_mini_policies (
            authorization_id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            principal_id uuid NOT NULL,
            policy_id uuid NOT NULL,
            digest text NOT NULL,
            policy_approved_at timestamptz NOT NULL,
            confirmation_started_at timestamptz NOT NULL CHECK (
                isfinite(confirmation_started_at)
            ),
            issued_at timestamptz NOT NULL CHECK (isfinite(issued_at)),
            expires_at timestamptz NOT NULL CHECK (isfinite(expires_at)),
            CHECK (policy_approved_at <= confirmation_started_at
                AND issued_at >= confirmation_started_at
                AND issued_at < confirmation_started_at + interval '60 seconds'
                AND expires_at = confirmation_started_at + interval '5 minutes'),
            FOREIGN KEY (scope_id, authorization_id, issued_at, expires_at)
                REFERENCES public.execution_approvals
                    (scope_id, authorization_id, issued_at, expires_at)
                DEFERRABLE INITIALLY DEFERRED,
            FOREIGN KEY (scope_id, authorization_id, principal_id)
                REFERENCES mrml_authority.approval_principals
                    (scope_id, authorization_id, principal_id)
                DEFERRABLE INITIALLY DEFERRED,
            FOREIGN KEY (scope_id, policy_id, digest, policy_approved_at)
                REFERENCES mrml_authority.mini_policy_approvals
                    (scope_id, policy_id, digest, approved_at)
        );
        CREATE TRIGGER execution_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.approval_mini_policies
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE FUNCTION mrml_authority.check_approval_mini_policy() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            -- Both the committed intent and the approval payload determine which
            -- path applies. The legacy function cannot issue for a v2 intent.
            IF EXISTS (
                SELECT FROM public.execution_intents i
                WHERE (i.scope_id, i.id) = (NEW.scope_id, NEW.intent_id)
                    AND (i.request::jsonb->'version' = '2'::jsonb
                        OR i.request->>'version' = '2')
            ) OR (CASE WHEN NEW.canonical_request IS JSON OBJECT
                THEN NEW.canonical_request::json->>'version' = '2'
                ELSE false END) THEN
                IF session_user <> 'mrml_issuer' OR NOT EXISTS (
                    SELECT FROM mrml_authority.approval_mini_policies b
                    WHERE (b.scope_id, b.authorization_id, b.issued_at, b.expires_at)
                        = (NEW.scope_id, NEW.authorization_id,
                            NEW.issued_at, NEW.expires_at)
                ) THEN
                    RAISE EXCEPTION 'Protected v2 issuance provenance required'
                        USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER check_approval_mini_policy BEFORE INSERT
        ON public.execution_approvals
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.check_approval_mini_policy();

        CREATE FUNCTION mrml_authority.guard_mini_policy_binding() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF session_user <> 'mrml_issuer' OR EXISTS (
                SELECT FROM public.execution_approvals
                WHERE authorization_id = NEW.authorization_id
            ) THEN
                RAISE EXCEPTION 'A policy binding requires new protected issuance'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER guard_mini_policy_binding BEFORE INSERT
        ON mrml_authority.approval_mini_policies
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.guard_mini_policy_binding();

        CREATE FUNCTION public.mrml_present_approval_policy(
            p_account text, p_operator text
        )
        RETURNS TABLE (
            scope_id uuid, principal_id uuid, policy_id uuid,
            policy_digest text, canonical text, approved_at timestamptz
        )
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT a.id, o.principal_id, p.policy_id, p.digest,
                d.canonical, p.approved_at
            FROM public.execution_accounts a
            JOIN mrml_authority.operator_principals o ON o.scope_id = a.id
            JOIN mrml_authority.mini_policy_approvals p ON p.scope_id = a.id
            JOIN mrml_authority.mini_policy_definitions d ON d.id = p.policy_id
            WHERE session_user = 'mrml_issuer' AND a.provider = 'IG'
                AND a.environment = 'demo' AND a.account_id = p_account
                AND o.issuer_operator = p_operator AND o.active
                AND p.profile = 'ig-demo-sek-eurusd-mini-open-v2'
                AND p.retired_at IS NULL
        $$;

        CREATE FUNCTION public.mrml_read_approval_v2(
            p_authorization uuid, p_account text, p_operator text
        ) RETURNS TABLE (
            scope_id uuid, principal_id uuid, policy_id uuid, policy_digest text,
            confirmation_started_at timestamptz, issued_at timestamptz,
            expires_at timestamptz
        )
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT b.scope_id, b.principal_id, b.policy_id, b.digest,
                b.confirmation_started_at, b.issued_at, b.expires_at
            FROM mrml_authority.approval_mini_policies b
            JOIN public.execution_approvals a USING (scope_id, authorization_id)
            JOIN public.execution_accounts s ON s.id = b.scope_id
            JOIN public.execution_intents i
                ON (i.scope_id, i.id) = (a.scope_id, a.intent_id)
            JOIN mrml_authority.approval_principals p
                ON (p.scope_id, p.authorization_id, p.principal_id)
                    = (b.scope_id, b.authorization_id, b.principal_id)
            JOIN mrml_authority.operator_principals o
                ON (o.scope_id, o.principal_id) = (b.scope_id, b.principal_id)
            JOIN mrml_authority.mini_policy_approvals policy
                ON (policy.scope_id, policy.policy_id, policy.digest,
                    policy.approved_at)
                    = (b.scope_id, b.policy_id, b.digest, b.policy_approved_at)
            WHERE session_user = 'mrml_issuer' AND s.provider = 'IG'
                AND s.environment = 'demo' AND s.account_id = p_account
                AND a.account_id = p_account AND a.operator = p_operator
                AND o.issuer_operator = p_operator
                AND a.authorization_id = p_authorization
                AND i.authorization_id = a.authorization_id::text
                AND i.operation = 'OPEN' AND a.operation = i.operation
                AND i.request->>'version' = '2'
                AND i.fingerprint = a.fingerprint
                AND i.request::jsonb = a.canonical_request::jsonb
                AND a.fingerprint =
                    mrml_authority.acquisition_digest(a.canonical_request)
                AND (a.issued_at, a.expires_at) = (b.issued_at, b.expires_at)
                AND (p.issued_at, p.expires_at) = (b.issued_at, b.expires_at)
        $$;
    """)
    op.execute(r"""
        CREATE FUNCTION public.mrml_issue_approval_v2(
            p_intent uuid, p_authorization uuid, p_account text, p_canonical text,
            p_fingerprint text, p_operator text, p_started timestamptz,
            p_principal uuid, p_policy uuid, p_digest text
        ) RETURNS timestamptz
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            bound_scope uuid;
            applicable record;
            issued timestamptz;
            expires timestamptz;
        BEGIN
            IF session_user <> 'mrml_issuer' THEN
                RAISE EXCEPTION 'Issuer login required' USING ERRCODE = '42501';
            END IF;
            SELECT i.scope_id INTO bound_scope
            FROM public.execution_intents i
            JOIN public.execution_accounts a ON a.id = i.scope_id
            WHERE i.id = p_intent AND a.provider = 'IG' AND a.environment = 'demo'
                AND a.account_id = p_account
                AND i.authorization_id = p_authorization::text
                AND i.operation = 'OPEN'
                AND i.request::text IS JSON OBJECT WITH UNIQUE KEYS
                AND i.request::jsonb = p_canonical::jsonb
                AND i.fingerprint = p_fingerprint
                AND i.fingerprint = mrml_authority.acquisition_digest(p_canonical)
                AND i.request->>'side' IN ('BUY', 'SELL')
                AND (i.request_reference IS NULL
                    OR i.request_reference ~ '^[A-Za-z0-9_-]{1,30}$')
                AND i.quantity = 0.1 AND i.stop_distance = 100
                AND i.level IS NULL AND i.stop_level IS NULL
                AND i.limit_level IS NULL AND i.limit_distance IS NULL
                -- Every dynamic token is drawn from an ASCII allowlist. Check
                -- exact canonical bytes and deny unknown terms, including nulls.
                AND p_canonical = concat(
                    '{"currency":"USD","expiry":"-","force_open"\:true,',
                    '"guaranteed_stop"\:false,"instrument":"CS.D.EURUSD.CEEM.IP",',
                    '"level"\:null,"limit_distance"\:null,"limit_level"\:null,',
                    '"operation":"OPEN","order_type":"MARKET","quantity":"0.1",',
                    '"request_reference":',
                    coalesce(to_json(i.request_reference)::text, 'null'),
                    ',"side":', to_json(i.request->>'side')::text,
                    ',"stop_distance":"100","stop_distance_unit":"CONVENTIONAL_PIPS",',
                    '"stop_level"\:null,"target_deal_id"\:null,"time_in_force"\:null,"version"\:2}'
                );
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Restricted v2 approval binding refused'
                    USING ERRCODE = '22023';
            END IF;

            PERFORM mrml_authority.lock_account(bound_scope);
            PERFORM pg_advisory_xact_lock(hashtextextended(p_intent::text, 51831));

            SELECT * INTO STRICT applicable
                FROM public.mrml_present_approval_policy(p_account, p_operator);
            IF (applicable.scope_id, applicable.principal_id, applicable.policy_id,
                applicable.policy_digest) IS DISTINCT FROM
                (bound_scope, p_principal, p_policy, p_digest)
            THEN
                RAISE EXCEPTION 'Operator principal or policy changed'
                    USING ERRCODE = '22023';
            END IF;

            IF p_started IS NULL OR NOT isfinite(p_started)
                OR applicable.approved_at > p_started THEN
                RAISE EXCEPTION 'Policy must be approved before confirmation starts'
                    USING ERRCODE = '22023';
            END IF;
            issued := clock_timestamp();
            IF issued < p_started
                OR issued >= p_started + interval '60 seconds' THEN
                RAISE EXCEPTION 'Confirmation expired' USING ERRCODE = '22023';
            END IF;
            expires := p_started + interval '5 minutes';
            IF EXISTS (
                SELECT FROM public.execution_approvals
                WHERE authorization_id = p_authorization OR intent_id = p_intent
            ) THEN
                SELECT a.issued_at INTO STRICT issued
                FROM public.execution_approvals a
                JOIN public.mrml_read_approval_v2(
                    p_authorization, p_account, p_operator
                ) b
                    USING (scope_id)
                WHERE a.authorization_id = p_authorization AND a.intent_id = p_intent
                    AND a.canonical_request = p_canonical
                    AND a.fingerprint = p_fingerprint
                    AND (b.principal_id, b.policy_id, b.policy_digest,
                        b.confirmation_started_at, b.expires_at)
                        = (p_principal, p_policy, p_digest, p_started, expires);
                RETURN issued;
            END IF;

            INSERT INTO mrml_authority.approval_mini_policies (
                authorization_id, scope_id, principal_id, policy_id, digest,
                policy_approved_at, confirmation_started_at, issued_at, expires_at
            ) VALUES (
                p_authorization, bound_scope, p_principal, p_policy, p_digest,
                applicable.approved_at, p_started, issued, expires
            );
            INSERT INTO public.execution_approvals (
                authorization_id, intent_id, scope_id, account_id, operation,
                canonical_request, fingerprint, operator, confirmation,
                issued_at, expires_at
            ) VALUES (
                p_authorization, p_intent, bound_scope, p_account, 'OPEN',
                p_canonical, p_fingerprint, p_operator, 'CONFIRMED', issued, expires
            );
            RETURN issued;
        END;
        $$;

        REVOKE ALL ON mrml_authority.mini_policy_definitions,
            mrml_authority.mini_policy_approvals,
            mrml_authority.approval_mini_policies FROM PUBLIC;
        REVOKE ALL ON FUNCTION mrml_authority.mini_policy_lifecycle(),
            mrml_authority.check_approval_mini_policy(),
            mrml_authority.guard_mini_policy_binding() FROM PUBLIC;
    """)
    for api in _APIS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{api} FROM PUBLIC")


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    if context.is_offline_mode():
        raise RuntimeError("Approval policy downgrade requires an online history check")
    op.execute("""
        LOCK TABLE public.execution_approvals, mrml_authority.approval_mini_policies,
            mrml_authority.mini_policy_approvals, mrml_authority.mini_policy_definitions
            IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.mini_policy_definitions)
                OR EXISTS (SELECT FROM mrml_authority.mini_policy_approvals)
                OR EXISTS (SELECT FROM mrml_authority.approval_mini_policies)
                OR EXISTS (
                    SELECT FROM public.execution_approvals
                    WHERE canonical_request::jsonb->>'version' = '2'
                )
            THEN
                RAISE EXCEPTION 'Cannot downgrade with approval policy history';
            END IF;
        END $$;
        DROP TRIGGER check_approval_mini_policy ON public.execution_approvals;
        DROP FUNCTION mrml_authority.check_approval_mini_policy();
        DROP TABLE mrml_authority.approval_mini_policies,
            mrml_authority.mini_policy_approvals,
            mrml_authority.mini_policy_definitions;
        DROP FUNCTION mrml_authority.mini_policy_lifecycle();
        DROP FUNCTION mrml_authority.guard_mini_policy_binding();
    """)
    for api in reversed(_APIS):
        op.execute(f"DROP FUNCTION public.{api}")
