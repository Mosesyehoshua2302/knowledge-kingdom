"""Checks that every data path in a synthesized template is scoped to `user_id`.

Used by the unit tests, so a table, policy or role that skips the tenant scope
fails the build. Exceptions must be listed here with a reason.
"""
import json

TENANT_TAG = "${aws:PrincipalTag/user_id}"

# Tables keyed by something other than user_id. Each must still have a
# user_id GSI so a user's rows can be found and deleted.
TABLE_EXCEPTIONS = {
    "Connections": "WebSocket callbacks arrive with only a connection id. The user_id-index GSI finds a user's sockets.",
}

# Roles that work across all users. Isolation for them is enforced in code.
ROLE_EXCEPTIONS = {
    "KnowledgeBaseRole": "Bedrock ingests every user's documents into one index. Queries filter on user_id and version in agents/shared.",
    "IndexerRole": "Indexes uploads from every user, driven by S3 events. Keys and rows are built from the user id in the object key.",
    "ProvisionRole": "Runs ProvisionSession steps for whichever user started the session. user_id and session_id come from the execution input the indexer built from the S3 key, never from a model. It also queries the Connections table by user_id.",
    "WsHandlerRole": "Stores and removes WebSocket connection rows. Connections is keyed by connection_id, and the user_id comes from the verified Cognito token in the authorizer context.",
    "VoiceRole": "Runs EvaluateAnswer steps for whichever user recorded the answer. user_id and session_id come from the audio object key and the attempt row it matches, never from a model. It reads and writes only the audio, transcripts and tts folders.",
    "GradeRole": "Runs GradeSession steps for whichever user started grading. user_id, session_id and graded_at come from the execution input that start_grade built from the Cognito claims, never from a model. It writes and queries GradingHistory and queries the Connections table by user_id.",
    "DeletionWorkerRole": "Deletes the data of whichever user asked to delete it. user_id comes from the execution input that start_deletion built from the Cognito claims, never from a model. Every query, key and prefix is built from it, and a user id that matches a top-level bucket folder is refused. It lists and deletes across the documents bucket because the prefix is the user id.",
    "GatewayRole": "Serves every user's tool calls. Holds no user data and receives no user_id; queries contain only public technical terms.",
    "WebSearchFunctionRole": "Serves every user's tool calls. Holds no user data and receives no user_id; queries contain only public technical terms.",
    "CleanupRole": "Deletes old resume versions for the user named by the indexer. Prefixes are built from that user id.",
}

# Metadata-only DynamoDB actions. Everything else under dynamodb: touches items.
DYNAMO_METADATA_PREFIXES = ("dynamodb:Describe", "dynamodb:List", "dynamodb:GetShardIterator", "dynamodb:GetRecords")
S3_OBJECT_PREFIXES = ("s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:Abort", "s3:Restore", "s3:Replicate")


def _as_list(value):
    return value if isinstance(value, list) else [value]


def _is_dynamo_data(action: str) -> bool:
    if action == "*":
        return True
    return action.startswith("dynamodb:") and not action.startswith(DYNAMO_METADATA_PREFIXES)


def _is_s3_object(action: str) -> bool:
    return action in ("*", "s3:*") or action.startswith(S3_OBJECT_PREFIXES)


def _matches_exception(logical_id: str, names) -> bool:
    return any(logical_id.startswith(n) for n in names)


def check_tables(template: dict) -> list[str]:
    problems = []
    for logical_id, res in template.get("Resources", {}).items():
        if res["Type"] != "AWS::DynamoDB::Table":
            continue
        props = res["Properties"]
        hash_key = next(k["AttributeName"] for k in props["KeySchema"] if k["KeyType"] == "HASH")
        if hash_key == "user_id":
            continue
        if not _matches_exception(logical_id, TABLE_EXCEPTIONS):
            problems.append(f"{logical_id}: partition key is {hash_key}, not user_id")
            continue
        gsi_keys = [
            k["AttributeName"]
            for g in props.get("GlobalSecondaryIndexes", [])
            for k in g["KeySchema"]
            if k["KeyType"] == "HASH"
        ]
        if "user_id" not in gsi_keys:
            problems.append(f"{logical_id}: exception table has no user_id GSI")
    return problems


def _statement_is_scoped(stmt: dict) -> bool:
    actions = _as_list(stmt.get("Action", []))
    dynamo = any(_is_dynamo_data(a) for a in actions)
    objects = any(_is_s3_object(a) for a in actions)
    if dynamo:
        cond = stmt.get("Condition", {}).get("ForAllValues:StringEquals", {})
        if TENANT_TAG not in _as_list(cond.get("dynamodb:LeadingKeys", [])):
            return False
    if objects:
        for r in _as_list(stmt.get("Resource", [])):
            if TENANT_TAG + "/" not in json.dumps(r):
                return False
    return True


def _policy_owner(res: dict) -> list[str]:
    roles = res["Properties"].get("Roles", [])
    return [r["Ref"] for r in roles if isinstance(r, dict) and "Ref" in r]


def check_policies(template: dict) -> list[str]:
    problems = []
    for logical_id, res in template.get("Resources", {}).items():
        if res["Type"] not in ("AWS::IAM::Policy", "AWS::IAM::ManagedPolicy"):
            continue
        if res["Type"] == "AWS::IAM::ManagedPolicy" and logical_id.startswith("RoleBoundary"):
            # The boundary is a ceiling and grants nothing.
            continue
        owners = _policy_owner(res)
        if owners and all(_matches_exception(o, ROLE_EXCEPTIONS) for o in owners):
            continue
        for stmt in _as_list(res["Properties"]["PolicyDocument"]["Statement"]):
            if stmt.get("Effect") != "Allow":
                continue
            if not _statement_is_scoped(stmt):
                problems.append(f"{logical_id}: {sorted(_as_list(stmt['Action']))} is not scoped to user_id")
    for logical_id, res in template.get("Resources", {}).items():
        if res["Type"] != "AWS::IAM::Role" or _matches_exception(logical_id, ROLE_EXCEPTIONS):
            continue
        for policy in res["Properties"].get("Policies", []):
            for stmt in _as_list(policy["PolicyDocument"]["Statement"]):
                if stmt.get("Effect") == "Allow" and not _statement_is_scoped(stmt):
                    problems.append(f"{logical_id}: inline {sorted(_as_list(stmt['Action']))} is not scoped to user_id")
    return problems


def check_template(template: dict) -> list[str]:
    return check_tables(template) + check_policies(template)
