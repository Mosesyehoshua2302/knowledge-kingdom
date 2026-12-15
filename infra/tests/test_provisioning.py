"""ProvisionSession definition and the provisioning stack's wiring."""
import json
import sys
from pathlib import Path

import pytest
from aws_cdk.assertions import Match

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import asl_runner  # noqa: E402

import tenancy  # noqa: E402
from stacks.provisioning import RETRY_ERRORS, SPECIALISTS  # noqa: E402
from stacks.security import BOUNDARY_ACTIONS  # noqa: E402


def _as_list(v):
    return v if isinstance(v, list) else [v]


@pytest.fixture(scope="module")
def definition(templates):
    return asl_runner.definition_from_template(templates["provisioning"].to_json())


def _walk(machine):
    """Every (name, state) in the machine, branches included."""
    for name, state in machine["States"].items():
        yield name, state
        for branch in state.get("Branches", []):
            yield from _walk(branch)


def _tasks(definition):
    return [(n, s) for n, s in _walk(definition) if s["Type"] == "Task"]


def test_plan_comes_first_then_profile_only_when_needed_then_one_parallel(definition):
    states = definition["States"]
    assert definition["StartAt"] == "PlanTabs"
    assert states["PlanTabs"]["Parameters"]["input.$"] == "$"
    assert states["PlanTabs"]["ResultPath"] == "$.plan"
    assert states["PlanTabs"]["Next"] == "NeedsProfile"
    choice = states["NeedsProfile"]
    assert choice["Choices"] == [{"Variable": "$.plan.profile", "BooleanEquals": True, "Next": "Profile"}]
    assert choice["Default"] == "ReportProfiled"
    assert states["Profile"]["Next"] == "ReportProfiled"
    assert states["ReportProfiled"]["Next"] == "BuildTopics"
    assert states["BuildTopics"]["Next"] == "BuildCompanyAndWait"
    assert states["BuildCompanyAndWait"]["Next"] == "ReleaseFocus"
    assert states["ReleaseFocus"]["Next"] == "BuildFocusTabs"
    assert states["PlanTabs"]["Catch"][0]["Next"] == "MarkAllFailed"
    for name, branches in (("BuildCompanyAndWait", 2), ("BuildFocusTabs", 3)):
        assert states[name]["Type"] == "Parallel"
        assert len(states[name]["Branches"]) == branches


def test_behavioral_builds_in_the_stage_after_company(definition):
    first = [set(b["States"]) for b in definition["States"]["BuildCompanyAndWait"]["Branches"]]
    second = [set(b["States"]) for b in definition["States"]["BuildFocusTabs"]["Branches"]]
    assert any("WriteCompany" in n for n in first)
    assert not any(n & {"AssignBehavioral", "AssignTechnical", "AssignExperience"} for n in first)
    for tab in ("Behavioral", "Technical", "Experience"):
        assert sum(f"Write{tab}" in n for n in second) == 1
    assert not any("WriteCompany" in n for n in second)
def test_the_focus_wait_holds_the_three_tabs_while_company_builds(definition):
    company, wait = definition["States"]["BuildCompanyAndWait"]["Branches"]
    assert wait["StartAt"] == "MarkAwaitingFocus"
    states = wait["States"]
    assert states["MarkAwaitingFocus"]["Parameters"]["plan.$"] == "$.plan"
    assert states["MarkAwaitingFocus"]["ResultPath"] == "$.focus_gate"
    assert states["MarkAwaitingFocus"]["Next"] == "ShouldWaitForFocus"
    gate = states["ShouldWaitForFocus"]
    assert gate["Choices"] == [{"Variable": "$.focus_gate.wait", "BooleanEquals": True, "Next": "WaitForFocus"}]
    assert gate["Default"] == "NoFocusWait"
    waiting = states["WaitForFocus"]
    assert waiting["Resource"].endswith(":lambda:invoke.waitForTaskToken")
    assert waiting["Parameters"]["Payload"]["token.$"] == "$$.Task.Token"
    assert waiting["TimeoutSeconds"] == 7 * 24 * 3600
    assert waiting["ResultPath"] is None
    # A timeout is never retried, and any error ends the wait with the tabs failed.
    assert "States.Timeout" not in waiting["Retry"][0]["ErrorEquals"]
    assert [c["Next"] for c in waiting["Catch"]] == ["ExpireFocus"]
    assert states["ExpireFocus"].get("End") or states["ExpireFocus"]["Catch"][0]["Next"] == "GiveUpExpire"
    assert states["NoFocusWait"].get("End") is True
    assert "WriteCompany" in company["States"]
def test_release_recomputes_the_plan_for_the_three_tabs(definition):
    release = definition["States"]["ReleaseFocus"]
    assert release["ResultPath"] == "$.plan"
    assert release["Parameters"]["plan.$"] == "$.plan"
    assert release["Catch"][0]["Next"] == "MarkAllFailed"


def test_each_tab_is_built_only_when_the_plan_says_so(definition):
    for tab in SPECIALISTS:
        pascal = tab.capitalize()
        choice = next(s for n, s in _walk(definition) if n == f"ShouldBuild{pascal}")
        first = "ReportBriefedBehavioral" if tab == "behavioral" else f"Assign{pascal}"
        assert choice["Choices"] == [{"Variable": f"$.plan.{tab}", "BooleanEquals": True, "Next": first}]
        assert choice["Default"] == f"Skip{pascal}"
def test_experience_runs_the_experience_auditor(definition):
    run = next(s for n, s in _walk(definition) if n == "RunExperience")
    assert run["Parameters"]["agent"] == "experience_auditor"
def test_each_specialist_runs_after_a_router_assign_and_before_a_write(definition):
    for n, state in _walk(definition):
        if not n.startswith("Run"):
            continue
        tab = state["Parameters"]["payload"]["tab"]
        assert state["Parameters"]["agent"] == SPECIALISTS[tab]
        assert state["Parameters"]["payload"]["brief.$"] == "$.assign.brief"
    for tab in SPECIALISTS:
        pascal = tab.capitalize() if "_" not in tab else tab
        assign = next(s for n, s in _walk(definition) if n == f"Assign{pascal}")
        assert assign["Parameters"]["agent"] == "router"
        assert assign["Parameters"]["payload"]["action"] == "assign"
        assert assign["Next"] == f"ReportAssigned{pascal}"
        reported = next(s for n, s in _walk(definition) if n == f"ReportAssigned{pascal}")
        run = next(s for n, s in _walk(definition) if n == f"Run{pascal}")
        generated = next(s for n, s in _walk(definition) if n == f"ReportGenerated{pascal}")
        assert generated["Next"] == f"Write{pascal}"
        if tab == "company":
            assert reported["Next"] == f"Run{pascal}"
            assert run["Next"] == f"ReportGenerated{pascal}"
        else:
            # Batched tabs plan first, and the loop (see test_batch_loop_runs_until_no_batches_are_left) ends at ReportGenerated.
            assert reported["Next"] == f"PlanBatches{pascal}"
            assert run["Next"] == f"Accumulate{pascal}"


def test_batch_loop_runs_until_no_batches_are_left(definition):
    states = dict(_walk(definition))
    for tab in ("Technical", "Behavioral", "Experience"):
        assert states[f"PlanBatches{tab}"]["Next"] == f"Run{tab}"
        assert states[f"PlanBatches{tab}"]["ResultPath"] == "$.batch_state"
        assert states[f"Accumulate{tab}"]["ResultPath"] == "$.batch_state"
        assert states[f"Accumulate{tab}"]["Next"] == f"MoreBatches{tab}"
        more = states[f"MoreBatches{tab}"]
        assert more["Type"] == "Choice"
        assert more["Choices"] == [{"Variable": "$.batch_state.more", "BooleanEquals": True, "Next": f"ReportBatch{tab}"}]
        assert more["Default"] == f"ReportGenerated{tab}"
        assert states[f"ReportBatch{tab}"]["Next"] == f"Run{tab}"
        assert states[f"Run{tab}"]["Parameters"]["payload"]["batch.$"] == "$.batch_state.batch"
        # One WriteTab, after the loop, with every card.
        assert states[f"Write{tab}"]["Parameters"]["result"]["cards.$"] == "$.batch_state.cards"
    assert "PlanBatchesCompany" not in states


def test_progress_reports_never_fail_the_run_or_mark_a_tab_failed(definition):
    reports = [(n, s) for n, s in _walk(definition) if n.startswith("Report")]
    assert {n for n, _ in reports} >= {"ReportProfiled", "ReportBriefedBehavioral"} | {
        f"Report{stage}{tab.capitalize()}" for stage in ("Assigned", "Generated") for tab in SPECIALISTS
    }
    for name, state in reports:
        assert state["Resource"].startswith("ReportProgressFn") or "ReportProgressFn" in json.dumps(state), name
        assert state["ResultPath"] is None, name
        # The catch skips to the state the report would have gone to anyway.
        assert [c["Next"] for c in state["Catch"]] == [state["Next"]], name
        assert not state["Catch"][0]["Next"].startswith("MarkFailed"), name
    profiled = definition["States"]["ReportProfiled"]["Parameters"]
    assert sorted(profiled["tabs"]) == sorted(SPECIALISTS) and profiled["plan.$"] == "$.plan"
    for name, state in reports:
        assert state["Parameters"]["user_id.$"] == "$.user_id"
        assert state["Parameters"]["session_id.$"] == "$.session_id"


def test_every_task_has_a_catch(definition):
    tasks = _tasks(definition)
    assert len(tasks) >= 12
    for name, state in tasks:
        assert state.get("Catch"), name
        assert all(c["ErrorEquals"] == ["States.ALL"] for c in state["Catch"]), name


def test_retry_only_covers_throttling_and_timeouts(definition):
    for name, state in _tasks(definition):
        retries = state.get("Retry", [])
        assert len(retries) == 1, name
        rule = retries[0]
        # The focus wait is the one task whose timeout is final: the user did not answer.
        assert rule["ErrorEquals"] == [e for e in RETRY_ERRORS if e != "States.Timeout" or name != "WaitForFocus"]
        assert "States.ALL" not in rule["ErrorEquals"]
        assert rule["MaxAttempts"] == 2
        assert rule["BackoffRate"] == 2


def test_every_task_has_a_timeout(definition):
    for name, state in _tasks(definition):
        assert state["TimeoutSeconds"] > 0, name


def test_a_failed_branch_ends_without_failing_the_parallel(definition):
    for stage in ("BuildCompanyAndWait", "BuildFocusTabs"):
        for branch in definition["States"][stage]["Branches"]:
            fails = [n for n, s in branch["States"].items() if s["Type"] == "Fail"]
            assert fails == []
    for name, state in _walk(definition):
        if name.startswith("MarkFailed"):
            assert state["Parameters"]["status"] == "failed"
            assert state["Catch"][0]["Next"].startswith("GiveUp")


def test_a_failed_tab_marks_only_itself_and_the_branch_goes_on(definition):
    states = definition["States"]["BuildCompanyAndWait"]["Branches"][0]["States"]
    assert states["MarkFailedCompany"]["Parameters"]["tabs"] == ["company"]
    assert states["MarkFailedCompany"]["Catch"][0]["Next"] == "GiveUpCompany"
    assert states["GiveUpCompany"].get("End") is True
    behavioral = next(b for b in definition["States"]["BuildFocusTabs"]["Branches"] if "WriteBehavioral" in b["States"])
    assert behavioral["States"]["MarkFailedBehavioral"]["Parameters"]["tabs"] == ["behavioral"]
    for name, state in _walk(definition):
        if name.startswith("MarkFailed"):
            assert len(state["Parameters"]["tabs"]) == 1, name


def test_profile_failure_marks_all_four_tabs_then_fails(definition):
    mark = definition["States"]["MarkAllFailed"]
    assert sorted(mark["Parameters"]["tabs"]) == ["behavioral", "company", "experience", "technical"]
    assert definition["States"][mark["Next"]]["Type"] == "Fail"
    assert definition["States"]["Profile"]["Catch"][0]["Next"] == "MarkAllFailed"


def test_scope_ids_come_from_the_execution_input_only(definition):
    for name, state in _tasks(definition):
        params = state["Parameters"]
        payload = params.get("payload", params.get("Payload", params))
        assert payload["user_id.$"] == "$.user_id", name
        assert payload["session_id.$"] == "$.session_id", name


def test_state_machine_logs_everything_to_an_encrypted_group_and_traces(templates):
    t = templates["provisioning"]
    machine = next(iter(t.find_resources("AWS::StepFunctions::StateMachine").values()))["Properties"]
    assert machine["TracingConfiguration"] == {"Enabled": True}
    config = machine["LoggingConfiguration"]
    assert config["Level"] == "ALL" and config["IncludeExecutionData"] is True
    t.has_resource_properties("AWS::Logs::LogGroup", {"KmsKeyId": Match.any_value()})


def test_twelve_functions_share_the_provision_role(templates):
    t = templates["provisioning"]
    functions = t.find_resources("AWS::Lambda::Function")
    assert len(functions) == 12
    roles = {json.dumps(f["Properties"]["Role"], sort_keys=True) for f in functions.values()}
    assert len(roles) == 1
    handlers = sorted(f["Properties"]["Handler"] for f in functions.values())
    assert handlers == [
        "provisioning.handlers.accumulate_batch",
        "provisioning.handlers.build_topics",
        "provisioning.handlers.expire_focus",
        "provisioning.handlers.invoke_agent",
        "provisioning.handlers.mark_awaiting_focus",
        "provisioning.handlers.mark_tab",
        "provisioning.handlers.plan_batches",
        "provisioning.handlers.plan_tabs",
        "provisioning.handlers.release_focus",
        "provisioning.handlers.report_progress",
        "provisioning.handlers.store_focus_token",
        "provisioning.handlers.write_tab",
    ]


def test_invoke_env_lists_the_deployed_runtimes(templates):
    functions = templates["provisioning"].find_resources("AWS::Lambda::Function")
    fn = next(f for f in functions.values() if f["Properties"]["Handler"].endswith("invoke_agent"))
    text = json.dumps(fn["Properties"]["Environment"]["Variables"]["AGENT_RUNTIME_ARNS"])
    for name in ("profiler", "router", "experience_auditor", "technical", "behavioral", "company_researcher"):
        assert f'\\"{name}\\"' in text


def test_provision_role_can_invoke_runtimes_and_manage_connections(templates):
    statements = [
        stmt
        for res in templates["provisioning"].find_resources("AWS::IAM::Policy").values()
        for stmt in _as_list(res["Properties"]["PolicyDocument"]["Statement"])
    ]
    actions = {a for s in statements for a in _as_list(s["Action"])}
    assert {"bedrock-agentcore:InvokeAgentRuntime", "execute-api:ManageConnections"} <= actions
    for action in actions:
        assert action in BOUNDARY_ACTIONS or f"{action.split(':')[0]}:*" in BOUNDARY_ACTIONS, action


def test_provision_role_is_a_listed_tenancy_exception():
    assert "ProvisionRole" in tenancy.ROLE_EXCEPTIONS
    assert tenancy.ROLE_EXCEPTIONS["ProvisionRole"].strip()


def test_every_role_has_the_boundary(templates):
    for lid, res in templates["provisioning"].find_resources("AWS::IAM::Role").items():
        assert "PermissionsBoundary" in res["Properties"], lid


def _indexer(template):
    return next(
        f for f in template.find_resources("AWS::Lambda::Function").values()
        if f["Properties"]["Handler"].endswith("index_document")
    )
def _start_statements(template):
    return [
        stmt
        for res in template.find_resources("AWS::IAM::Policy").values()
        for stmt in _as_list(res["Properties"]["PolicyDocument"]["Statement"])
        if "states:StartExecution" in _as_list(stmt["Action"])
    ]
def test_committed_config_lets_the_indexer_start_provisioning(templates):
    from conftest import base_context

    assert base_context()["provision_on_index"] is True
    t = templates["ingestion"]
    env = _indexer(t)["Properties"]["Environment"]["Variables"]
    assert "PROVISION_STATE_MACHINE_ARN" in env
    assert "ProvisionSession" in json.dumps(env["PROVISION_STATE_MACHINE_ARN"])
    statements = _start_statements(t)
    assert len(statements) == 1 and statements[0]["Action"] == "states:StartExecution"
    assert "ProvisionSession" in json.dumps(statements[0]["Resource"])


def test_flag_off_keeps_the_indexer_from_starting_provisioning():
    from aws_cdk.assertions import Template
    from conftest import ENV, make_app
    from stacks import build_app

    for value in (False, "false"):
        stacks = build_app(make_app(provision_on_index=value), env=ENV, nag=False)
        t = Template.from_stack(stacks["ingestion"])
        assert "PROVISION_STATE_MACHINE_ARN" not in _indexer(t)["Properties"]["Environment"]["Variables"]
        assert _start_statements(t) == []


def test_progress_function_uses_the_report_handler_and_the_provision_role(templates):
    fns = templates["provisioning"].find_resources("AWS::Lambda::Function")
    fn = next(f for lid, f in fns.items() if lid.startswith("ReportProgressFn"))
    assert fn["Properties"]["Handler"] == "provisioning.handlers.report_progress"
    assert "ProvisionRole" in json.dumps(fn["Properties"]["Role"])
def test_state_machine_arn_is_exported_either_way(templates):
    outputs = templates["provisioning"].to_json().get("Outputs", {})
    assert any("ProvisionSession" in json.dumps(o["Value"]) for o in outputs.values())
def test_flag_on_lets_the_indexer_start_only_this_state_machine():
    from aws_cdk.assertions import Template
    from conftest import ENV, make_app
    from stacks import build_app
    for value in (True, "true"):
        stacks = build_app(make_app(provision_on_index=value), env=ENV, nag=False)
        t = Template.from_stack(stacks["ingestion"])
        assert "PROVISION_STATE_MACHINE_ARN" in _indexer(t)["Properties"]["Environment"]["Variables"]
        statements = _start_statements(t)
        assert len(statements) == 1
        assert statements[0]["Action"] == "states:StartExecution"
        assert statements[0]["Resource"] != "*"
def test_flag_parsing():
    from config import _flag
    assert [_flag(v) for v in (True, "true", "1", "on", "yes")] == [True] * 5
    assert [_flag(v) for v in (False, "false", "0", "", None)] == [False] * 5
def _statements(template, role_prefix):
    out = []
    for lid, res in template.find_resources("AWS::IAM::Policy").items():
        roles = [r.get("Ref", "") for r in res["Properties"].get("Roles", []) if isinstance(r, dict)]
        if any(r.startswith(role_prefix) for r in roles):
            out += _as_list(res["Properties"]["PolicyDocument"]["Statement"])
    return out
def test_focus_route_is_read_only_with_its_own_tenant_role(templates):
    t = templates["api"]
    methods = t.find_resources("AWS::ApiGateway::Method")
    gets = [m for m in methods.values() if m["Properties"]["HttpMethod"] == "GET" and "GetFocusFn" in json.dumps(m["Properties"]["Integration"])]
    assert len(gets) == 1 and gets[0]["Properties"]["AuthorizationType"] == "COGNITO_USER_POOLS"
    tenant = _statements(t, "FocusReadTenantRole")
    dynamo = [s for s in tenant if any(a.startswith("dynamodb:") for a in _as_list(s["Action"]))]
    assert [_as_list(s["Action"]) for s in dynamo] == [["dynamodb:GetItem"]]
    assert dynamo[0]["Condition"]["ForAllValues:StringEquals"]["dynamodb:LeadingKeys"] == [tenancy.TENANT_TAG]
    fn = next(f for lid, f in t.find_resources("AWS::Lambda::Function").items() if lid.startswith("GetFocusFn"))
    assert fn["Properties"]["Handler"] == "provisioning.handlers.get_focus"
def test_patch_role_can_release_a_waiting_build_and_start_a_rebuild_and_nothing_else_on_step_functions(templates):
    statements = _statements(templates["api"], "SessionPatchRole")
    states = [s for s in statements if any(a.startswith("states:") for a in _as_list(s["Action"]))]
    # The action has no resource type (AWS Service Authorization Reference), so the resource is "*".
    by_action = {tuple(_as_list(s["Action"])): s["Resource"] for s in states}
    assert set(by_action) == {("states:SendTaskSuccess",), ("states:StartExecution",)}
    assert by_action[("states:SendTaskSuccess",)] == "*"
    # A rebuild starts one run of ProvisionSession, so the grant names that machine only.
    assert "ProvisionSession" in json.dumps(by_action[("states:StartExecution",)]) and by_action[("states:StartExecution",)] != "*"
def test_patch_route_and_websocket_handlers_are_wired(templates):
    api = templates["api"]
    methods = api.find_resources("AWS::ApiGateway::Method")
    patch = [m for m in methods.values() if m["Properties"]["HttpMethod"] == "PATCH"]
    assert len(patch) == 1 and patch[0]["Properties"]["Integration"]["Type"] == "AWS_PROXY"
    api.resource_count_is("AWS::ApiGatewayV2::Integration", 2)
    assert not any(i["Properties"]["IntegrationType"] == "MOCK" for i in api.find_resources("AWS::ApiGatewayV2::Integration").values())


# Technical validation (spec 6.1): three extra states, built only when `technical_validation` is true.
VALIDATION_STATES = ("ReportValidating", "ValidateTechnical", "ApplyValidation", "MarkTechnicalUnverified", "GiveUpUnverified")


@pytest.fixture(scope="module")
def validating():
    from aws_cdk.assertions import Template
    from conftest import ENV, make_app
    from stacks import build_app

    stacks = build_app(make_app(technical_validation=True), env=ENV, nag=True)
    template = Template.from_stack(stacks["provisioning"])
    return template, asl_runner.definition_from_template(template.to_json())


def test_validation_off_has_none_of_the_validation_states(templates, definition):
    names = {n for n, _ in _walk(definition)}
    assert not names & set(VALIDATION_STATES)
    # 30 minutes of building plus the 7 day wait for the user's focus pick.
    assert definition["TimeoutSeconds"] == 1800 + 7 * 24 * 3600
    fns = templates["provisioning"].find_resources("AWS::Lambda::Function")
    assert not [lid for lid in fns if lid.startswith(("InvokeValidationFn", "ApplyValidationFn"))]


def test_validation_on_runs_after_the_tab_is_written(validating):
    _, definition = validating
    states = {n: s for n, s in _walk(definition)}
    assert states["WriteTechnical"]["Next"] == "ReportValidating"
    assert states["ReportValidating"]["Next"] == "ValidateTechnical"
    assert states["ValidateTechnical"]["Next"] == "ApplyValidation"
    assert states["ApplyValidation"].get("End") is True
    assert states["ReportValidating"]["Parameters"]["stage"] == "validating"
    validate = states["ValidateTechnical"]
    assert validate["Parameters"]["agent"] == "technical"
    assert validate["Parameters"]["payload"]["action"] == "validate"
    assert validate["ResultPath"] == "$.validation"
    assert states["ApplyValidation"]["Parameters"]["result.$"] == "$.validation"


def test_validation_failure_marks_cards_unverified_and_never_fails_the_tab(validating):
    _, definition = validating
    states = {n: s for n, s in _walk(definition)}
    for name in ("ValidateTechnical", "ApplyValidation"):
        assert [c["Next"] for c in states[name]["Catch"]] == ["MarkTechnicalUnverified"], name
    assert states["ReportValidating"]["Catch"][0]["Next"] == "ValidateTechnical"
    marker = states["MarkTechnicalUnverified"]
    assert marker["Parameters"]["unverified"] is True
    assert marker["Catch"][0]["Next"] == "GiveUpUnverified"
    # Nothing in the validation states goes to MarkFailedTechnical, so the tab stays ready.
    for name in VALIDATION_STATES:
        assert "MarkFailedTechnical" not in json.dumps(states[name]), name


def test_validation_timeouts_and_retries(validating):
    template, definition = validating
    states = {n: s for n, s in _walk(definition)}
    assert states["ValidateTechnical"]["TimeoutSeconds"] == 870
    assert states["ApplyValidation"]["TimeoutSeconds"] == 100
    # A run that timed out is not repeated: it spends search credits.
    assert "States.Timeout" not in states["ValidateTechnical"]["Retry"][0]["ErrorEquals"]
    assert definition["TimeoutSeconds"] == 3600 + 7 * 24 * 3600
    fns = template.find_resources("AWS::Lambda::Function")
    validate_fn = next(f for lid, f in fns.items() if lid.startswith("InvokeValidationFn"))
    apply_fn = next(f for lid, f in fns.items() if lid.startswith("ApplyValidationFn"))
    assert validate_fn["Properties"]["Timeout"] == 900
    assert validate_fn["Properties"]["Handler"] == "provisioning.handlers.invoke_agent"
    assert apply_fn["Properties"]["Timeout"] == 120
    assert apply_fn["Properties"]["Handler"] == "provisioning.handlers.apply_validation"
    # The task times out before the function does, and the function is at the 15 minute Lambda limit.
    assert states["ValidateTechnical"]["TimeoutSeconds"] < validate_fn["Properties"]["Timeout"] <= 900


def test_validation_adds_no_permissions(templates, validating):
    def actions(t):
        out = set()
        for res in t.find_resources("AWS::IAM::Policy").values():
            for s in res["Properties"]["PolicyDocument"]["Statement"]:
                out.update(s["Action"] if isinstance(s["Action"], list) else [s["Action"]])
        return out

    assert actions(validating[0]) == actions(templates["provisioning"])


def test_snapshot_with_validation_on(validating):
    """The services tests run this definition against stub agents. UPDATE_SNAPSHOTS=1 rewrites it."""
    import os
    import re

    path = Path(__file__).parent / "snapshots" / "provisioning_validation.json"
    text = re.sub(r'"[0-9a-f]{64}\.zip"', '"ASSET.zip"', json.dumps(validating[0].to_json()))
    current = json.loads(text)
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not path.exists():
        path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    assert current == json.loads(path.read_text())
