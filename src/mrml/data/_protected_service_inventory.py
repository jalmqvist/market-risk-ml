"""Exact catalog comparisons for the supported PostgreSQL deployments."""

from pathlib import Path

import psycopg

# Use catalog ACLs expanded with PostgreSQL defaults. With ownership and role
# membership checked separately, effective grants are the union of each
# protected role's grants and PUBLIC. Preserve column grants and grant options.
# Keep identities as text before UNION type resolution. A bare nspname would
# cause the initial UNION to resolve to name and truncate later identities.
_ACL = """
WITH namespaces AS (
    SELECT oid, nspname, nspowner, nspacl FROM pg_namespace
    WHERE nspname NOT IN ('pg_catalog', 'information_schema')
        AND left(nspname, 3) <> 'pg_'
), roles AS (
    SELECT oid, rolname::text AS name FROM pg_roles WHERE rolname IN (
        'mrml_runtime', 'mrml_issuer', 'mrml_admission_service', 'mrml_admission_owner'
    )
    UNION ALL SELECT 0::oid, 'PUBLIC'
), objects(kind, name, acl) AS (
    SELECT 'database', '<database>'::text, coalesce(datacl, acldefault('d', datdba))
    FROM pg_database WHERE datname = current_database()
    UNION ALL
    SELECT 'schema', nspname::text, coalesce(nspacl, acldefault('n', nspowner))
    FROM namespaces
    UNION ALL
    SELECT CASE c.relkind WHEN 'S' THEN 'sequence' ELSE 'table' END,
        format('%I.%I', n.nspname, c.relname),
        coalesce(c.relacl, acldefault(
            CASE WHEN c.relkind = 'S' THEN 'S' ELSE 'r' END::"char", c.relowner
        ))
    FROM pg_class c JOIN namespaces n ON n.oid = c.relnamespace
    WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
    UNION ALL
    SELECT 'column', format('%I.%I.%I', n.nspname, c.relname, a.attname), a.attacl
    FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
    JOIN namespaces n ON n.oid = c.relnamespace
    WHERE a.attnum > 0 AND NOT a.attisdropped AND a.attacl IS NOT NULL
    UNION ALL
    SELECT 'routine', p.oid::regprocedure::text,
        coalesce(p.proacl, acldefault('f', p.proowner))
    FROM pg_proc p JOIN namespaces n ON n.oid = p.pronamespace
    UNION ALL
    SELECT 'default', concat_ws(':', pg_get_userbyid(d.defaclrole), n.nspname,
        d.defaclobjtype::text), d.defaclacl
    FROM pg_default_acl d LEFT JOIN namespaces n ON n.oid = d.defaclnamespace
)
SELECT kind, objects.name, roles.name, string_agg(
    a.privilege_type || CASE WHEN a.is_grantable THEN '*' ELSE '' END, ',' ORDER BY
        a.privilege_type, a.is_grantable
)
FROM objects CROSS JOIN LATERAL aclexplode(acl) a JOIN roles ON roles.oid = a.grantee
GROUP BY kind, objects.name, roles.name
"""

_OWNERSHIP = """
SELECT r.rolname, CASE
    WHEN d.dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
        AND d.classid = 'pg_proc'::regclass
    THEN d.objid::regprocedure::text
    ELSE '<unexpected ownership>'
END
FROM pg_shdepend d JOIN pg_roles r ON r.oid = d.refobjid
WHERE d.refclassid = 'pg_authid'::regclass AND d.deptype = 'o'
    AND r.rolname IN ('mrml_runtime', 'mrml_issuer', 'mrml_admission_service',
                     'mrml_admission_owner')
"""

_ROUTINES = """
SELECT p.oid::regprocedure::text,
    CASE WHEN owner.rolname = session_user THEN '<administrator>'
        ELSE owner.rolname END,
    l.lanname, p.prorettype::regtype::text,
    concat(p.prosecdef, '/', p.proleakproof, '/', p.proisstrict, '/', p.proretset, '/',
           p.provolatile, '/', p.proparallel),
    coalesce(array_to_string(p.proconfig, '|'), '-'),
    encode(sha256(convert_to(p.prosrc, 'UTF8')), 'hex')
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
JOIN pg_roles owner ON owner.oid = p.proowner JOIN pg_language l ON l.oid = p.prolang
WHERE n.nspname IN ('mrml_acquisition_api', 'mrml_authority')
   OR (n.nspname = 'public' AND p.proname IN (
       'mrml_require_claim_admission', 'mrml_execution_immutable'
   ))
"""

_GUARDS = """
SELECT t.tgenabled, pg_get_triggerdef(t.oid), t.tgfoid::regprocedure::text
FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE NOT t.tgisinternal AND (
    (n.nspname = 'public' AND c.relname = 'execution_claims' AND
     t.tgname IN ('broker_claim_successive_admission', 'refuse_native_claim'))
 OR (n.nspname = 'public' AND c.relname = 'execution_evidence' AND
     t.tgname = 'protect_native_claim_event')
 OR (n.nspname = 'mrml_authority' AND c.relname IN (
     'native_open_decisions', 'native_recovery_holds', 'native_recovery_events'
 ))
)
"""


_CONSOLIDATED_RELATIONS = """
SELECT r.relkind::text, r.oid::regclass::text,
    CASE WHEN owner.rolname = session_user THEN '<administrator>'
        ELSE owner.rolname END
FROM pg_class r JOIN pg_namespace n ON n.oid = r.relnamespace
JOIN pg_roles owner ON owner.oid = r.relowner
WHERE n.nspname IN ('mrml_authority', 'mrml_acquisition_api')
    OR (n.nspname = 'public' AND r.relname LIKE 'execution_%')
UNION ALL
SELECT 'schema', n.nspname::text,
    CASE WHEN owner.rolname = session_user THEN '<administrator>'
        ELSE owner.rolname END
FROM pg_namespace n JOIN pg_roles owner ON owner.oid = n.nspowner
WHERE n.nspname IN ('mrml_authority', 'mrml_acquisition_api')
"""

_CONSOLIDATED_CONSTRAINTS = """
SELECT c.conrelid::regclass::text, c.conname::text,
    concat(c.convalidated, '/',
        encode(sha256(convert_to(pg_get_constraintdef(c.oid), 'UTF8')), 'hex'))
FROM pg_constraint c
JOIN pg_class r ON r.oid = c.conrelid
JOIN pg_namespace n ON n.oid = r.relnamespace
WHERE n.nspname = 'mrml_authority'
    OR (n.nspname = 'public' AND r.relname LIKE 'execution_%')
UNION ALL
SELECT i.indrelid::regclass::text, r.relname::text,
    concat(i.indisvalid, '/',
        encode(sha256(convert_to(pg_get_indexdef(i.indexrelid), 'UTF8')), 'hex'))
FROM pg_index i JOIN pg_class r ON r.oid = i.indexrelid
JOIN pg_namespace n ON n.oid = r.relnamespace
WHERE i.indisunique AND n.nspname = 'mrml_authority'
"""


CONSOLIDATED = "0038_empirical_unused_approval"
RECONCILIATION_ROLE = "mrml_reconciliation_service"


def catalog_inventory(
    db: psycopg.Connection, *, consolidated: bool = False
) -> dict[str, set[str]]:
    # regprocedure and trigger definitions must qualify application objects.
    db.execute("SET LOCAL search_path = pg_catalog, pg_temp")
    acl, ownership, routines, guards = _ACL, _OWNERSHIP, _ROUTINES, _GUARDS
    if consolidated:
        acl = acl.replace(
            "'mrml_admission_owner'",
            f"'mrml_admission_owner', '{RECONCILIATION_ROLE}'",
            1,
        )
        ownership = ownership.replace(
            "'mrml_admission_owner'",
            f"'mrml_admission_owner', '{RECONCILIATION_ROLE}'",
            1,
        )
        routines = routines.replace(
            "p.proname IN (", "(p.proname LIKE 'mrml_%empirical%' OR p.proname IN ("
        ).replace("   ))", "   )))")
        guards = guards.replace(
            "AND c.relname IN (",
            "AND (c.relname LIKE 'empirical_%' OR c.relname IN (",
        ).replace(" ))", " )))")
    queries = {
        "privileges": acl,
        "ownership": ownership,
        "protected_routines": routines,
        "claim_and_recovery_guards": guards,
    }
    if consolidated:
        queries.update(
            protected_relation_owners=_CONSOLIDATED_RELATIONS,
            protected_constraints=_CONSOLIDATED_CONSTRAINTS,
        )
    return {
        label: {"\t".join(row) for row in db.execute(query).fetchall()}
        for label, query in queries.items()
    }


# ALTER OWNER can retain the former owner's EXECUTE on the first provisioner
# pass. Reprovisioning removes these redundant self-grants. Ownership remains
# exact and a grant-option ACL is never normalized.
_OWNER_SELF_EXECUTE = {
    f"routine\tmrml_acquisition_api.{signature}\tmrml_admission_owner\tEXECUTE"
    for signature in (
        "establish_native_hold(jsonb,xid8,integer)",
        "inspect_native_hold(uuid,uuid)",
        "recover_native_hold(uuid,uuid,jsonb,text)",
    )
}


def catalog_checks(
    db: psycopg.Connection,
    *,
    deployed: bool,
    consolidated: bool = False,
    reconciliation_login: bool = False,
) -> dict[str, bool]:
    expected: dict[str, set[str]] = {}
    revision = "0038" if consolidated else "0019"
    inventory = Path(__file__).with_name(f"_protected_service_inventory_{revision}.txt")
    for line in inventory.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        category, value = line.split("\t", 1)
        expected.setdefault(category, set()).add(value)
    if deployed:
        expected["privileges"].add(
            "database\t<database>\tmrml_admission_service\tCONNECT"
        )
    if consolidated and reconciliation_login:
        expected["privileges"].add(
            f"database\t<database>\t{RECONCILIATION_ROLE}\tCONNECT"
        )
    actual = catalog_inventory(db, consolidated=consolidated)
    if not consolidated:
        actual["privileges"] -= _OWNER_SELF_EXECUTE
    return {
        label: observed == expected.get(label) for label, observed in actual.items()
    }
