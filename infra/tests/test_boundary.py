"""Every action a boundary-bound role is granted must also be allowed by the permissions boundary.

IAM grants only what both the role's policies and its boundary allow, and unit tests never call AWS, so a
missing boundary action only shows up as AccessDenied in production. That happened twice: kms:CreateGrant for
the gateway, then states:SendTaskSuccess for the focus picker's Start button.
"""
from fnmatch import fnmatchcase

import pytest

from stacks.security import BOUNDARY_ACTIONS


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _logical_ref(value):
    """The logical id behind a {"Ref": id} or {"Fn::GetAtt": [id, ...]}, else None."""
    if isinstance(value, dict):
        if "Ref" in value:
            return value["Ref"]
        if "Fn::GetAtt" in value:
            return value["Fn::GetAtt"][0]
    return None


def _allow_actions(document):
    for statement in _as_list((document or {}).get("Statement")):
        if statement.get("Effect") == "Allow":
            yield from _as_list(statement.get("Action"))


def _bounded_role_actions(template_json):
    """(role logical id, action) for every Allow action of every role that has a permissions boundary."""
    resources = template_json.get("Resources", {})
    bounded = {lid for lid, r in resources.items() if r.get("Type") == "AWS::IAM::Role" and r.get("Properties", {}).get("PermissionsBoundary")}
    for lid in bounded:
        for policy in _as_list(resources[lid]["Properties"].get("Policies")):
            for action in _allow_actions(policy.get("PolicyDocument")):
                yield lid, action
    for res in resources.values():
        if res.get("Type") not in ("AWS::IAM::Policy", "AWS::IAM::ManagedPolicy"):
            continue
        props = res.get("Properties", {})
        roles = {_logical_ref(r) for r in _as_list(props.get("Roles"))}
        for lid in roles & bounded:
            for action in _allow_actions(props.get("PolicyDocument")):
                yield lid, action


def _covered(action: str) -> bool:
    return any(fnmatchcase(action.lower(), pattern.lower()) for pattern in BOUNDARY_ACTIONS)


def test_every_bounded_role_action_is_inside_the_boundary(built):
    _, _, templates = built
    missing = sorted(
        {f"{stack}: {role} -> {action}"
         for stack, template in templates.items()
         for role, action in _bounded_role_actions(template.to_json())
         if isinstance(action, str) and not _covered(action)}
    )
    assert not missing, "actions granted to roles but not allowed by the permissions boundary:\n" + "\n".join(missing)


def test_the_check_sees_bounded_roles(built):
    # Guards the test itself: it must find bounded roles and actions to check.
    _, _, templates = built
    pairs = [p for t in templates.values() for p in _bounded_role_actions(t.to_json())]
    assert len({role for role, _ in pairs}) > 10
    assert any(action == "states:StartExecution" for _, action in pairs)


@pytest.mark.parametrize("action", ["states:SendTaskSuccess", "kms:CreateGrant"])
def test_actions_that_failed_in_production_are_in_the_boundary(action):
    assert _covered(action)
