"""Owner-side publication and explicit approval for the restricted Mini profile."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, text

from mrml.data.protected_native_evidence import decode_policy


def _lock_scope(conn: Connection, account: str) -> UUID:
    scope_id: UUID | None = conn.scalar(
        text("""
            SELECT a.id FROM public.execution_accounts a
            JOIN pg_catalog.pg_database d ON d.datname = current_database()
            WHERE d.datdba = session_user::regrole
                AND a.provider = 'IG' AND a.environment = 'demo'
                AND a.account_id = :account
        """),
        {"account": account},
    )
    if scope_id is None:
        raise ValueError(
            "Policy administration requires the exact account and owner login"
        )
    conn.execute(
        text("SELECT mrml_authority.lock_account(:scope)"), {"scope": scope_id}
    )
    return scope_id


def publish_policy(
    conn: Connection, account: str, canonical: str, expected_digest: str
) -> UUID:
    """Publish reviewed bytes in a caller-owned READ COMMITTED transaction."""
    decode_policy(canonical, expected_digest)
    scope_id = _lock_scope(conn, account)
    row = conn.execute(
        text("""
            INSERT INTO mrml_authority.mini_policy_definitions (scope_id, canonical)
            VALUES (:scope, :canonical)
            RETURNING id, digest
        """),
        {"scope": scope_id, "canonical": canonical},
    ).one()
    if row.digest != expected_digest:
        raise ValueError("Published policy digest differs from reviewed digest")
    identity: UUID = row.id
    return identity


def approve_policy(
    conn: Connection, account: str, policy_id: UUID, expected_digest: str
) -> tuple[str, datetime]:
    """Approve exact reviewed bytes in a caller-owned READ COMMITTED transaction."""
    scope_id = _lock_scope(conn, account)
    policy = conn.execute(
        text("""
            SELECT profile, digest, canonical
            FROM mrml_authority.mini_policy_definitions
            WHERE scope_id = :scope AND id = :policy
                AND profile = 'ig-demo-sek-eurusd-mini-open-v2'
        """),
        {"scope": scope_id, "policy": policy_id},
    ).one_or_none()
    if policy is None or policy.digest != expected_digest:
        raise ValueError("Published policy identity or digest differs from review")
    decode_policy(policy.canonical, expected_digest)
    approval = conn.execute(
        text("""
            INSERT INTO mrml_authority.mini_policy_approvals
                (policy_id, scope_id, profile, digest)
            VALUES (:policy, :scope, :profile, :digest)
            RETURNING approved_by, approved_at
        """),
        {
            "policy": policy_id,
            "scope": scope_id,
            "profile": policy.profile,
            "digest": expected_digest,
        },
    ).one()
    return approval.approved_by, approval.approved_at
