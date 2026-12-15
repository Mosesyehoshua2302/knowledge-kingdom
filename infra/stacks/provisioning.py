"""ProvisionSession: the Step Functions flow that builds a session's four tabs (spec 04).

Also holds the shared Lambda asset for services/provisioning, which the API
stack reuses for the mode change and the WebSocket handlers.
"""
import hashlib
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

import iam_helpers
from bundling import LocalBundler
from config import Config
from nag import acknowledge

REPO = Path(__file__).resolve().parents[2]
SERVICE_DIR = REPO / "services" / "provisioning"
SHARED_DIR = REPO / "agents" / "shared"
# ApplyValidation reuses the merge in agents/technical/validation.py, so that package ships too.
TECHNICAL_DIR = REPO / "agents" / "technical"
RUNTIME = lambda_.Runtime.PYTHON_3_12

TABS = ("technical", "behavioral", "experience", "company")
BATCHED_TABS = ("technical", "behavioral", "experience")
# Tab -> agent that writes its cards. Company runs first because Behavioral needs its brief.
SPECIALISTS = {
    "technical": "technical",
    "behavioral": "behavioral",
    "experience": "experience_auditor",
    "company": "company_researcher",
}
# Only these errors are retried, twice. Anything else goes straight to the Catch.
RETRY_ERRORS = [
    "Lambda.TooManyRequestsException",
    "Lambda.ServiceException",
    "Lambda.AWSLambdaException",
    "States.Timeout",
]
LAMBDA_TIMEOUT = cdk.Duration.seconds(300)
AGENT_TASK_TIMEOUT = cdk.Duration.seconds(330)
QUICK_TASK_TIMEOUT = cdk.Duration.seconds(60)

# Technical validation (spec 6, only built when the `technical_validation` context key is true).
# Limits read from the AgentCore quotas page (runtime and gateway requests time out after 15
# minutes, not adjustable) and the Lambda limit of 15 minutes. See coder-notes.md and README.md.
# A run is at most VALIDATION_MAX_CALLS (120) model and tool calls for the whole tab, four cards at a
# time, so it normally takes a few minutes. The invoking Lambda gets the full 15 minutes and the
# task times out a little earlier, so Step Functions gives up before Lambda is cut off.
VALIDATE_LAMBDA_TIMEOUT = cdk.Duration.seconds(900)
VALIDATE_TASK_TIMEOUT = cdk.Duration.seconds(870)
APPLY_LAMBDA_TIMEOUT = cdk.Duration.seconds(120)
APPLY_TASK_TIMEOUT = cdk.Duration.seconds(100)
# Tab build, then up to 14.5 minutes of validation in the same execution. 30 minutes stays when validation is off.
# The build can also wait up to FOCUS_WAIT_TIMEOUT for the user's focus pick (spec 10), so both limits grow by that.
FOCUS_WAIT_TIMEOUT = cdk.Duration.days(7)
STATE_MACHINE_TIMEOUT = cdk.Duration.minutes(30).plus(FOCUS_WAIT_TIMEOUT)
STATE_MACHINE_TIMEOUT_VALIDATING = cdk.Duration.minutes(60).plus(FOCUS_WAIT_TIMEOUT)
# A validate run is expensive (search credits, model calls), so a timeout is not retried.
VALIDATE_RETRY_ERRORS = [e for e in RETRY_ERRORS if e != "States.Timeout"]


def _source_hash() -> str:
    """Hash of the package and agents/shared, so a change to either makes a new asset."""
    digest = hashlib.sha256()
    for root in (SERVICE_DIR, SHARED_DIR, TECHNICAL_DIR):
        for path in sorted(root.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and "tests" not in path.relative_to(root).parts:
                digest.update(str(path.relative_to(root.parent)).encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


def provisioning_code() -> lambda_.Code:
    """One asset for every provisioning function. Handlers are `provisioning.handlers.<name>`.
    Tests skip bundling (`aws:cdk:bundling-stacks: []`), so they hash the source only.
    """
    bundler = LocalBundler(
        SERVICE_DIR / "requirements.txt",
        trees={"provisioning": SERVICE_DIR, "agents/shared": SHARED_DIR, "agents/technical": TECHNICAL_DIR},
        files={"agents/__init__.py": ""},
    )
    return lambda_.Code.from_asset(
        str(SERVICE_DIR),
        asset_hash_type=cdk.AssetHashType.CUSTOM,
        asset_hash=_source_hash(),
        bundling=cdk.BundlingOptions(image=RUNTIME.bundling_image, local=bundler, command=["false"]),
    )


def provisioning_function(
    scope, fn_id: str, handler: str, role: iam.Role, env: dict, timeout: cdk.Duration, memory: int = 512
) -> lambda_.Function:
    log_group = logs.LogGroup(scope, f"{fn_id}Logs", retention=logs.RetentionDays.ONE_MONTH)
    log_group.grant_write(role)
    fn = lambda_.Function(
        scope,
        fn_id,
        runtime=RUNTIME,
        architecture=lambda_.Architecture.ARM_64,
        code=provisioning_code(),
        handler=f"provisioning.handlers.{handler}",
        role=role,
        environment=env,
        timeout=timeout,
        memory_size=memory,
        log_group=log_group,
    )
    acknowledge(
        fn,
        "AwsSolutions-L1",
        "Python 3.12 is the project runtime (specs/README.md assumptions). Move all functions together when that changes.",
    )
    return fn


class ProvisioningStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        session_state: dynamodb.ITable,
        connections: dynamodb.ITable,
        ws_api_id: str,
        ws_stage: str,
        runtime_arns: dict[str, str],
        boundary: iam.IManagedPolicy,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self._build_functions(cfg, session_state, connections, ws_api_id, ws_stage, runtime_arns, key, boundary)
        self._build_state_machine(cfg, key, boundary)

    # Lambdas and their role

    def _build_functions(self, cfg, session_state, connections, ws_api_id, ws_stage, runtime_arns, key, boundary) -> None:
        role = iam_helpers.new_role(self, "ProvisionRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        reason = "Runs for whichever user started the session. user_id and session_id come from the execution input, never from a model."
        iam_helpers.grant_service_table(role, session_state, ["dynamodb:GetItem", "dynamodb:UpdateItem"], reason)
        iam_helpers.grant_service_table(
            role,
            connections,
            ["dynamodb:Query", "dynamodb:DeleteItem"],
            "Finds one user's open sockets through the user_id-index GSI and removes dead ones.",
            index_names=["user_id-index"],
        )
        iam_helpers.grant_key(role, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["execute-api:ManageConnections"],
                resources=[f"arn:{self.partition}:execute-api:{self.region}:{self.account}:{ws_api_id}/{ws_stage}/POST/@connections/*"],
            )
        )
        arns = list(runtime_arns.values())
        role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["bedrock-agentcore:InvokeAgentRuntime"],
                # The runtime itself and its endpoints (DEFAULT is the one used). Not verified against AWS.
                resources=arns + [f"{arn}/runtime-endpoint/*" for arn in arns],
            )
        )
        acknowledge(
            role,
            "AwsSolutions-IAM5",
            "Log grants end in ':*' because Lambda names the streams. '@connections/*' is the WebSocket callback path for any "
            "connection id. The runtime-endpoint/* grant covers the endpoints of the listed runtimes only.",
        )
        env = {
            "SESSION_TABLE": session_state.table_name,
            "CONNECTIONS_TABLE": connections.table_name,
            "WS_ENDPOINT": f"https://{ws_api_id}.execute-api.{self.region}.{self.url_suffix}/{ws_stage}",
            "AGENT_RUNTIME_ARNS": self.to_json_string(runtime_arns),
        }
        self.role = role
        self.invoke_agent = provisioning_function(self, "InvokeAgentFn", "invoke_agent", role, env, LAMBDA_TIMEOUT)
        self.mark_tab = provisioning_function(self, "MarkTabFn", "mark_tab", role, env, cdk.Duration.seconds(30), 256)
        self.write_tab = provisioning_function(self, "WriteTabFn", "write_tab", role, env, cdk.Duration.seconds(30), 256)
        self.plan_tabs = provisioning_function(self, "PlanTabsFn", "plan_tabs", role, env, cdk.Duration.seconds(30), 256)
        # Pure helpers for the batch loop (spec 10): they only reshape the state the machine carries.
        self.plan_batches = provisioning_function(self, "PlanBatchesFn", "plan_batches", role, env, cdk.Duration.seconds(30), 256)
        self.accumulate_batch = provisioning_function(
            self, "AccumulateBatchFn", "accumulate_batch", role, env, cdk.Duration.seconds(30), 256
        )
        self.build_topics = provisioning_function(self, "BuildTopicsFn", "build_topics", role, env, cdk.Duration.seconds(30), 256)
        quick = cdk.Duration.seconds(30)
        self.mark_awaiting_focus = provisioning_function(self, "MarkAwaitingFocusFn", "mark_awaiting_focus", role, env, quick, 256)
        self.store_focus_token = provisioning_function(self, "StoreFocusTokenFn", "store_focus_token", role, env, quick, 256)
        self.release_focus = provisioning_function(self, "ReleaseFocusFn", "release_focus", role, env, quick, 256)
        self.expire_focus = provisioning_function(self, "ExpireFocusFn", "expire_focus", role, env, quick, 256)
        self.report_progress = provisioning_function(
            self, "ReportProgressFn", "report_progress", role, env, cdk.Duration.seconds(30), 256
        )
        if cfg.technical_validation:
            # Same handler as InvokeAgentFn with the longer timeout the validate action needs.
            self.invoke_validation = provisioning_function(
                self, "InvokeValidationFn", "invoke_agent", role, env, VALIDATE_LAMBDA_TIMEOUT
            )
            self.apply_validation = provisioning_function(
                self, "ApplyValidationFn", "apply_validation", role, env, APPLY_LAMBDA_TIMEOUT, 256
            )

    # State machine

    def _invoke(
        self, state_id: str, fn: lambda_.IFunction, payload: dict, result_path: str, timeout, retry_errors=None
    ) -> tasks.LambdaInvoke:
        """Task that returns the Lambda result as is, so the ASL stays plain."""
        task = tasks.LambdaInvoke(
            self,
            state_id,
            lambda_function=fn,
            payload=sfn.TaskInput.from_object(payload),
            payload_response_only=True,
            retry_on_service_exceptions=False,
            result_path=result_path,
            task_timeout=sfn.Timeout.duration(timeout),
        )
        task.add_retry(
            errors=retry_errors or RETRY_ERRORS, max_attempts=2, backoff_rate=2, interval=cdk.Duration.seconds(2)
        )
        return task

    def _build_state_machine(self, cfg: Config, key: kms.IKey, boundary) -> None:
        ids = {"user_id": sfn.JsonPath.string_at("$.user_id"), "session_id": sfn.JsonPath.string_at("$.session_id")}

        def mark(state_id: str, status: str, tabs: tuple[str, ...]) -> tasks.LambdaInvoke:
            task = tasks.LambdaInvoke(
                self,
                state_id,
                lambda_function=self.mark_tab,
                payload=sfn.TaskInput.from_object({**ids, "status": status, "tabs": list(tabs)}),
                payload_response_only=True,
                retry_on_service_exceptions=False,
                result_path=sfn.JsonPath.DISCARD,
                task_timeout=sfn.Timeout.duration(QUICK_TASK_TIMEOUT),
            )
            task.add_retry(errors=RETRY_ERRORS, max_attempts=2, backoff_rate=2, interval=cdk.Duration.seconds(2))
            return task

        def report(state_id: str, stage: str, **target) -> tasks.LambdaInvoke:
            """Record a finished stage. It never stops the run: the handler swallows its own errors and
            a Lambda-level failure is caught and the run goes on to the next state."""
            task = tasks.LambdaInvoke(
                self,
                state_id,
                lambda_function=self.report_progress,
                payload=sfn.TaskInput.from_object({**ids, "stage": stage, **target}),
                payload_response_only=True,
                retry_on_service_exceptions=False,
                result_path=sfn.JsonPath.DISCARD,
                task_timeout=sfn.Timeout.duration(QUICK_TASK_TIMEOUT),
            )
            task.add_retry(errors=RETRY_ERRORS, max_attempts=2, backoff_rate=2, interval=cdk.Duration.seconds(2))
            return task

        def chain_reports(tasks_in_order: list) -> sfn.IChainable:
            """Link states in order. A report state that fails moves on to the state after it."""
            for here, after in zip(tasks_in_order, tasks_in_order[1:]):
                here.next(after)
                if getattr(here, "is_report", False):
                    here.add_catch(after, errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
            return sfn.Chain.start(tasks_in_order[0])

        def unverified_marker() -> tasks.LambdaInvoke:
            """Where a failed ValidateTechnical or ApplyValidation goes: keep the generated cards, mark them unverified."""
            task = tasks.LambdaInvoke(
                self,
                "MarkTechnicalUnverified",
                lambda_function=self.apply_validation,
                payload=sfn.TaskInput.from_object({**ids, "unverified": True}),
                payload_response_only=True,
                retry_on_service_exceptions=False,
                result_path=sfn.JsonPath.DISCARD,
                task_timeout=sfn.Timeout.duration(APPLY_TASK_TIMEOUT),
            )
            task.add_retry(errors=RETRY_ERRORS, max_attempts=2, backoff_rate=2, interval=cdk.Duration.seconds(2))
            return task

        def step(tab: str) -> tuple[list[tasks.LambdaInvoke], sfn.IChainable]:
            """Assign (Router brief), run the specialist (in batches for three tabs), write the cards.
            Progress is reported between them. Returns every task (for the Catch rules) and the linked chain."""
            pascal = "".join(p.capitalize() for p in tab.split("_"))
            assign = self._invoke(
                f"Assign{pascal}",
                self.invoke_agent,
                {"agent": "router", "payload": {**ids, "action": "assign", "tab": tab}},
                "$.assign",
                AGENT_TASK_TIMEOUT,
            )
            # Technical, Behavioral and Experience build in batches of at most 12 (spec 10). One batch is the
            # same states with one pass through the loop. Company has no card count and runs once.
            batched = tab in BATCHED_TABS
            run_payload = {**ids, "tab": tab, "brief": sfn.JsonPath.object_at("$.assign.brief")}
            if batched:
                run_payload["batch"] = sfn.JsonPath.object_at("$.batch_state.batch")
            run = self._invoke(
                f"Run{pascal}",
                self.invoke_agent,
                {"agent": SPECIALISTS[tab], "payload": run_payload},
                "$.result",
                AGENT_TASK_TIMEOUT,
            )
            if batched:
                written = {"cards": sfn.JsonPath.list_at("$.batch_state.cards")}
                if tab == "technical":
                    written["backup_cards"] = sfn.JsonPath.list_at("$.batch_state.backups")
            else:
                written = sfn.JsonPath.object_at("$.result")
            write = self._invoke(
                f"Write{pascal}",
                self.write_tab,
                {**ids, "tab": tab, "result": written},
                "$.write",
                QUICK_TASK_TIMEOUT,
            )
            if tab == "technical" and cfg.technical_validation:
                # The tab is ready after WriteTechnical. These three states check the cards in the background.
                validating = report("ReportValidating", "validating", tab=tab)
                validating.is_report = True
                validate = self._invoke(
                    "ValidateTechnical",
                    self.invoke_validation,
                    {"agent": "technical", "payload": {**ids, "tab": tab, "action": "validate"}},
                    "$.validation",
                    VALIDATE_TASK_TIMEOUT,
                    VALIDATE_RETRY_ERRORS,
                )
                apply = self._invoke(
                    "ApplyValidation",
                    self.apply_validation,
                    {**ids, "result": sfn.JsonPath.object_at("$.validation")},
                    "$.applied",
                    APPLY_TASK_TIMEOUT,
                )
                validate.on_error = apply.on_error = True
                tail = [validating, validate, apply]
            else:
                tail = []
            assigned = report(f"ReportAssigned{pascal}", "assigned", tab=tab)
            generated = report(f"ReportGenerated{pascal}", "generated", tab=tab)
            for r in (assigned, generated):
                r.is_report = True
            # Behavioral waits for the company brief, so it also reports when the brief is in.
            head = [assign, assigned]
            if tab == "behavioral":
                briefed = report(f"ReportBriefed{pascal}", "briefed", tab=tab)
                briefed.is_report = True
                head = [briefed, *head]
            if not batched:
                states = [*head, run, generated, write, *tail]
                return states, chain_reports(states)
            plan_batches = self._invoke(
                f"PlanBatches{pascal}",
                self.plan_batches,
                {**ids, "brief": sfn.JsonPath.object_at("$.assign.brief")},
                "$.batch_state",
                QUICK_TASK_TIMEOUT,
            )
            accumulate = self._invoke(
                f"Accumulate{pascal}",
                self.accumulate_batch,
                {
                    **ids,
                    "brief": sfn.JsonPath.object_at("$.assign.brief"),
                    "batch_state": sfn.JsonPath.object_at("$.batch_state"),
                    "result": sfn.JsonPath.object_at("$.result"),
                },
                "$.batch_state",
                QUICK_TASK_TIMEOUT,
            )
            # Sent between batches only, so the percent stays under the 85 that ReportGenerated writes.
            batch_report = report(
                f"ReportBatch{pascal}",
                "batch",
                tab=tab,
                done=sfn.JsonPath.number_at("$.batch_state.index"),
                total=sfn.JsonPath.number_at("$.batch_state.total"),
            )
            batch_report.is_report = True
            more = sfn.Choice(self, f"MoreBatches{pascal}")
            more.when(sfn.Condition.boolean_equals("$.batch_state.more", True), batch_report).otherwise(generated)
            batch_report.next(run)
            batch_report.add_catch(run, errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
            loop = [*head, plan_batches, run, accumulate]
            chain_reports(loop)
            accumulate.next(more)
            chain_reports([generated, write, *tail])
            return [*loop, batch_report, generated, write, *tail], sfn.Chain.start(loop[0])

        def branch(tab_names: tuple[str, ...]) -> sfn.IChainable:
            """Tabs run one after another in the same branch. A tab the plan skipped (already
            ready) is passed over. A failure marks only that tab failed (a ready tab keeps its
            status) and the branch goes on to the next tab, so Behavioral still runs, without a
            company brief, when Company fails. The Parallel itself never fails."""
            sections = []
            for tab in tab_names:
                pascal = "".join(p.capitalize() for p in tab.split("_"))
                failed = mark(f"MarkFailed{pascal}", "failed", (tab,))
                # If even the failed mark cannot be written the branch still carries on.
                give_up = sfn.Pass(self, f"GiveUp{pascal}")
                failed.add_catch(give_up, errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
                states, part = step(tab)
                after_error = [failed, give_up]
                unverified = None
                if any(getattr(t, "on_error", False) for t in states):
                    # Validation never fails the tab: the cards stay as generated and are marked unverified.
                    unverified = unverified_marker()
                    unverified_give_up = sfn.Pass(self, "GiveUpUnverified")
                    unverified.add_catch(unverified_give_up, errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
                    after_error += [unverified, unverified_give_up]
                for task in states:
                    # A progress report that fails must not fail the tab.
                    if getattr(task, "on_error", False):
                        task.add_catch(unverified, errors=["States.ALL"], result_path="$.error")
                    elif not getattr(task, "is_report", False):
                        task.add_catch(failed, errors=["States.ALL"], result_path="$.error")
                choice = (
                    sfn.Choice(self, f"ShouldBuild{pascal}")
                    .when(sfn.Condition.boolean_equals(f"$.plan.{tab}", True), part)
                    .otherwise(sfn.Pass(self, f"Skip{pascal}"))
                )
                sections.append((choice, choice.afterwards(), after_error))
            for (_, chain, ends), (nxt, _, _) in zip(sections, sections[1:]):
                chain.next(nxt)
                for end in ends:
                    end.next(nxt)
            return sections[0][1]

        profile_failed = mark("MarkAllFailed", "failed", TABS)
        profile_failed.add_catch(
            sfn.Fail(self, "ProvisionFailed", error="ProvisionFailed", cause="Profile or setup step failed"),
            errors=["States.ALL"],
            result_path=sfn.JsonPath.DISCARD,
        )
        profile_failed.next(sfn.Fail(self, "ProfileFailed", error="ProfileFailed", cause="The Profiler did not produce a gap analysis"))

        # Decides which tabs to build and whether the Profiler must run. A tab that is already
        # ready is skipped, so running the machine again adds no cards. `tabs` in the execution
        # input limits the run to those tabs (single-tab retry).
        start = self._invoke(
            "PlanTabs",
            self.plan_tabs,
            {**ids, "input": sfn.JsonPath.object_at("$")},
            "$.plan",
            QUICK_TASK_TIMEOUT,
        )
        profile = self._invoke(
            "Profile",
            self.invoke_agent,
            {
                "agent": "profiler",
                "payload": {**ids, "index_version": sfn.JsonPath.number_at("$.index_version")},
            },
            sfn.JsonPath.DISCARD,
            AGENT_TASK_TIMEOUT,
        )
        start.add_catch(profile_failed, errors=["States.ALL"], result_path="$.error")
        profile.add_catch(profile_failed, errors=["States.ALL"], result_path="$.error")
        def quick_task(state_id: str, fn: lambda_.IFunction, payload: dict, result_path: str) -> tasks.LambdaInvoke:
            return self._invoke(state_id, fn, payload, result_path, QUICK_TASK_TIMEOUT)

        # BuildTopics turns the gap analysis into the topics the user picks from. It only reads and writes the row.
        build_topics = quick_task("BuildTopics", self.build_topics, {**ids}, sfn.JsonPath.DISCARD)
        # Stage 1: Company builds while the user picks. The other branch holds Technical, Behavioral and Experience
        # (`awaiting_focus`) until PATCH /sessions/{id} sends the task token, or gives up after 7 days.
        mark_waiting = quick_task(
            "MarkAwaitingFocus", self.mark_awaiting_focus, {**ids, "plan": sfn.JsonPath.object_at("$.plan")}, "$.focus_gate"
        )
        wait_for_focus = tasks.LambdaInvoke(
            self,
            "WaitForFocus",
            lambda_function=self.store_focus_token,
            integration_pattern=sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
            payload=sfn.TaskInput.from_object({**ids, "token": sfn.JsonPath.task_token}),
            retry_on_service_exceptions=False,
            result_path=sfn.JsonPath.DISCARD,
            task_timeout=sfn.Timeout.duration(FOCUS_WAIT_TIMEOUT),
        )
        # Only Lambda-side errors are retried. A timeout means the wait ran out and is never retried.
        wait_for_focus.add_retry(errors=VALIDATE_RETRY_ERRORS, max_attempts=2, backoff_rate=2, interval=cdk.Duration.seconds(2))
        expire = quick_task("ExpireFocus", self.expire_focus, {**ids}, sfn.JsonPath.DISCARD)
        # A wait that times out, or cannot store its token, ends with the waiting tabs failed. Retry restarts them.
        wait_for_focus.add_catch(expire, errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
        expire.add_catch(sfn.Pass(self, "GiveUpExpire"), errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
        gate = (
            sfn.Choice(self, "ShouldWaitForFocus")
            .when(sfn.Condition.boolean_equals("$.focus_gate.wait", True), wait_for_focus)
            .otherwise(sfn.Pass(self, "NoFocusWait"))
        )
        mark_waiting.next(gate)
        mark_waiting.add_catch(sfn.Pass(self, "GiveUpMarkAwaiting"), errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
        stage_one = sfn.Parallel(self, "BuildCompanyAndWait", result_path=sfn.JsonPath.DISCARD)
        stage_one.branch(branch(("company",)))
        stage_one.branch(mark_waiting)
        # Stage 2: the three tabs the user picked for. Behavioral still sees the company brief, or its failure.
        release = quick_task("ReleaseFocus", self.release_focus, {**ids, "plan": sfn.JsonPath.object_at("$.plan")}, "$.plan")
        stage_two = sfn.Parallel(self, "BuildFocusTabs", result_path=sfn.JsonPath.DISCARD)
        stage_two.branch(branch(("behavioral",)))
        stage_two.branch(branch(("technical",)))
        stage_two.branch(branch(("experience",)))
        for name, parallel in (("BuildCompanyAndWaitFailed", stage_one), ("BuildFocusTabsFailed", stage_two)):
            parallel.add_catch(
                sfn.Fail(self, name, error="BuildTabsFailed", cause="A branch could not record its own failure"),
                errors=["States.ALL"],
            )
        release.add_catch(profile_failed, errors=["States.ALL"], result_path="$.error")
        build_topics.next(stage_one)
        # No topics (a gap analysis that cannot be read) still lets the user start with Use defaults.
        build_topics.add_catch(stage_one, errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
        stage_one.next(release)
        release.next(stage_two)
        stage_two.next(sfn.Succeed(self, "Done"))
        # Every tab being built moves to 20% once the profile exists, whether it was just made or already there.
        profiled = report("ReportProfiled", "profiled", tabs=list(TABS), plan=sfn.JsonPath.object_at("$.plan"))
        profiled.next(build_topics)
        profiled.add_catch(build_topics, errors=["States.ALL"], result_path=sfn.JsonPath.DISCARD)
        build = sfn.Choice(self, "NeedsProfile").when(sfn.Condition.boolean_equals("$.plan.profile", True), profile).otherwise(profiled)
        profile.next(profiled)
        definition = sfn.Chain.start(start).next(build)

        log_group = logs.LogGroup(
            self,
            "StateMachineLogs",
            retention=logs.RetentionDays.ONE_MONTH,
            encryption_key=key,
        )
        sm_role = iam_helpers.new_role(self, "ProvisionMachineRole", iam.ServicePrincipal("states.amazonaws.com"), boundary)
        self.state_machine = sfn.StateMachine(
            self,
            "ProvisionSession",
            state_machine_name=f"{cfg.prefix}-ProvisionSession",
            definition_body=sfn.DefinitionBody.from_chainable(definition),
            role=sm_role,
            timeout=STATE_MACHINE_TIMEOUT_VALIDATING if cfg.technical_validation else STATE_MACHINE_TIMEOUT,
            tracing_enabled=True,
            logs=sfn.LogOptions(destination=log_group, level=sfn.LogLevel.ALL, include_execution_data=True),
        )
        acknowledge(
            sm_role,
            "AwsSolutions-IAM5",
            "Invoke grants cover each function's versions (':*'). Log delivery and X-Ray actions do not support resource-level ARNs.",
        )
        # The ingestion stack imports this ARN only when provision_on_index is on. Exporting it
        # either way means flipping the flag never removes an export that is still in use.
        self.export_value(self.state_machine.state_machine_arn)
