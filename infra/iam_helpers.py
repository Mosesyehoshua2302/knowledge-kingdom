"""Least-privilege grants for Lambda and agent roles.

Every helper names the exact actions and the exact resource. The tenant-scoped
variants use the `user_id` principal tag, so the role can only reach keys that
start with the caller's own user id. A service-wide grant (no tenant condition)
has to be asked for by name and carries a written reason.

Tenant scoping assumes the caller assumes the role with a `user_id` session tag.
"""
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3

TENANT = "${aws:PrincipalTag/user_id}"

TABLE_READ = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:BatchGetItem"]
TABLE_WRITE = ["dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:BatchWriteItem"]
OBJECT_READ = ["s3:GetObject"]
OBJECT_WRITE = ["s3:PutObject", "s3:DeleteObject"]


def _check(actions: list[str]) -> None:
    for a in actions:
        if a == "*" or a.endswith(":*"):
            raise ValueError(f"wildcard action not allowed: {a}")


def _require_reason(reason: str) -> None:
    if not reason or not reason.strip():
        raise ValueError("a service-wide grant needs a written reason")


def _table_resources(table: dynamodb.ITable, index_names: list[str] | None) -> list[str]:
    return [table.table_arn] + [f"{table.table_arn}/index/{i}" for i in index_names or []]


def new_role(scope, role_id: str, assumed_by: iam.IPrincipal, boundary: iam.IManagedPolicy | None = None) -> iam.Role:
    """Role with the shared permissions boundary attached."""
    return iam.Role(scope, role_id, assumed_by=assumed_by, permissions_boundary=boundary)


def grant_tenant_table(
    role: iam.IRole,
    table: dynamodb.ITable,
    actions: list[str],
    index_names: list[str] | None = None,
) -> None:
    """Table access limited to items whose partition key is the caller's user_id."""
    _check(actions)
    role.add_to_principal_policy(
        iam.PolicyStatement(
            actions=actions,
            resources=_table_resources(table, index_names),
            conditions={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": [TENANT]}},
        )
    )


def grant_service_table(
    role: iam.IRole,
    table: dynamodb.ITable,
    actions: list[str],
    reason: str,
    index_names: list[str] | None = None,
) -> None:
    """Table access across all users, for system roles such as the Router."""
    _require_reason(reason)
    _check(actions)
    role.add_to_principal_policy(
        iam.PolicyStatement(actions=actions, resources=_table_resources(table, index_names))
    )


def grant_tenant_objects(role: iam.IRole, bucket: s3.IBucket, actions: list[str], subpath: str = "*") -> None:
    """Object access under `{user_id}/` only, optionally narrowed to a sub path."""
    _check(actions)
    role.add_to_principal_policy(
        iam.PolicyStatement(actions=actions, resources=[bucket.arn_for_objects(f"{TENANT}/{subpath}")])
    )
    role.add_to_principal_policy(
        iam.PolicyStatement(
            actions=["s3:ListBucket"],
            resources=[bucket.bucket_arn],
            conditions={"StringLike": {"s3:prefix": [f"{TENANT}/*"]}},
        )
    )


def grant_service_objects(
    role: iam.IRole, bucket: s3.IBucket, actions: list[str], reason: str, subpath: str = "*"
) -> None:
    """Object access across all users, for system roles such as ingestion."""
    _require_reason(reason)
    _check(actions)
    role.add_to_principal_policy(iam.PolicyStatement(actions=actions, resources=[bucket.arn_for_objects(subpath)]))


def grant_service_list(role: iam.IRole, bucket: s3.IBucket, prefixes: list[str], reason: str) -> None:
    """ListBucket across all users, limited to the given key prefixes."""
    _require_reason(reason)
    role.add_to_principal_policy(
        iam.PolicyStatement(
            actions=["s3:ListBucket"],
            resources=[bucket.bucket_arn],
            conditions={"StringLike": {"s3:prefix": prefixes}},
        )
    )


def new_tenant_role(scope, role_id: str, caller: iam.Role, boundary: iam.IManagedPolicy | None = None) -> iam.Role:
    """Role that `caller` assumes per request with a `user_id` session tag.

    Grant it access with the tenant helpers above. The trust policy only
    accepts sessions that carry exactly one tag, `user_id`, with a value.
    """
    principal = (
        iam.ArnPrincipal(caller.role_arn)
        .with_conditions(
            {
                "StringLike": {"aws:RequestTag/user_id": "?*"},
                "ForAllValues:StringEquals": {"aws:TagKeys": ["user_id"]},
            }
        )
        .with_session_tags()
    )
    role = iam.Role(scope, role_id, assumed_by=principal, permissions_boundary=boundary)
    caller.add_to_principal_policy(
        iam.PolicyStatement(actions=["sts:AssumeRole", "sts:TagSession"], resources=[role.role_arn])
    )
    return role


def grant_key(role: iam.IRole, key: kms.IKey, actions: list[str]) -> None:
    """Use of the one data key. An explicit statement, so the key policy is untouched."""
    _check(actions)
    role.add_to_principal_policy(iam.PolicyStatement(actions=actions, resources=[key.key_arn]))
