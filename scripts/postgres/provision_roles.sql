-- Run explicitly as the bootstrap/migration owner on the dedicated MRML
-- database after upgrading to the reviewed Alembic revision. See the runbook.
BEGIN;
SET LOCAL search_path = pg_catalog, public;

DO $$
DECLARE
    role_name name;
    role_row pg_roles%ROWTYPE;
    column_grant record;
    approval_schema boolean;
    authority_schema boolean;
    acquisition_api boolean;
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_database WHERE datname = current_database()
            AND datdba = (SELECT oid FROM pg_roles WHERE rolname = current_user)
    ) OR NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        RAISE EXCEPTION 'Connect as the MRML database-owning administrator';
    END IF;
    acquisition_api := EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0012_protected_acquisition', '0013_account_integrity', '0014_admission_principals', '0015_native_evidence', '0016_approval_policy', '0017_native_admission', '0018_native_authority', '0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    );
    acquisition_api := acquisition_api OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    );
    IF acquisition_api AND NOT EXISTS (
        SELECT FROM pg_namespace
        WHERE nspname = 'mrml_acquisition_api'
            AND nspowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)
    ) THEN
        RAISE EXCEPTION 'Expected the administrator-owned acquisition API schema';
    END IF;
    authority_schema := EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0011_atomic_admission_foundation', '0012_protected_acquisition', '0013_account_integrity', '0014_admission_principals', '0015_native_evidence', '0016_approval_policy', '0017_native_admission', '0018_native_authority', '0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    );
    authority_schema := authority_schema OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    );
    IF authority_schema AND NOT EXISTS (
        SELECT FROM pg_namespace
        WHERE nspname = 'mrml_authority'
            AND nspowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)
    ) THEN
        RAISE EXCEPTION 'Expected the administrator-owned admission schema';
    END IF;
    IF EXISTS (
        SELECT FROM pg_namespace
        WHERE nspname NOT IN ('public', 'information_schema')
            AND nspname !~ '^pg_'
            AND NOT (authority_schema AND nspname = 'mrml_authority')
            AND NOT (acquisition_api AND nspname = 'mrml_acquisition_api')
    ) THEN
        RAISE EXCEPTION 'Unexpected schema in dedicated MRML database';
    END IF;
    approval_schema := EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0009_exact_action_approvals', '0010_execution_reservations', '0011_atomic_admission_foundation', '0012_protected_acquisition', '0013_account_integrity', '0014_admission_principals', '0015_native_evidence', '0016_approval_policy', '0017_native_admission', '0018_native_authority', '0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    );
    approval_schema := approval_schema OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    );
    IF (SELECT count(*) FROM public.alembic_version) <> 1
        OR (NOT approval_schema AND NOT EXISTS (
            SELECT FROM public.alembic_version
            WHERE version_num = '0008_successive_claims'
        )) THEN
        RAISE EXCEPTION 'Privilege inventory requires reviewed Alembic revision 0008 through 0019';
    END IF;

    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_runtime') THEN
        CREATE ROLE mrml_runtime LOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_issuer') THEN
        CREATE ROLE mrml_issuer NOLOGIN;
    END IF;

    IF authority_schema THEN
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_admission_service') THEN
            CREATE ROLE mrml_admission_service NOLOGIN;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_admission_owner') THEN
            CREATE ROLE mrml_admission_owner NOLOGIN;
        END IF;
    END IF;
    IF EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN (
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override'
        )
    ) AND NOT EXISTS (
        SELECT FROM pg_roles WHERE rolname = 'mrml_reconciliation_service'
    ) THEN
        CREATE ROLE mrml_reconciliation_service NOLOGIN;
    END IF;

    FOR role_name IN SELECT rolname FROM pg_roles WHERE rolname IN (
        'mrml_runtime', 'mrml_issuer', 'mrml_admission_service',
        'mrml_admission_owner', 'mrml_reconciliation_service'
    ) LOOP
        SELECT * INTO STRICT role_row FROM pg_roles WHERE rolname = role_name;
        IF role_row.rolsuper OR role_row.rolcreatedb OR role_row.rolcreaterole
            OR role_row.rolreplication OR role_row.rolbypassrls
            OR (role_name = 'mrml_runtime' AND NOT role_row.rolcanlogin)
            OR (role_name = 'mrml_issuer' AND role_row.rolcanlogin AND NOT approval_schema)
            OR (role_name IN ('mrml_admission_service', 'mrml_admission_owner')
                AND role_row.rolcanlogin)
            OR (role_name = 'mrml_reconciliation_service' AND role_row.rolcanlogin)
            OR EXISTS (
                SELECT FROM pg_auth_members
                WHERE member = role_row.oid OR roleid = role_row.oid
            ) OR EXISTS (
                SELECT FROM pg_shdepend
                WHERE refclassid = 'pg_authid'::regclass
                    AND refobjid = role_row.oid AND deptype = 'o'
                    AND NOT (
                        acquisition_api AND role_name = 'mrml_admission_owner'
                        AND dbid = (SELECT oid FROM pg_database
                            WHERE datname = current_database())
                        AND classid = 'pg_proc'::regclass
                        AND coalesce(objid IN (
                            to_regprocedure('mrml_acquisition_api.resolve_intent(uuid)'),
                            to_regprocedure('mrml_acquisition_api.record_capture(uuid,uuid,uuid,uuid,uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.resolve_native_intent(uuid,uuid)'),
                            to_regprocedure('mrml_acquisition_api.record_native_capture(uuid,uuid,uuid,text,text)'),
                            to_regprocedure('mrml_acquisition_api.native_open_inputs(uuid,uuid)'),
                            to_regprocedure('mrml_acquisition_api.write_native_open(uuid,uuid,uuid,uuid,uuid,uuid,text,uuid,uuid,timestamptz,timestamptz,timestamptz,text)'),
                            to_regprocedure('mrml_acquisition_api.read_native_open(uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.establish_native_hold(jsonb,xid8,integer)'),
                            to_regprocedure('mrml_acquisition_api.inspect_native_hold(uuid,uuid)'),
                            to_regprocedure('mrml_acquisition_api.recover_native_hold(uuid,uuid,jsonb,text)'),
                            to_regprocedure('mrml_acquisition_api.establish_empirical_hold(uuid,uuid,uuid,uuid,xid8,integer,jsonb)'),
                            to_regprocedure('mrml_acquisition_api.write_empirical_open(uuid,text,timestamptz)'),
                            to_regprocedure('mrml_acquisition_api.inspect_empirical_hold(uuid,uuid,jsonb)'),
                            to_regprocedure('mrml_acquisition_api.empirical_dispatch_phase(jsonb,text,jsonb)'),
                            to_regprocedure('mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.read_empirical_reconciliation_source(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.empirical_native_successor_predicate(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.record_empirical_reconciliation_observation(uuid,uuid,text,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.reserve_empirical_reconciliation_read(uuid,uuid,text,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.empirical_reconciliation_scope_allowed(uuid)'),
                            to_regprocedure('mrml_acquisition_api.lock_empirical_reconciliation_scope(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.empirical_reconciliation_context(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.record_empirical_open_reconciliation(uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,timestamptz,timestamptz,jsonb,jsonb)'),
                            to_regprocedure('mrml_acquisition_api.read_empirical_open_reconciliation(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.record_empirical_open_attribution(uuid,uuid,text,text,text)'),
                            to_regprocedure('mrml_authority.bind_empirical_reconciliation_inputs()'),
                            to_regprocedure('mrml_authority.bind_empirical_open_reconciliation_result()'),
                            to_regprocedure('mrml_acquisition_api.finalize_empirical_open(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.finalize_empirical_non_execution(uuid,uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.read_empirical_open_finalization(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.lock_empirical_open_finalization_scope(uuid,uuid,text)'),
                            to_regprocedure('mrml_authority.empirical_open_gate_replay(uuid,uuid)'),
                            to_regprocedure('mrml_authority.empirical_projection_json(jsonb)'),
                            to_regprocedure('mrml_authority.empirical_projection_timestamp(timestamptz)'),
                            to_regprocedure('mrml_authority.empirical_observation_digest(uuid,uuid,uuid,text,text,text,timestamptz,timestamptz,timestamptz,text,text,integer,integer,jsonb)'),
                            to_regprocedure('mrml_authority.bind_empirical_native_projection()'),
                            to_regprocedure('mrml_authority.empirical_account_read_count(uuid,timestamptz)'),
                            to_regprocedure('mrml_acquisition_api.reserve_empirical_close_capture(uuid,uuid,uuid)'),
                            to_regprocedure('mrml_authority.empirical_close_predecessor(uuid)'),
                            to_regprocedure('mrml_authority.empirical_close_gate(uuid,jsonb,uuid)'),
                            to_regprocedure('public.mrml_present_empirical_close(uuid,text,text)'),
                            to_regprocedure('public.mrml_issue_empirical_close(uuid,text,text,uuid,uuid,uuid,text,text,timestamptz,timestamptz)'),
                            to_regprocedure('mrml_acquisition_api.read_empirical_close_predecessor(uuid,uuid)'),
                            to_regprocedure('mrml_acquisition_api.archive_empirical_open_marker(uuid,uuid,jsonb,jsonb)'),
                            to_regprocedure('mrml_authority.empirical_close_source(uuid,uuid,text)'),
                            to_regprocedure('mrml_authority.empirical_close_evidence(jsonb,text)'),
                            to_regprocedure('mrml_authority.project_empirical_close_observation(uuid,uuid,uuid,text,jsonb,uuid,text,jsonb)'),
                            to_regprocedure('mrml_authority.empirical_close_gate_replay(uuid,uuid)'),
                            to_regprocedure('mrml_acquisition_api.read_empirical_close_finalization(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.finalize_empirical_close(uuid,uuid,text)'),
                            to_regprocedure('mrml_acquisition_api.empirical_dispatch_lane(uuid,uuid)'),
                            to_regprocedure('public.mrml_check_broker_assessment_manifest()')
                        ), false)
                    )
            ) THEN
            RAISE EXCEPTION 'Unsafe existing role: %', role_name;
        END IF;
        IF role_name IN ('mrml_admission_service', 'mrml_admission_owner',
            'mrml_reconciliation_service') THEN
            EXECUTE format('REVOKE ALL ON DATABASE %I FROM %I', current_database(), role_name);
            EXECUTE format('REVOKE ALL ON SCHEMA public FROM %I', role_name);
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', role_name);
            EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %I', role_name);
            EXECUTE format('REVOKE ALL ON ALL ROUTINES IN SCHEMA public FROM %I', role_name);
        END IF;
    END LOOP;
    IF authority_schema THEN
        REVOKE ALL ON SCHEMA mrml_authority
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_admission_owner;
        REVOKE ALL ON ALL TABLES IN SCHEMA mrml_authority
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_admission_owner;
        REVOKE ALL ON ALL ROUTINES IN SCHEMA mrml_authority
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_admission_owner;
        REVOKE ALL ON ALL SEQUENCES IN SCHEMA mrml_authority
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_admission_owner;
    END IF;

    -- Table-level REVOKE does not clear direct grants on individual columns.
    FOR column_grant IN
        SELECT DISTINCT n.nspname, c.relname, a.attname,
            CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(r.rolname) END AS grantee
        FROM pg_attribute AS a
        JOIN pg_class AS c ON c.oid = a.attrelid
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        CROSS JOIN LATERAL aclexplode(a.attacl) AS acl
        LEFT JOIN pg_roles AS r ON r.oid = acl.grantee
        WHERE n.nspname IN ('public', 'mrml_authority', 'mrml_acquisition_api')
            AND NOT a.attisdropped
            AND (acl.grantee = 0
                OR r.rolname IN ('mrml_admission_service', 'mrml_admission_owner',
                    'mrml_runtime', 'mrml_issuer'))
    LOOP
        EXECUTE format('REVOKE ALL (%I) ON TABLE %I.%I FROM %s CASCADE',
            column_grant.attname, column_grant.nspname,
            column_grant.relname, column_grant.grantee);
    END LOOP;

    EXECUTE format(
        'REVOKE ALL ON DATABASE %I FROM PUBLIC, mrml_runtime, mrml_issuer',
        current_database()
    );
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO mrml_runtime', current_database());
    IF approval_schema THEN
        EXECUTE format('GRANT CONNECT ON DATABASE %I TO mrml_issuer', current_database());
    END IF;
END
$$;

-- Reset privileges in this dedicated schema before applying the allowlist.
-- Keep the administrator's ownership and existing data intact.
REVOKE ALL ON SCHEMA public FROM PUBLIC, mrml_runtime, mrml_issuer;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, mrml_runtime, mrml_issuer;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, mrml_runtime, mrml_issuer;
REVOKE ALL ON ALL ROUTINES IN SCHEMA public FROM PUBLIC, mrml_runtime, mrml_issuer;

GRANT USAGE ON SCHEMA public TO mrml_runtime, mrml_issuer;
GRANT SELECT, INSERT ON
    public.runs, public.signals, public.risk_decisions, public.orders,
    public.fills, public.config_snapshots,
    public.market_data_products, public.market_data_mappings,
    public.market_data_retrievals, public.market_data_observations,
    public.market_data_timestamp_policies, public.market_data_h1_interpretations,
    public.market_data_ig_ingestion_attempts,
    public.execution_accounts, public.execution_intents, public.execution_evidence,
    public.broker_observations, public.broker_assessments,
    public.broker_assessment_inputs, public.broker_gate_transitions
TO mrml_runtime;
GRANT SELECT ON public.execution_claims TO mrml_runtime;
GRANT UPDATE (status, summary) ON public.runs TO mrml_runtime;
GRANT UPDATE (status, payload) ON public.orders TO mrml_runtime;
GRANT UPDATE (state, received_at, committed_at, retrieval_id, staged_response,
    outcome, failure, retry_after) ON public.market_data_ig_ingestion_attempts
TO mrml_runtime;
-- PostgreSQL requires UPDATE on at least one column for SELECT FOR UPDATE.
-- The execution_immutable trigger rejects actual updates to this table.
GRANT UPDATE (id) ON public.execution_accounts TO mrml_runtime;
GRANT USAGE ON SEQUENCE public.market_data_products_id_seq,
    public.market_data_mappings_id_seq, public.market_data_timestamp_policies_id_seq
TO mrml_runtime;

-- Exact intent rendering uses read-only access. The default login remains disabled.
GRANT SELECT ON public.execution_accounts, public.execution_intents TO mrml_issuer;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0009_exact_action_approvals', '0010_execution_reservations', '0011_atomic_admission_foundation', '0012_protected_acquisition', '0013_account_integrity', '0014_admission_principals', '0015_native_evidence', '0016_approval_policy', '0017_native_admission', '0018_native_authority', '0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        -- Read-only access supports existing full-close evidence verification.
        GRANT SELECT ON public.execution_approvals, public.execution_claims,
            public.execution_evidence, public.broker_observations,
            public.broker_assessments, public.broker_assessment_inputs,
            public.broker_gate_transitions TO mrml_issuer;
        GRANT EXECUTE ON FUNCTION public.mrml_issue_approval(
            uuid, uuid, text, text, text, text, timestamptz
        ) TO mrml_issuer;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0012_protected_acquisition', '0013_account_integrity', '0014_admission_principals', '0015_native_evidence', '0016_approval_policy', '0017_native_admission', '0018_native_authority', '0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        REVOKE ALL ON SCHEMA mrml_acquisition_api
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_admission_owner;
        REVOKE ALL ON ALL ROUTINES IN SCHEMA mrml_acquisition_api
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_admission_owner;
        REVOKE ALL ON ALL TABLES IN SCHEMA mrml_acquisition_api
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_admission_owner;
        REVOKE ALL ON ALL SEQUENCES IN SCHEMA mrml_acquisition_api
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_admission_owner;
        GRANT USAGE ON SCHEMA mrml_acquisition_api
            TO mrml_admission_service, mrml_admission_owner;
        GRANT USAGE ON SCHEMA public, mrml_authority TO mrml_admission_owner;
        GRANT SELECT (id, provider, environment, account_id) ON public.execution_accounts
            TO mrml_admission_owner;
        GRANT SELECT (id, scope_id, request) ON public.execution_intents
            TO mrml_admission_owner;
        GRANT SELECT ON mrml_authority.acquisition_service_scope TO mrml_admission_owner;
        GRANT INSERT ON mrml_authority.trusted_acquisitions,
            mrml_authority.acquisition_attestations TO mrml_admission_owner;
        GRANT SELECT (positions_sha256, orders_sha256)
            ON mrml_authority.trusted_acquisitions TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_authority.acquisition_digest(text),
            mrml_authority.acquisition_keys(jsonb, text[]),
            mrml_authority.collection_digest(jsonb),
            mrml_authority.valid_collection(jsonb, integer, boolean)
            TO mrml_admission_owner;

        ALTER FUNCTION mrml_acquisition_api.resolve_intent(uuid)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.record_capture(
            uuid, uuid, uuid, uuid, uuid, uuid, text
        ) OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.resolve_intent(uuid),
            mrml_acquisition_api.record_capture(uuid, uuid, uuid, uuid, uuid, uuid, text)
            TO mrml_admission_service, mrml_admission_owner;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0015_native_evidence', '0016_approval_policy', '0017_native_admission', '0018_native_authority', '0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        REVOKE ALL ON mrml_authority.native_evidence
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service, mrml_admission_owner;
        GRANT INSERT ON mrml_authority.native_evidence TO mrml_admission_owner;
        GRANT SELECT (operation, fingerprint, request_reference, quantity, level,
            stop_level, stop_distance, limit_level, limit_distance)
            ON public.execution_intents TO mrml_admission_owner;
        GRANT SELECT (scope_id, principal_id, active)
            ON mrml_authority.operator_principals TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.resolve_native_intent(uuid, uuid)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.record_native_capture(uuid, uuid, uuid, text, text)
            OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.resolve_native_intent(uuid, uuid),
            mrml_acquisition_api.record_native_capture(uuid, uuid, uuid, text, text)
            TO mrml_admission_service, mrml_admission_owner;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0016_approval_policy', '0017_native_admission', '0018_native_authority', '0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT EXECUTE ON FUNCTION public.mrml_present_approval_policy(text, text),
            public.mrml_issue_approval_v2(
                uuid, uuid, text, text, text, text, timestamptz, uuid, uuid, text
            ), public.mrml_read_approval_v2(uuid, text, text)
            TO mrml_issuer;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0018_native_authority', '0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT UPDATE (id) ON public.execution_accounts TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_authority.lock_account(uuid)
            TO mrml_admission_owner;
        -- The exact snapshot returns whole immutable rows from these relations.
        GRANT SELECT ON public.execution_accounts, public.execution_intents, public.execution_approvals,
            public.execution_claims, public.execution_evidence, public.broker_observations,
            public.execution_reservations, mrml_authority.approval_principals,
            mrml_authority.operator_principals, mrml_authority.approval_mini_policies,
            mrml_authority.mini_policy_definitions, mrml_authority.mini_policy_approvals,
            mrml_authority.native_evidence, mrml_authority.native_open_decisions
            TO mrml_admission_owner;
        GRANT SELECT (scope_id, revision, reason) ON public.broker_gate_transitions
            TO mrml_admission_owner;
        GRANT SELECT (claim_id, intent_id, previous_revision, actor, policy)
            ON public.broker_gate_transitions TO mrml_admission_owner;
        GRANT INSERT (id, scope_id, authorization_id, gate_revision, decided_at,
            native_decision_id) ON public.execution_reservations TO mrml_admission_owner;
        GRANT INSERT (id, scope_id, intent_id, deduplication_key, kind, reason,
            observed_at, recorded_at) ON public.execution_evidence TO mrml_admission_owner;
        GRANT INSERT (id, scope_id, intent_id, claimed_at, native_decision_id)
            ON public.execution_claims TO mrml_admission_owner;
        GRANT INSERT (id, scope_id, intent_id, authorization_id, principal_id,
            policy_id, policy_digest, fingerprint, native_id, native_digest,
            native_recorded_at, native_record_before, claim_id, reservation_id,
            gate_revision, approval_issued_at, approval_expires_at, positions_id,
            positions_digest, orders_id, orders_digest, decided_at, expires_at,
            exposure_valid_until, monotonic_valid_until, risk_evaluated_at, risk_context,
            guarded_write_at) ON mrml_authority.native_open_decisions
            TO mrml_admission_owner;

        ALTER FUNCTION mrml_acquisition_api.native_open_inputs(uuid, uuid)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.write_native_open(
            uuid, uuid, uuid, uuid, uuid, uuid, text, uuid, uuid,
            timestamptz, timestamptz, timestamptz, text
        ) OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.read_native_open(
            uuid, uuid, uuid, uuid, uuid, uuid, uuid, uuid, uuid, text
        ) OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.native_open_inputs(uuid, uuid),
            mrml_acquisition_api.write_native_open(
                uuid, uuid, uuid, uuid, uuid, uuid, text, uuid, uuid,
                timestamptz, timestamptz, timestamptz, text
            ), mrml_acquisition_api.read_native_open(
                uuid, uuid, uuid, uuid, uuid, uuid, uuid, uuid, uuid, text
            ) TO mrml_admission_service, mrml_admission_owner;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0019_protected_recovery', '0020_open_reconciliation', '0021_dispatch_attempt', '0022_empirical_demo_policy', '0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT SELECT ON mrml_authority.native_recovery_holds, mrml_authority.native_recovery_events
            TO mrml_admission_owner;
        GRANT INSERT (id, scope_id, service_name, original_xid, request_context)
            ON mrml_authority.native_recovery_holds TO mrml_admission_owner;
        GRANT INSERT (hold_id, revision, state, original_xact_status,
            primary_snapshot_sha256, marker_snapshot_sha256)
            ON mrml_authority.native_recovery_events TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_authority.native_hold_state(uuid),
            mrml_authority.native_hold_has_history(jsonb), mrml_authority.scoped_native_recovery(uuid),
            mrml_authority.require_recovery_transaction(boolean), mrml_authority.native_xact_status(xid8),
            mrml_authority.require_original_native_hold(
                uuid, uuid, uuid, uuid, uuid, mrml_authority.native_evidence
            )
            TO mrml_admission_owner;

        ALTER FUNCTION mrml_acquisition_api.establish_native_hold(jsonb, xid8, integer)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.inspect_native_hold(uuid, uuid)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.recover_native_hold(uuid, uuid, jsonb, text)
            OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.establish_native_hold(jsonb, xid8, integer),
            mrml_acquisition_api.inspect_native_hold(uuid, uuid),
            mrml_acquisition_api.recover_native_hold(uuid, uuid, jsonb, text)
            TO mrml_admission_service;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0023_empirical_open_approval', '0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT EXECUTE ON FUNCTION public.mrml_present_empirical_open(uuid, text, text),
            public.mrml_issue_empirical_open(uuid, text, text, uuid, uuid, uuid, text,
                text, timestamptz, timestamptz) TO mrml_issuer;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.read_empirical_open(uuid, uuid)
            TO mrml_admission_service;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0024_empirical_open_admission', '0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT SELECT ON mrml_authority.empirical_open_approvals,
            mrml_authority.empirical_open_decisions,
            mrml_authority.empirical_open_evidence TO mrml_admission_owner;
        GRANT INSERT ON mrml_authority.empirical_open_evidence,
            mrml_authority.empirical_open_decisions,
            mrml_authority.empirical_open_evidence TO mrml_admission_owner;
        GRANT INSERT (empirical_decision_id) ON public.execution_claims,
            public.execution_reservations TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.read_empirical_open(uuid, uuid)
            TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.establish_empirical_hold(
            uuid,uuid,uuid,uuid,xid8,integer,jsonb
        ) OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.write_empirical_open(uuid,text,timestamptz)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.inspect_empirical_hold(uuid,uuid,jsonb)
            OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.establish_empirical_hold(uuid,uuid,uuid,uuid,xid8,integer,jsonb),
            mrml_acquisition_api.write_empirical_open(uuid,text,timestamptz),
            mrml_acquisition_api.inspect_empirical_hold(uuid,uuid,jsonb)
        TO mrml_admission_service;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0025_empirical_open_dispatch', '0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT SELECT, INSERT ON mrml_authority.dispatch_attempts,
            mrml_authority.dispatch_markers, mrml_authority.empirical_dispatch_preflights,
            mrml_authority.empirical_dispatch_outcomes TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.empirical_dispatch_phase(jsonb,text,jsonb)
            OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.empirical_dispatch_phase(
            jsonb,text,jsonb
        ) TO mrml_admission_service;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0026_empirical_open_read_budget', '0027_empirical_open_attribution', '0028_empirical_recon_integrity', '0029_empirical_open_recon', '0030_empirical_recon_service', '0031_empirical_recon_readback')
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT SELECT, INSERT ON mrml_authority.empirical_reconciliation_reads
            TO mrml_admission_owner;
        GRANT SELECT, INSERT ON mrml_authority.empirical_reconciliation_observations
            TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.record_empirical_reconciliation_observation(
            uuid,uuid,text,uuid,text
        ) OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)
            OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)
            TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.reserve_empirical_reconciliation_read(
            uuid,uuid,text,uuid,text
        ) OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text),
            mrml_acquisition_api.record_empirical_reconciliation_observation(
                uuid,uuid,text,uuid,text
            ),
            mrml_acquisition_api.reserve_empirical_reconciliation_read(
                uuid,uuid,text,uuid,text
            ) TO mrml_admission_service;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN (
            '0030_empirical_recon_service', '0031_empirical_recon_readback'
        )
    ) OR EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN ('0032_empirical_recon_uncertain',
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        DO $rls$
        DECLARE relation_name text; scope_column text;
        BEGIN
            FOREACH relation_name IN ARRAY ARRAY[
                'execution_accounts', 'execution_intents', 'execution_claims',
                'broker_observations', 'broker_assessments',
                'broker_assessment_inputs', 'broker_gate_transitions'
            ] LOOP
                scope_column := CASE relation_name
                    WHEN 'execution_accounts' THEN 'id' ELSE 'scope_id' END;
                EXECUTE format(
                    'ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',
                    relation_name
                );
                EXECUTE format(
                    'DROP POLICY IF EXISTS mrml_empirical_service_scope ON public.%I',
                    relation_name
                );
                EXECUTE format(
                    'CREATE POLICY mrml_empirical_service_scope ON public.%I '
                    'FOR ALL TO mrml_admission_service USING ('
                    'mrml_acquisition_api.empirical_reconciliation_scope_allowed(%I)) '
                    'WITH CHECK ('
                    'mrml_acquisition_api.empirical_reconciliation_scope_allowed(%I))',
                    relation_name, scope_column, scope_column
                );
                EXECUTE format(
                    'DROP POLICY IF EXISTS mrml_runtime_access ON public.%I',
                    relation_name
                );
                EXECUTE format(
                    'CREATE POLICY mrml_runtime_access ON public.%I '
                    'FOR ALL TO mrml_runtime USING (true) WITH CHECK (true)',
                    relation_name
                );
                EXECUTE format(
                    'DROP POLICY IF EXISTS mrml_issuer_access ON public.%I',
                    relation_name
                );
                EXECUTE format(
                    'CREATE POLICY mrml_issuer_access ON public.%I '
                    'FOR ALL TO mrml_issuer USING (true) WITH CHECK (true)',
                    relation_name
                );
                EXECUTE format(
                    'DROP POLICY IF EXISTS mrml_owner_access ON public.%I',
                    relation_name
                );
                EXECUTE format(
                    'CREATE POLICY mrml_owner_access ON public.%I '
                    'FOR ALL TO mrml_admission_owner USING (true) WITH CHECK (true)',
                    relation_name
                );
            END LOOP;
        END;
        $rls$;

        GRANT USAGE ON SCHEMA public TO mrml_admission_service;
        GRANT SELECT ON public.execution_accounts, public.execution_intents,
            public.execution_claims, public.broker_observations,
            public.broker_assessments, public.broker_assessment_inputs,
            public.broker_gate_transitions TO mrml_admission_service;
        GRANT INSERT (id, provider, environment, account_id)
            ON public.execution_accounts TO mrml_admission_service;
        GRANT INSERT (
            id, scope_id, intent_id, original_id, kind, source, observed_at,
            recorded_at, started_at, ended_at, collection_status, target_deal_id,
            member_count, schema_version, digest, payload
        ) ON public.broker_observations TO mrml_admission_service;
        GRANT INSERT (
            id, scope_id, intent_id, positions_id, orders_id, transaction_count,
            algorithm, evaluated_at, max_age_us, status, reason,
            confirmation_outcome, evidence_ids
        ) ON public.broker_assessments TO mrml_admission_service;
        GRANT INSERT (assessment_id, ordinal, scope_id, intent_id, observation_id)
            ON public.broker_assessment_inputs TO mrml_admission_service;

        GRANT USAGE ON SCHEMA mrml_authority TO mrml_admission_service;
        GRANT SELECT ON mrml_authority.empirical_open_reconciliation_results,
            mrml_authority.native_recovery_holds,
            mrml_authority.native_recovery_events,
            mrml_authority.dispatch_attempts,
            mrml_authority.empirical_open_decisions,
            mrml_authority.empirical_open_evidence,
            mrml_authority.empirical_dispatch_outcomes
            TO mrml_admission_owner;
        GRANT INSERT ON mrml_authority.empirical_open_reconciliation_results
            TO mrml_admission_owner;
        GRANT INSERT (hold_id, revision, state, original_xact_status,
            primary_snapshot_sha256, marker_snapshot_sha256)
            ON mrml_authority.native_recovery_events TO mrml_admission_owner;
        GRANT INSERT (
            id, scope_id, revision, previous_revision, reason, before_blockers,
            after_blockers, claim_id, intent_id, assessment_id, positions_id,
            orders_id, actor, policy, decided_at, recorded_at
        ) ON public.broker_gate_transitions TO mrml_admission_owner;
        GRANT SELECT ON public.broker_observations, public.broker_assessments
            TO mrml_admission_owner;
        GRANT SELECT ON public.broker_assessment_inputs
            TO mrml_admission_owner;
        GRANT SELECT (id, scope_id, revision, reason, assessment_id,
            positions_id, orders_id, decided_at) ON public.broker_gate_transitions
            TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_authority.native_hold_state(uuid),
            mrml_authority.require_recovery_transaction(boolean),
            mrml_authority.lock_account(uuid)
            TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.empirical_reconciliation_scope_allowed(uuid),
            mrml_acquisition_api.lock_empirical_reconciliation_scope(uuid,uuid,text),
            mrml_acquisition_api.empirical_reconciliation_context(uuid,uuid,text),
            mrml_acquisition_api.record_empirical_open_reconciliation(
                uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                timestamptz,timestamptz,jsonb,jsonb
            ),
            mrml_acquisition_api.read_empirical_open_reconciliation(uuid,uuid,text)
            TO mrml_admission_service;
        DO $empirical_attribution$
        BEGIN
            IF to_regprocedure(
                'mrml_acquisition_api.record_empirical_open_attribution(uuid,uuid,text,text,text)'
            ) IS NOT NULL THEN
                EXECUTE
                    'GRANT EXECUTE ON FUNCTION '
                    'mrml_acquisition_api.record_empirical_open_attribution('
                    'uuid,uuid,text,text,text) TO mrml_admission_service';
            END IF;
        END;
        $empirical_attribution$;
        ALTER FUNCTION
            mrml_acquisition_api.empirical_reconciliation_scope_allowed(uuid)
            OWNER TO mrml_admission_owner;

        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.empirical_reconciliation_scope_allowed(uuid),
            mrml_acquisition_api.empirical_reconciliation_context(uuid,uuid,text)
            TO mrml_admission_owner;
        ALTER FUNCTION
            mrml_acquisition_api.lock_empirical_reconciliation_scope(uuid,uuid,text)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION
            mrml_acquisition_api.empirical_reconciliation_context(uuid,uuid,text)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.record_empirical_open_reconciliation(
            uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
            timestamptz,timestamptz,jsonb,jsonb
        ) OWNER TO mrml_admission_owner;
        DO $empirical_attribution$
        BEGIN
            IF to_regprocedure(
                'mrml_acquisition_api.record_empirical_open_attribution(uuid,uuid,text,text,text)'
            ) IS NOT NULL THEN
                EXECUTE
                    'ALTER FUNCTION '
                    'mrml_acquisition_api.record_empirical_open_attribution('
                    'uuid,uuid,text,text,text) OWNER TO mrml_admission_owner';
            END IF;
        END;
        $empirical_attribution$;
        ALTER FUNCTION mrml_acquisition_api.read_empirical_open_reconciliation(
            uuid,uuid,text
        ) OWNER TO mrml_admission_owner;
        DO $empirical_input_binding$
        BEGIN
            IF to_regprocedure(
                'mrml_authority.bind_empirical_reconciliation_inputs()'
            ) IS NOT NULL THEN
                EXECUTE
                    'ALTER FUNCTION '
                    'mrml_authority.bind_empirical_reconciliation_inputs() '
                    'OWNER TO mrml_admission_owner';
            END IF;
        END;
        $empirical_input_binding$;
        ALTER FUNCTION
            mrml_authority.bind_empirical_open_reconciliation_result()
            OWNER TO mrml_admission_owner;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version
        WHERE version_num IN (
            '0033_empirical_native_successor', '0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override'
        )
    ) THEN
        REVOKE ALL ON SCHEMA public, mrml_authority, mrml_acquisition_api
            FROM mrml_reconciliation_service;
        REVOKE ALL ON ALL TABLES IN SCHEMA public, mrml_authority,
            mrml_acquisition_api FROM mrml_reconciliation_service;
        REVOKE ALL ON ALL SEQUENCES IN SCHEMA public, mrml_authority,
            mrml_acquisition_api FROM mrml_reconciliation_service;
        REVOKE ALL ON ALL ROUTINES IN SCHEMA mrml_acquisition_api
            FROM mrml_reconciliation_service;
        GRANT USAGE ON SCHEMA mrml_acquisition_api
            TO mrml_reconciliation_service;

        ALTER FUNCTION mrml_acquisition_api.read_empirical_reconciliation_source(
            uuid,uuid,text
        ) OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.read_empirical_reconciliation_source(uuid,uuid,text)
            TO mrml_admission_owner, mrml_reconciliation_service;
        ALTER FUNCTION mrml_acquisition_api.empirical_native_successor_predicate(
            uuid,uuid,text
        ) OWNER TO mrml_admission_owner;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.empirical_native_successor_predicate(uuid,uuid,text)
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.empirical_native_successor_predicate(uuid,uuid,text)
            TO mrml_admission_owner, mrml_reconciliation_service;

        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.record_empirical_open_reconciliation(
                uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                timestamptz,timestamptz,jsonb,jsonb
            ) FROM PUBLIC, mrml_admission_service;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.record_empirical_open_attribution(
                uuid,uuid,text,text,text
            ) FROM PUBLIC, mrml_admission_service;
        REVOKE ALL ON mrml_authority.empirical_native_reconciliation_lineage
            FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                mrml_reconciliation_service;
        REVOKE INSERT ON public.execution_accounts, public.broker_observations,
            public.broker_assessments, public.broker_assessment_inputs
            FROM mrml_admission_service;
        REVOKE INSERT (id, provider, environment, account_id)
            ON public.execution_accounts FROM mrml_admission_service;
        REVOKE INSERT (
            id, scope_id, intent_id, original_id, kind, source, observed_at,
            recorded_at, started_at, ended_at, collection_status, target_deal_id,
            member_count, schema_version, digest, payload
        ) ON public.broker_observations FROM mrml_admission_service;
        REVOKE INSERT (
            id, scope_id, intent_id, positions_id, orders_id, transaction_count,
            algorithm, evaluated_at, max_age_us, status, reason,
            confirmation_outcome, evidence_ids
        ) ON public.broker_assessments FROM mrml_admission_service;
        REVOKE INSERT (assessment_id, ordinal, scope_id, intent_id, observation_id)
            ON public.broker_assessment_inputs FROM mrml_admission_service;

        IF EXISTS (
            SELECT FROM public.alembic_version
            WHERE version_num IN ('0034_empirical_open_atomic', '0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
        ) THEN
            GRANT USAGE ON SCHEMA mrml_authority
                TO mrml_admission_owner, mrml_reconciliation_service,
                    mrml_runtime, mrml_issuer, mrml_admission_service;
            ALTER FUNCTION
                public.mrml_check_broker_assessment_manifest()
                OWNER TO mrml_admission_owner;
            ALTER FUNCTION
                public.mrml_check_broker_assessment_manifest()
                SECURITY DEFINER;
            ALTER FUNCTION
                public.mrml_check_broker_assessment_manifest()
                SET search_path = pg_catalog, public, pg_temp;
            REVOKE ALL ON FUNCTION
                public.mrml_check_broker_assessment_manifest()
                FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION
                public.mrml_check_broker_assessment_manifest()
                TO mrml_admission_owner;
            ALTER FUNCTION mrml_acquisition_api.finalize_empirical_open(
                uuid,uuid,text
            ) OWNER TO mrml_admission_owner;
            ALTER FUNCTION mrml_acquisition_api.read_empirical_open_finalization(
                uuid,uuid,text
            ) OWNER TO mrml_admission_owner;
            ALTER FUNCTION
                mrml_acquisition_api.lock_empirical_open_finalization_scope(
                    uuid,uuid,text
                ) OWNER TO mrml_admission_owner;
            REVOKE ALL ON FUNCTION
                mrml_acquisition_api.finalize_empirical_open(uuid,uuid,text),
                mrml_acquisition_api.read_empirical_open_finalization(uuid,uuid,text),
                mrml_acquisition_api.lock_empirical_open_finalization_scope(
                    uuid,uuid,text
                )
                FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service;
            GRANT EXECUTE ON FUNCTION
                mrml_acquisition_api.finalize_empirical_open(uuid,uuid,text),
                mrml_acquisition_api.read_empirical_open_finalization(uuid,uuid,text),
                mrml_acquisition_api.lock_empirical_open_finalization_scope(
                    uuid,uuid,text
                )
                TO mrml_admission_owner, mrml_reconciliation_service;

            ALTER FUNCTION mrml_authority.empirical_open_gate_replay(uuid,uuid)
                OWNER TO mrml_admission_owner;
            ALTER FUNCTION mrml_authority.empirical_projection_json(jsonb)
                OWNER TO mrml_admission_owner;
            ALTER FUNCTION
                mrml_authority.empirical_projection_timestamp(timestamptz)
                OWNER TO mrml_admission_owner;
            ALTER FUNCTION mrml_authority.empirical_observation_digest(
                uuid,uuid,uuid,text,text,text,timestamptz,timestamptz,timestamptz,
                text,text,integer,integer,jsonb
            ) OWNER TO mrml_admission_owner;
            ALTER FUNCTION mrml_authority.bind_empirical_native_projection()
                OWNER TO mrml_admission_owner;
            GRANT EXECUTE ON FUNCTION
                mrml_authority.empirical_projection_json(jsonb),
                mrml_authority.empirical_projection_timestamp(timestamptz),
                mrml_authority.empirical_observation_digest(
                    uuid,uuid,uuid,text,text,text,timestamptz,timestamptz,
                    timestamptz,text,text,integer,integer,jsonb
                )
                TO mrml_admission_owner;
            GRANT SELECT, INSERT ON
                mrml_authority.empirical_native_projection_lineage,
                mrml_authority.empirical_native_reconciliation_lineage,
                mrml_authority.empirical_open_reconciliation_results
                TO mrml_admission_owner;
            GRANT INSERT ON public.broker_observations,
                public.broker_assessments, public.broker_assessment_inputs
                TO mrml_admission_owner;
            GRANT SELECT ON public.broker_observations,
                public.broker_assessments, public.broker_assessment_inputs,
                public.broker_gate_transitions
                TO mrml_admission_owner;
            GRANT EXECUTE ON FUNCTION
                mrml_acquisition_api.read_empirical_reconciliation_source(
                    uuid,uuid,text
                ),
                mrml_acquisition_api.empirical_native_successor_predicate(
                    uuid,uuid,text
                ),
                mrml_authority.lock_account(uuid),
                mrml_authority.require_recovery_transaction(boolean),
                mrml_authority.native_hold_state(uuid),
                mrml_authority.acquisition_digest(text)
                TO mrml_admission_owner;
            REVOKE ALL ON FUNCTION
                mrml_authority.empirical_open_gate_replay(uuid,uuid)
                FROM PUBLIC, mrml_reconciliation_service, mrml_runtime,
                    mrml_issuer, mrml_admission_service;
            GRANT EXECUTE ON FUNCTION
                mrml_authority.empirical_open_gate_replay(uuid,uuid)
                TO mrml_runtime, mrml_issuer, mrml_admission_service,
                    mrml_reconciliation_service;
            REVOKE ALL ON mrml_authority.empirical_native_projection_lineage
                FROM PUBLIC, mrml_runtime, mrml_issuer, mrml_admission_service,
                    mrml_reconciliation_service;
        END IF;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0035_empirical_full_close', '0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT INSERT (claim_number) ON public.execution_claims TO mrml_admission_owner;
        GRANT SELECT, INSERT ON mrml_authority.empirical_close_capture_credits
            TO mrml_admission_owner;
        ALTER FUNCTION mrml_authority.empirical_account_read_count(uuid,timestamptz)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.reserve_empirical_close_capture(uuid,uuid,uuid)
            OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_authority.empirical_account_read_count(uuid,timestamptz),
            mrml_acquisition_api.read_empirical_close_predecessor(uuid,uuid)
            TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.reserve_empirical_close_capture(uuid,uuid,uuid)
            TO mrml_admission_service;
        ALTER FUNCTION mrml_authority.empirical_close_predecessor(uuid)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_authority.empirical_close_gate(uuid,jsonb,uuid)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION public.mrml_present_empirical_close(uuid,text,text)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION public.mrml_issue_empirical_close(
            uuid,text,text,uuid,uuid,uuid,text,text,timestamptz,timestamptz
        ) OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.read_empirical_close_predecessor(uuid,uuid)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.archive_empirical_open_marker(
            uuid,uuid,jsonb,jsonb
        ) OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_authority.empirical_close_predecessor(uuid),
            mrml_authority.empirical_close_gate(uuid,jsonb,uuid),
            mrml_authority.empirical_open_gate_replay(uuid,uuid)
            TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION public.mrml_present_empirical_close(uuid,text,text)
            TO mrml_admission_owner;
        GRANT INSERT (
            authorization_id, scope_id, intent_id, principal_id, policy_id,
            policy_digest, policy_approved_at, operator, service_name, canonical,
            fingerprint, wire_digest, started_at, issued_at, expires_at,
            operation, predecessor_attempt, predecessor_revision
        ) ON mrml_authority.empirical_open_approvals TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION public.mrml_present_empirical_close(uuid,text,text),
            public.mrml_issue_empirical_close(
                uuid,text,text,uuid,uuid,uuid,text,text,timestamptz,timestamptz
            )
            TO mrml_issuer;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.read_empirical_close_predecessor(uuid,uuid),
            mrml_acquisition_api.archive_empirical_open_marker(uuid,uuid,jsonb,jsonb)
            TO mrml_admission_service;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0036_empirical_close_terminal', '0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        GRANT SELECT, INSERT ON mrml_authority.empirical_close_results
            TO mrml_admission_owner;
        ALTER FUNCTION mrml_authority.empirical_close_source(uuid,uuid,text)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_authority.empirical_close_evidence(jsonb,text)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_authority.project_empirical_close_observation(uuid,uuid,uuid,text,jsonb,uuid,text,jsonb)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_authority.empirical_close_gate_replay(uuid,uuid)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.read_empirical_close_finalization(uuid,uuid,text)
            OWNER TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.finalize_empirical_close(uuid,uuid,text)
            OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION
            mrml_authority.empirical_close_source(uuid,uuid,text),
            mrml_authority.empirical_close_evidence(jsonb,text),
            mrml_authority.project_empirical_close_observation(uuid,uuid,uuid,text,jsonb,uuid,text,jsonb),
            mrml_authority.empirical_close_gate_replay(uuid,uuid),
            mrml_acquisition_api.read_empirical_close_finalization(uuid,uuid,text),
            mrml_acquisition_api.finalize_empirical_close(uuid,uuid,text)
            TO mrml_admission_owner;

        GRANT EXECUTE ON FUNCTION mrml_authority.empirical_close_gate_replay(uuid,uuid)
            TO mrml_runtime;
        GRANT EXECUTE ON FUNCTION
            mrml_acquisition_api.read_empirical_close_finalization(uuid,uuid,text),
            mrml_acquisition_api.finalize_empirical_close(uuid,uuid,text)
            TO mrml_reconciliation_service;
    END IF;
END $$;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM public.alembic_version WHERE version_num IN ('0037_empirical_actual_demo', '0038_empirical_unused_approval', '0039_empirical_pretransport', '0040_empirical_close_override')
    ) THEN
        -- Make the staged ACL exact on both initial provisioning and reprovisioning.
        -- Remove the owner ACL entries that a subsequent provisioning run drops.
        REVOKE EXECUTE ON FUNCTION
            mrml_acquisition_api.archive_empirical_open_marker(uuid,uuid,jsonb,jsonb),
            mrml_acquisition_api.empirical_dispatch_phase(jsonb,text,jsonb),
            mrml_acquisition_api.establish_empirical_hold(uuid,uuid,uuid,uuid,xid8,integer,jsonb),
            mrml_acquisition_api.establish_native_hold(jsonb,xid8,integer),
            mrml_acquisition_api.inspect_empirical_hold(uuid,uuid,jsonb),
            mrml_acquisition_api.inspect_native_hold(uuid,uuid),
            mrml_acquisition_api.lock_empirical_reconciliation_scope(uuid,uuid,text),
            mrml_acquisition_api.read_empirical_open_reconciliation(uuid,uuid,text),
            mrml_acquisition_api.record_empirical_open_attribution(uuid,uuid,text,text,text),
            mrml_acquisition_api.record_empirical_open_reconciliation(uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,timestamp with time zone,timestamp with time zone,jsonb,jsonb),
            mrml_acquisition_api.record_empirical_reconciliation_observation(uuid,uuid,text,uuid,text),
            mrml_acquisition_api.recover_native_hold(uuid,uuid,jsonb,text),
            mrml_acquisition_api.reserve_empirical_close_capture(uuid,uuid,uuid),
            mrml_acquisition_api.reserve_empirical_reconciliation_read(uuid,uuid,text,uuid,text),
            mrml_acquisition_api.write_empirical_open(uuid,text,timestamp with time zone),
            mrml_authority.bind_empirical_native_projection(),
            mrml_authority.bind_empirical_open_reconciliation_result(),
            mrml_authority.bind_empirical_reconciliation_inputs(),
            public.mrml_issue_empirical_close(uuid,text,text,uuid,uuid,uuid,text,text,timestamp with time zone,timestamp with time zone)
            FROM mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.actual_demo_status(uuid,uuid,text,uuid)
            TO mrml_admission_service, mrml_reconciliation_service;
        GRANT SELECT ON mrml_authority.empirical_actual_demo_enabled TO mrml_admission_owner;
        GRANT INSERT (evidence_lane)
            ON mrml_authority.empirical_open_approvals TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.empirical_dispatch_lane(uuid,uuid)
            OWNER TO mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.empirical_dispatch_lane(uuid,uuid)
            TO mrml_admission_owner, mrml_admission_service;
        GRANT EXECUTE ON FUNCTION
            public.mrml_present_empirical_open_actual(uuid,text,text),
            public.mrml_present_empirical_close_actual(uuid,text,text),
            public.mrml_issue_empirical_open_actual(
                uuid,text,text,uuid,uuid,uuid,text,text,timestamptz,timestamptz),
            public.mrml_issue_empirical_close_actual(
                uuid,text,text,uuid,uuid,uuid,text,text,timestamptz,timestamptz)
            TO mrml_issuer;
    END IF;
    IF EXISTS (SELECT FROM public.alembic_version
               WHERE version_num IN ('0039_empirical_pretransport', '0040_empirical_close_override')) THEN
        GRANT SELECT, INSERT ON mrml_authority.empirical_non_execution
            TO mrml_admission_owner;
        ALTER FUNCTION mrml_acquisition_api.finalize_empirical_non_execution(
            uuid,uuid,uuid,text) OWNER TO mrml_admission_owner;
        REVOKE EXECUTE ON FUNCTION mrml_acquisition_api.finalize_empirical_non_execution(
            uuid,uuid,uuid,text) FROM PUBLIC, mrml_admission_owner;
        GRANT EXECUTE ON FUNCTION mrml_acquisition_api.finalize_empirical_non_execution(
            uuid,uuid,uuid,text) TO mrml_reconciliation_service;
    END IF;
    IF EXISTS (SELECT FROM public.alembic_version
               WHERE version_num = '0040_empirical_close_override') THEN
        GRANT EXECUTE ON FUNCTION
            mrml_authority.empirical_close_wire(text,text,text,text)
            TO mrml_admission_owner;
    END IF;
END $$;

COMMIT;
