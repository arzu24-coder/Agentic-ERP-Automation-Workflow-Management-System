"""Generic Temporal workflow with dynamic graph interpretation and control flow."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import timedelta
import re
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError


with workflow.unsafe.imports_passed_through():
    from app.services.graph import (
        DB_ACTIVITY_KEYS,
        EMAIL_ACTIVITY_KEYS,
        S3_ACTIVITY_KEYS,
        CONTROL_FLOW_TYPES,
        LOOP_ACTIVITY_KEYS,
        BRANCH_ACTIVITY_KEYS,
        compute_execution_order,
        find_email_connection_node,
        find_email_receive_node,
        find_s3_connection_node,
        find_db_connection_node,
        find_start_node_id,
        is_control_flow_node,
        resolve_node_activity_key,
    )
    from app.services.expression import (
        ExpressionContext,
        ExpressionEngine,
        evaluate_condition,
        safe_eval,
    )
    from app.services.template import resolve_template, resolve_value

BROWSER_ACTIVITY_PREFIX = "browser_"
BROWSER_OPEN_ACTIVITY_KEY = "browser_open"


class ControlFlowSignal(BaseException):
    """Base class for all internal control-flow engine signals.

    Inheriting from BaseException ensures standard `except Exception` blocks
    (such as in Try/Catch activities) NEVER accidentally catch Break, Continue,
    or End halt signals as application errors.
    """


class BreakLoopSignal(ControlFlowSignal):
    """Signal raised by a 'break' node to exit current loop."""


class ContinueLoopSignal(ControlFlowSignal):
    """Signal raised by a 'continue' node to skip to next iteration."""


class WorkflowHaltSignal(ControlFlowSignal):
    """Signal raised by an 'end' node to gracefully finish workflow."""

    def __init__(self, output: Any = None):
        super().__init__("Workflow halted")
        self.output = output


def _find_parallel_join_nodes(
    targets: list[str],
    outgoing_map: dict[str, list[dict[str, Any]]],
    stop_nodes: set[str] | None = None,
) -> set[str]:
    """Find the earliest common convergence/join nodes among parallel branches."""
    if len(targets) <= 1:
        return set()

    stop = stop_nodes or set()
    branch_reachable: list[set[str]] = []

    for tgt in targets:
        visited = set()
        queue = [tgt]
        while queue:
            curr = queue.pop(0)
            if curr in visited or curr in stop:
                continue
            visited.add(curr)
            for e in outgoing_map.get(curr, []):
                t = e.get("target")
                if t and t not in visited and t not in stop:
                    queue.append(t)
        branch_reachable.append(visited)

    common = set.intersection(*branch_reachable) if branch_reachable else set()
    if not common:
        incoming_counts: dict[str, int] = defaultdict(int)
        for rset in branch_reachable:
            for nid in rset:
                incoming_counts[nid] += 1
        common = {nid for nid, cnt in incoming_counts.items() if cnt > 1}

    if not common:
        return set()

    earliest_join: set[str] = set()
    for nid in common:
        is_earliest = True
        for other in common:
            if other != nid:
                q = [other]
                vis = set()
                reaches_nid = False
                while q:
                    c = q.pop(0)
                    if c == nid:
                        reaches_nid = True
                        break
                    if c in vis or c in stop:
                        continue
                    vis.add(c)
                    for e in outgoing_map.get(c, []):
                        t = e.get("target")
                        if t and t not in vis and t not in stop:
                            q.append(t)
                if reaches_nid:
                    is_earliest = False
                    break
        if is_earliest:
            earliest_join.add(nid)

    return earliest_join


@workflow.defn(name="DynamicWorkflow")
class DynamicWorkflow:

    @workflow.run
    async def run(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:

        execution_id = payload.get("execution_id")
        workflow_id = payload.get("workflow_id")
        workflow_definition = payload["workflow_definition"]
        is_child_workflow = bool(payload.get("is_child_workflow", False))

        if not execution_id:
            execution_id = await workflow.execute_activity(
                "init_scheduled_execution",
                {
                    "workflow_id": workflow_id,
                    "workflow_version": payload.get("workflow_version", 1),
                    "workflow_definition": workflow_definition,
                    "input_data": payload.get("input_data") or {},
                    "schedule_id": payload.get("schedule_id"),
                    "temporal_workflow_id": workflow.info().workflow_id,
                    "temporal_run_id": workflow.info().run_id,
                },
                schedule_to_close_timeout=timedelta(seconds=30),
            )

        nodes = {
            node["id"]: node
            for node in workflow_definition.get("nodes", [])
        }

        workflow.logger.info(
            f"[WORKFLOW] starting "
            f"workflow_id={workflow_id} "
            f"execution_id={execution_id} "
            f"nodes_count={len(nodes)} "
            f"is_child={is_child_workflow}"
        )

        if not is_child_workflow:
            await workflow.execute_activity(
                "mark_execution_started",
                execution_id,
                schedule_to_close_timeout=timedelta(seconds=30),
            )

        context: ExpressionContext = ExpressionContext(
            variables=dict(payload.get("input_data") or {}),
            workflow_info={
                "id": workflow_id,
                "execution_id": execution_id,
            },
        )
        for node in workflow_definition.get("nodes", []):
            nid = node.get("id")
            if nid:
                act_k = resolve_node_activity_key(node)
                nname = (
                    node.get("node_name")
                    or node.get("name")
                    or (node.get("data") or {}).get("node_name")
                    or (node.get("data") or {}).get("name")
                    or (node.get("data") or {}).get("label")
                    or node.get("label")
                    or act_k
                    or nid
                )
                context.register_node_metadata(str(nid), str(nname), act_k)

        has_control_flow = any(
            is_control_flow_node(resolve_node_activity_key(node))
            for node in nodes.values()
        )

        try:
            if not has_control_flow:
                # -------------------------------------------------------------
                # Legacy Linear DAG Execution Path (100% Backward Compatible)
                # -------------------------------------------------------------
                order = compute_execution_order(workflow_definition)
                browser_session_id: str | None = None

                for node_id in order:
                    node = nodes[node_id]
                    activity_key = resolve_node_activity_key(node)
                    if not activity_key:
                        raise ApplicationError(
                            f"Node '{node_id}' does not contain activity_key or type",
                            non_retryable=True,
                        )

                    input_data, config = self._extract_node_payload(node, node.get("data", {}), activity_key)

                    result, browser_session_id = await self._execute_normal_activity_direct(
                        node_id=node_id,
                        node=node,
                        activity_key=activity_key,
                        input_data=input_data,
                        config=config,
                        context=context,
                        browser_session_id=browser_session_id,
                        execution_id=execution_id,
                        workflow_definition=workflow_definition,
                    )
                    node_name = (
                        node.get("node_name")
                        or node.get("name")
                        or (node.get("data") or {}).get("node_name")
                        or (node.get("data") or {}).get("name")
                        or (node.get("data") or {}).get("label")
                        or node.get("label")
                        or activity_key
                        or node_id
                    )
                    context.register_node(
                        node_name=str(node_name),
                        activity_type=activity_key,
                        node_id=node_id,
                        data=result,
                    )
                    context[node_id] = result

                    self._apply_variable_activity_result(
                        activity_key=str(activity_key),
                        result=result,
                        context=context,
                    )
            else:
                # -------------------------------------------------------------
                # Dynamic Control-Flow Execution Path (Interpreted Graph Engine)
                # -------------------------------------------------------------
                await self._run_interpreted_workflow(
                    workflow_definition=workflow_definition,
                    context=context,
                    execution_id=execution_id,
                    workflow_id=workflow_id,
                )

        except WorkflowHaltSignal as halt:
            workflow.logger.info(
                f"[WORKFLOW] workflow halted gracefully via End node execution_id={execution_id}"
            )
            if halt.output is not None:
                context["__output"] = halt.output

        except Exception as exc:
            serializable_ctx = (
                context.to_serializable_dict()
                if hasattr(context, "to_serializable_dict")
                else dict(context)
            )
            if not is_child_workflow:
                await workflow.execute_activity(
                    "mark_execution_finished",
                    {
                        "execution_id": execution_id,
                        "status": "FAILED",
                        "output_data": serializable_ctx,
                        "error": str(exc),
                    },
                    schedule_to_close_timeout=timedelta(seconds=30),
                )
            raise

        serializable_ctx = (
            context.to_serializable_dict()
            if hasattr(context, "to_serializable_dict")
            else dict(context)
        )
        if not is_child_workflow:
            await workflow.execute_activity(
                "mark_execution_finished",
                {
                    "execution_id": execution_id,
                    "status": "COMPLETED",
                    "output_data": serializable_ctx,
                    "error": None,
                },
                schedule_to_close_timeout=timedelta(seconds=30),
            )

        workflow.logger.info(
            f"[WORKFLOW] workflow completed execution_id={execution_id}"
        )
        return serializable_ctx

    def _apply_variable_activity_result(
        self,
        *,
        activity_key: str,
        result: dict[str, Any],
        context: ExpressionContext,
    ) -> None:
        """Apply successful variable activity results to workflow state.

        Variable state is owned by the Temporal workflow. Variable activities
        validate/prepare their result in the worker, and this method applies
        the mutation to the workflow-local ``context["variables"]`` after
        the activity completes successfully.
        """

        if not result.get("success"):
            return

        data = result.get("data") or {}

        variables = context.get("variables")

        if not isinstance(variables, dict):
            variables = {}
            context["variables"] = variables

        if activity_key == "declared_variable":
            declared_variables = data.get("variables")

            if not isinstance(declared_variables, dict):
                return

            variables.update(declared_variables)
            return

        if activity_key == "set_variable":
            name = data.get("name")

            if not isinstance(name, str) or not name.strip():
                return

            variables[name] = data.get("value")

        if activity_key == "increment_variable":
            name = data.get("name")

            if not isinstance(name, str) or not name.strip():
                return

            if "value" not in data:
                return

            variables[name] = data["value"]

        if activity_key == "decrement_variable":
            name = data.get("name")

            if not isinstance(name, str) or not name.strip():
                return

            if "value" not in data:
                return

            variables[name] = data["value"]


    def _extract_node_payload(
        self,
        node: dict[str, Any],
        data: dict[str, Any],
        activity_key: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Extract input_data and config from node, data, and frontend fields."""
        direct_data = {
            k: v
            for k, v in data.items()
            if k not in ("input", "config", "fields")
        } if isinstance(data, dict) else {}

        input_data = {**direct_data, **dict(data.get("input") or {})}
        if isinstance(node.get("input"), dict):
            input_data.update(node["input"])

        config = {**direct_data, **dict(data.get("config") or {})}
        if isinstance(node.get("config"), dict):
            config.update(node["config"])

        fields = data.get("fields") or []
        if fields:
            field_values: dict[str, Any] = {}
            for field in fields:
                if not isinstance(field, dict):
                    continue
                val = field.get("value")
                primary_key = (
                    field.get("id")
                    or field.get("name")
                    or field.get("key")
                    or field.get("label")
                )
                if primary_key:
                    pk_str = str(primary_key)
                    if pk_str in field_values and val not in (None, ""):
                        prev_val = field_values[pk_str]
                        if isinstance(prev_val, list):
                            prev_val.append(val)
                        else:
                            field_values[pk_str] = [prev_val, val]
                    else:
                        field_values[pk_str] = val

                label = field.get("label")
                if label and str(label) not in field_values:
                    field_values[str(label)] = val

            input_data = {**field_values, **input_data}
            config = {**field_values, **config}

            if activity_key == "http_api_request":
                explicit_body_val = (
                    (data.get("config", {}).get("body") if isinstance(data.get("config"), dict) else None)
                    or (node.get("config", {}).get("body") if isinstance(node.get("config"), dict) else None)
                    or (data.get("input", {}).get("body") if isinstance(data.get("input"), dict) else None)
                    or (node.get("input", {}).get("body") if isinstance(node.get("input"), dict) else None)
                )
                has_explicit_body = explicit_body_val not in (None, "", {}, [])
                if not has_explicit_body:
                    for f in fields:
                        if isinstance(f, dict):
                            fid = str(f.get("id") or f.get("name") or f.get("key") or "").strip().lower()
                            if fid in ("body", "payload") and f.get("value") not in (None, "", {}, []):
                                has_explicit_body = True
                                break

                current_body_type = config.get("body_type") or input_data.get("body_type")
                normalized_btype = (
                    str(current_body_type).strip().upper()
                    if current_body_type
                    else ""
                )

                http_config_keys = {
                    "url",
                    "method",
                    "headers",
                    "query_params",
                    "params",
                    "body_type",
                    "timeout",
                    "file_field_name",
                    "auth_type",
                    "authentication_type",
                    "credentials",
                    "username",
                    "password",
                    "auth",
                    "auth_username",
                    "auth_password",
                    "token",
                    "bearer_token",
                    "auth_token",
                    "access_token",
                    "refresh_token",
                    "key_name",
                    "key_value",
                    "api_key_name",
                    "api_key_value",
                    "api_key_location",
                    "send_in",
                    "api_key",
                    "api_secret",
                    "client_id",
                    "client_secret",
                    "token_url",
                    "grant_type",
                    "scope",
                    "token_prefix",
                    "custom_headers",
                }
                http_config_labels = {
                    "request url",
                    "http method",
                    "query params",
                    "query parameters",
                    "body type",
                    "timeout (seconds)",
                    "authentication type",
                    "username",
                    "password",
                    "auth",
                    "bearer token",
                    "access token",
                    "token",
                    "key name",
                    "key value",
                    "send api key in",
                    "api key",
                    "api secret",
                    "client id",
                    "client secret",
                    "token url",
                    "grant type",
                    "scope",
                    "refresh token",
                    "custom headers",
                }

                http_body_rows: list[dict[str, Any]] = []
                for field in fields:
                    if not isinstance(field, dict):
                        continue
                    pkey = (
                        field.get("id")
                        or field.get("name")
                        or field.get("key")
                        or field.get("label")
                    )
                    if not pkey:
                        continue
                    pkey_str = str(pkey).strip()
                    plabel_str = str(field.get("label") or "").strip()
                    ftype = str(field.get("type") or "text").strip().lower()

                    if ftype not in ("file", "multifile"):
                        if (
                            pkey_str.lower() in http_config_keys
                            or plabel_str.lower() in http_config_labels
                            or pkey_str.lower() in ("body", "payload")
                        ):
                            continue

                    row: dict[str, Any] = {
                        "key": pkey_str,
                        "value": field.get("value"),
                        "type": ftype,
                    }
                    if field.get("id") is not None:
                        row["id"] = field["id"]
                    if field.get("label") is not None:
                        row["label"] = field["label"]
                    http_body_rows.append(row)

                if http_body_rows and not has_explicit_body:
                    has_file_row = any(
                        r.get("type") in ("file", "multifile")
                        for r in http_body_rows
                    )

                    if not normalized_btype or normalized_btype in ("NONE", ""):
                        if has_file_row:
                            config["body_type"] = "FORM_DATA"
                            input_data["body_type"] = "FORM_DATA"
                            normalized_btype = "FORM_DATA"

                    if normalized_btype in ("FORM_DATA", "FORM_URLENCODED", "") or has_file_row:
                        config["body"] = http_body_rows
                        input_data["body"] = http_body_rows
                        if has_file_row and normalized_btype != "FORM_DATA":
                            config["body_type"] = "FORM_DATA"
                            input_data["body_type"] = "FORM_DATA"
        # For connection nodes and UI properties panel edits (which write to data.config),
        # ensure non-empty config values take precedence over stale initial input_data.
        if isinstance(data.get("config"), dict):
            for k, v in data["config"].items():
                if v not in (None, ""):
                    input_data[k] = v

        if activity_key == "s3_connection":
            aliases = [
                ("access_key_id", "aws_access_key_id"),
                ("secret_access_key", "aws_secret_access_key"),
                ("region", "region_name"),
            ]
            for a1, a2 in aliases:
                val = config.get(a1) or config.get(a2)
                if val and not (str(val).strip().startswith("{{") and str(val).strip().endswith("}}")):
                    if str(input_data.get(a1, "")).strip().startswith("{{"):
                        input_data[a1] = val
                    if str(input_data.get(a2, "")).strip().startswith("{{"):
                        input_data[a2] = val

        return input_data, config

    async def _execute_normal_activity_direct(
        self,
        *,
        node_id: str,
        node: dict[str, Any],
        activity_key: str,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
        browser_session_id: str | None,
        execution_id: Any,
        workflow_definition: dict[str, Any],
        activity_timeout: float | None = None,
    ) -> tuple[dict[str, Any], str | None]:
        """Execute a normal activity via execute_activity Temporal activity."""
        workflow.logger.info(
            f"[WORKFLOW] executing node: node_id={node_id} activity={activity_key}"
        )

        email_connection_node_id = None
        if activity_key in EMAIL_ACTIVITY_KEYS:
            email_connection_node_id = find_email_connection_node(
                workflow_definition,
                node_id,
            )

        email_receive_node_id = None
        if activity_key in (
            "email_reply",
            "email_forward",
            "email_move",
            "email_delete",
            "email_mark_read",
        ):
            email_receive_node_id = find_email_receive_node(
                workflow_definition,
                node_id,
            )

        s3_connection_node_id = None
        if activity_key in S3_ACTIVITY_KEYS:
            s3_connection_node_id = find_s3_connection_node(
                workflow_definition,
                node_id,
            )

        db_connection_node_id = None
        if activity_key in DB_ACTIVITY_KEYS:
            db_connection_node_id = find_db_connection_node(
                workflow_definition,
                node_id,
            )

        # Use activity_timeout if provided, else preserve default 5 minutes
        timeout_delta = (
            timedelta(seconds=max(1.0, activity_timeout))
            if activity_timeout is not None
            else timedelta(minutes=5)
        )

        serializable_ctx = (
            context.to_serializable_dict()
            if hasattr(context, "to_serializable_dict")
            else dict(context)
        )

        result = await workflow.execute_activity(
            "execute_activity",
            {
                "execution_id": execution_id,
                "node_id": node_id,
                "activity_key": activity_key,
                "input_data": input_data,
                "config": config,
                "context": serializable_ctx,
                "browser_session_id": browser_session_id,
                "email_connection_node_id": email_connection_node_id,
                "email_receive_node_id": email_receive_node_id,
                "s3_connection_node_id": s3_connection_node_id,
                "db_connection_node_id": db_connection_node_id,
            },
            schedule_to_close_timeout=timeout_delta,
        )

        if not result.get("success"):
            raise ApplicationError(
                f"Node '{node_id}' ({activity_key}) failed: {result.get('error')}",
                non_retryable=True,
            )

        if activity_key == BROWSER_OPEN_ACTIVITY_KEY:
            browser_data = result.get("data") or {}
            created_session_id = browser_data.get("session_id")
            if not isinstance(created_session_id, str) or not created_session_id.strip():
                raise ApplicationError(
                    "browser_open completed successfully but did not return a valid session_id",
                    non_retryable=True,
                )
            browser_session_id = created_session_id.strip()

        return result, browser_session_id

    async def _run_interpreted_workflow(
        self,
        *,
        workflow_definition: dict[str, Any],
        context: dict[str, Any],
        execution_id: Any,
        workflow_id: Any,
    ) -> None:
        """Interpret and execute workflow nodes with full control-flow support and proper execution scoping."""
        nodes_map = {n["id"]: n for n in workflow_definition.get("nodes", [])}
        edges_list = workflow_definition.get("edges", [])

        outgoing_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in edges_list:
            src = e.get("source")
            if src:
                outgoing_map[src].append(e)

        browser_session_id: str | None = None

        async def _run_node(
            node_id: str,
            stop_nodes: set[str] | None = None,
            scope_executed: set[str] | None = None,
            activity_timeout: float | None = None,
        ) -> None:
            nonlocal browser_session_id

            if stop_nodes and node_id in stop_nodes:
                return
            if node_id not in nodes_map:
                return

            if scope_executed is None:
                scope_executed = set()

            if node_id in scope_executed:
                return
            scope_executed.add(node_id)

            node = nodes_map[node_id]
            data = node.get("data", {}) or {}
            activity_key = resolve_node_activity_key(node)
            key_norm = activity_key.lower()

            input_data, config = self._extract_node_payload(node, data, activity_key)
            node_params = {**config, **input_data}

            # ---------------------------------------------------------
            # 1. NORMAL ACTIVITY
            # ---------------------------------------------------------
            if not is_control_flow_node(activity_key):
                result, browser_session_id = await self._execute_normal_activity_direct(
                    node_id=node_id,
                    node=node,
                    activity_key=activity_key,
                    input_data=input_data,
                    config=config,
                    context=context,
                    browser_session_id=browser_session_id,
                    execution_id=execution_id,
                    workflow_definition=workflow_definition,
                    activity_timeout=activity_timeout,
                )
                node_name = (
                    node.get("node_name")
                    or node.get("name")
                    or (node.get("data") or {}).get("node_name")
                    or (node.get("data") or {}).get("name")
                    or (node.get("data") or {}).get("label")
                    or node.get("label")
                    or activity_key
                    or node_id
                )
                if hasattr(context, "register_node"):
                    context.register_node(
                        node_name=str(node_name),
                        activity_type=activity_key,
                        node_id=node_id,
                        data=result,
                    )
                context[node_id] = result

                self._apply_variable_activity_result(
                    activity_key=activity_key,
                    result=result,
                    context=context,
                )

                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(
                            tgt, 
                            stop_nodes, 
                            scope_executed, 
                            activity_timeout, 
                        )
                return

            # ---------------------------------------------------------
            # 2. CONTROL FLOW ACTIVITIES
            # ---------------------------------------------------------
            if key_norm == "comment":
                context[node_id] = {"success": True, "data": None}
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "start":
                context["workflow"] = {"workflow_id": workflow_id, "execution_id": execution_id}
                context[node_id] = {"success": True, "data": context.get("variables", {})}
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "end":
                out_expr = node_params.get("output") or node_params.get("result")
                out_val = resolve_value(out_expr, context, strict=False) if out_expr is not None else None
                context[node_id] = {"success": True, "data": out_val}
                raise WorkflowHaltSignal(out_val)

            elif key_norm in ("log_message", "log"):
                msg_template = str(node_params.get("message") or "")
                msg = resolve_template(msg_template, context, strict=False)
                level = str(node_params.get("level") or "INFO").upper()
                if level == "ERROR":
                    workflow.logger.error(f"[LOG_MESSAGE] {msg}")
                elif level in ("WARN", "WARNING"):
                    workflow.logger.warning(f"[LOG_MESSAGE] {msg}")
                else:
                    workflow.logger.info(f"[LOG_MESSAGE] {msg}")
                context[node_id] = {"success": True, "data": {"message": msg, "level": level}}
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "delay":
                raw_dur = node_params.get("seconds") or node_params.get("duration") or node_params.get("delay_seconds") or 1
                try:
                    dur = float(safe_eval(raw_dur, context) or 1)
                except Exception:
                    dur = 1.0
                workflow.logger.info(f"[DELAY] sleeping for {dur}s")
                await workflow.sleep(timedelta(seconds=max(0.0, dur)))
                context[node_id] = {"success": True, "data": {"delay_seconds": dur}}
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "timeout":
                tout = float(safe_eval(node_params.get("timeout_seconds") or node_params.get("timeout") or 300, context) or 300)
                context[node_id] = {"success": True, "data": {"timeout_seconds": tout}}

                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        try:
                            await asyncio.wait_for(
                                execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout=tout),
                                timeout=tout,
                            )
                        except asyncio.TimeoutError:
                            raise ApplicationError(
                                f"Timeout of {tout}s exceeded on node '{node_id}'",
                                non_retryable=True,
                            )

            elif key_norm in ("if", "else_if", "elif"):
                cond = node_params.get("condition")
                is_true = evaluate_condition(cond, context)
                context[node_id] = {"success": True, "data": {"result": is_true}}
                workflow.logger.info(f"[{activity_key.upper()}] condition={cond} evaluated_to={is_true}")

                outgoing_edges = outgoing_map.get(node_id, [])
                chosen_targets: list[str] = []

                # Categorize outgoing edges
                true_edges: list[str] = []
                false_edges: list[str] = []
                unhandled_edges: list[str] = []

                for e in outgoing_edges:
                    tgt = e.get("target")
                    if not tgt:
                        continue
                    data = e.get("data") if isinstance(e.get("data"), dict) else {}
                    handles = [
                        e.get("sourceHandle"),
                        e.get("source_handle"),
                        e.get("handle"),
                        e.get("label"),
                        data.get("sourceHandle"),
                        data.get("source_handle"),
                        data.get("handle"),
                        data.get("label"),
                    ]
                    handle_strs = [str(h).strip().lower() for h in handles if h is not None and str(h).strip()]

                    # Check explicit handle keywords (including substrings like 'source-true', 'handle-false', etc.)
                    is_h_true = any(
                        h in ("true", "then", "yes", "1", "right", "success") or "true" in h or "yes" in h
                        for h in handle_strs
                    )
                    is_h_false = any(
                        h in ("false", "else", "no", "0", "left", "fail", "failure") or "false" in h or "else" in h
                        for h in handle_strs
                    )

                    tgt_node = nodes_map.get(tgt, {})
                    tgt_act = resolve_node_activity_key(tgt_node)
                    tgt_label = str((tgt_node.get("data") or {}).get("label") or tgt_node.get("label") or "").strip().lower()

                    if is_h_true and not is_h_false:
                        true_edges.append(tgt)
                    elif is_h_false and not is_h_true:
                        false_edges.append(tgt)
                    elif tgt_act in ("else", "else_if", "elif") or "else" in tgt_label or "else" in tgt_act:
                        # Target is an Else or Else-If node -> definitely the FALSE/ELSE fallback branch!
                        false_edges.append(tgt)
                    else:
                        unhandled_edges.append(tgt)

                if is_true:
                    if true_edges:
                        chosen_targets.extend(true_edges)
                    elif not false_edges and len(unhandled_edges) == 1:
                        # Single default/unhandled outgoing edge follows TRUE
                        chosen_targets.extend(unhandled_edges)
                    elif false_edges and unhandled_edges:
                        # Other edge is explicitly FALSE, so unhandled edge is TRUE
                        chosen_targets.extend(unhandled_edges)
                    elif len(unhandled_edges) >= 2:
                        # Legacy fallback: 1st edge is TRUE
                        chosen_targets.append(unhandled_edges[0])
                else:
                    if false_edges:
                        chosen_targets.extend(false_edges)
                    elif true_edges and unhandled_edges:
                        # Other edge is explicitly TRUE, so unhandled edge is FALSE
                        chosen_targets.extend(unhandled_edges)
                    elif not true_edges and len(unhandled_edges) >= 2:
                        # Legacy fallback: 2nd edge is FALSE
                        chosen_targets.append(unhandled_edges[1])

                for tgt in chosen_targets:
                    if tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "else":
                context[node_id] = {"success": True, "data": {}}
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "switch":
                raw_val = (
                    node_params.get("value")
                    or node_params.get("expression")
                    or node_params.get("variable")
                    or node_params.get("condition")
                    or node_params.get("property")
                    or node_params.get("field")
                    or node_params.get("input")
                )
                switch_val = safe_eval(raw_val, context)
                if switch_val is None and raw_val is not None:
                    try:
                        switch_val = resolve_value(raw_val, context, strict=False)
                    except Exception:
                        pass

                norm_val = str(switch_val).strip().lower() if switch_val is not None else ""
                context[node_id] = {"success": True, "data": {"value": switch_val}}

                # Map cases defined on node (can be list of dicts, list of strings, or raw string)
                node_cases = (
                    node_params.get("cases")
                    or (node.get("data") or {}).get("cases")
                    or (node.get("config") or {}).get("cases")
                    or node.get("cases")
                )
                case_items: list[Any] = []
                if isinstance(node_cases, str):
                    for part in re.split(r"[\n,]+", node_cases):
                        part = part.strip()
                        if part:
                            case_items.append(part)
                elif isinstance(node_cases, list):
                    case_items = node_cases
                elif isinstance(node_cases, dict):
                    case_items = [node_cases]

                case_map: dict[str, str] = {}
                cases_by_index: list[str] = []
                for idx, c in enumerate(case_items):
                    cid = f"case-{idx}"
                    cval = ""
                    if isinstance(c, dict):
                        cid = str(c.get("id") or c.get("handle") or c.get("key") or c.get("name") or f"case-{idx}").strip().lower()
                        cval = str(c.get("value") if c.get("value") is not None else c.get("label") or c.get("case") or "").strip()
                    elif isinstance(c, (str, int, float, bool)):
                        cval = str(c).strip()

                    if cval:
                        cval_norm = cval.lower()
                        cases_by_index.append(cval_norm)
                        for alias in [cid, f"case-{idx}", f"case_{idx}", str(idx), f"case-{cval_norm}", cval_norm]:
                            case_map[alias.lower()] = cval_norm

                matched_targets: list[str] = []
                default_targets: list[str] = []
                outgoing_edges = outgoing_map.get(node_id, [])

                for idx, e in enumerate(outgoing_edges):
                    data = e.get("data") if isinstance(e.get("data"), dict) else {}
                    src_h = str(e.get("sourceHandle") or e.get("source_handle") or e.get("handle") or "").strip().lower()

                    # Extract index if src_h is like 'case-0' or 'case_0' or '0'
                    matched_idx_val = None
                    m_idx = re.search(r"\b(?:case[-_])?(\d+)\b", src_h)
                    if m_idx:
                        idx_num = int(m_idx.group(1))
                        if 0 <= idx_num < len(cases_by_index):
                            matched_idx_val = cases_by_index[idx_num]
                    elif 0 <= idx < len(cases_by_index) and not src_h:
                        matched_idx_val = cases_by_index[idx]

                    mapped_case_val = case_map.get(src_h) or matched_idx_val
                    handles = [
                        e.get("sourceHandle"),
                        e.get("source_handle"),
                        e.get("handle"),
                        e.get("label"),
                        mapped_case_val,
                        matched_idx_val,
                        data.get("case"),
                        data.get("value"),
                        data.get("label"),
                        data.get("sourceHandle"),
                        data.get("source_handle"),
                        data.get("handle"),
                    ]
                    handle_strs = [str(h).strip().lower() for h in handles if h is not None and str(h).strip()]
                    tgt = e.get("target")
                    if not tgt:
                        continue

                    # Check exact match first, then case-insensitive substring match (e.g. 'invoice' in 'invoice_8_1_.pdf')
                    is_match = (
                        (norm_val and norm_val in handle_strs)
                        or any(str(h) == str(switch_val) for h in handles if h is not None)
                        or any(
                            (h in norm_val or norm_val in h)
                            for h in handle_strs
                            if h and len(h) >= 3 and h not in ("default", "fallback", "else", "other", "true", "false")
                        )
                    )
                    # Support inverted switch: if user put expression in Cases and 'true' in Switch Value
                    if not is_match and (norm_val in ("true", "yes", "1") or switch_val is True):
                        for h in handles:
                            if h and any(k in str(h) for k in (" in ", "==", "!=", ">", "<", "node_")):
                                try:
                                    evaluated_h = safe_eval(str(h), context)
                                    if evaluated_h is True or str(evaluated_h).strip().lower() in ("true", "yes", "1"):
                                        is_match = True
                                        break
                                except Exception:
                                    pass

                    if is_match:
                        matched_targets.append(tgt)
                    elif (
                        any(h in ("default", "fallback", "else", "other") for h in handle_strs)
                        or "default" in src_h
                        or (mapped_case_val in ("default", "fallback", "else"))
                    ):
                        default_targets.append(tgt)

                # Fallback: if no edge matched by handle, but norm_val matches ANY defined case
                if not matched_targets and cases_by_index:
                    any_case_matched = any(
                        (c in norm_val or norm_val in c)
                        for c in cases_by_index
                        if len(c) >= 3 and c not in ("default", "fallback", "else", "other")
                    )
                    if not any_case_matched and (norm_val in ("true", "yes", "1") or switch_val is True):
                        for c in cases_by_index:
                            try:
                                ev = safe_eval(c, context)
                                if ev is True or str(ev).strip().lower() in ("true", "yes", "1"):
                                    any_case_matched = True
                                    break
                            except Exception:
                                pass

                    if any_case_matched and outgoing_edges:
                        # If single outgoing edge or first branch, run it!
                        matched_targets.append(outgoing_edges[0].get("target"))

                targets_to_run = [matched_targets[0]] if matched_targets else (default_targets[:1] if default_targets else [])
                workflow.logger.info(
                    f"[SWITCH] node='{node_id}' raw_val={raw_val!r} evaluated_to={switch_val!r} "
                    f"cases_by_index={cases_by_index} case_map={case_map} "
                    f"matched={matched_targets} default={default_targets} running={targets_to_run}"
                )
                for tgt in targets_to_run:
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "sequence":
                context[node_id] = {"success": True, "data": {}}
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "parallel":
                context[node_id] = {"success": True, "data": {}}
                outgoing = outgoing_map.get(node_id, [])
                branch_targets = [e.get("target") for e in outgoing if e.get("target")]
                if branch_targets:
                    # Find any downstream convergence/join nodes among parallel branches
                    join_nodes = _find_parallel_join_nodes(branch_targets, outgoing_map, stop_nodes)
                    branch_stop = (stop_nodes or set()) | join_nodes

                    # Execute each branch concurrently with independent scope tracking
                    async def run_branch(btgt: str) -> None:
                        branch_scope = set(scope_executed)
                        await execute_node_and_downstream(btgt, branch_stop, branch_scope, activity_timeout)

                    await asyncio.gather(*[run_branch(t) for t in branch_targets])

                    # Once all parallel branches complete, execute join nodes exactly once
                    for jnode in join_nodes:
                        if jnode not in scope_executed:
                            await execute_node_and_downstream(jnode, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "break":
                raise BreakLoopSignal()

            elif key_norm == "continue":
                raise ContinueLoopSignal()

            elif key_norm == "throw":
                msg = resolve_template(str(node_params.get("message") or node_params.get("error") or "Workflow error"), context, strict=False)
                raise ApplicationError(msg, non_retryable=True)

            elif key_norm == "rethrow":
                err_data = context.get("error") or {}
                msg = err_data.get("message") or "Rethrown workflow error"
                raise ApplicationError(msg, non_retryable=True)

            elif key_norm == "catch":
                context[node_id] = {"success": True, "data": context.get("error", {})}
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "finally":
                context[node_id] = {"success": True, "data": {}}
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "try":
                try_targets: list[str] = []
                catch_targets: list[str] = []
                finally_targets: list[str] = []

                for e in outgoing_map.get(node_id, []):
                    h = str(e.get("sourceHandle") or e.get("label") or "").strip().lower()
                    tgt = e.get("target")
                    if not tgt:
                        continue
                    if h in ("catch", "error", "on_error"):
                        catch_targets.append(tgt)
                    elif h in ("finally", "cleanup"):
                        finally_targets.append(tgt)
                    else:
                        try_targets.append(tgt)

                scope_stop = set(catch_targets) | set(finally_targets) | (stop_nodes or set())

                try:
                    for tgt in try_targets:
                        await execute_node_and_downstream(tgt, scope_stop, scope_executed, activity_timeout)
                    context[node_id] = {"success": True, "data": {"status": "TRY_COMPLETED"}}
                except ControlFlowSignal:
                    # Propagate BreakLoopSignal, ContinueLoopSignal, WorkflowHaltSignal directly!
                    raise
                except Exception as exc:
                    context["error"] = {
                        "message": str(exc),
                        "type": type(exc).__name__,
                        "node_id": node_id,
                    }
                    workflow.logger.warning(f"[TRY_CATCH] caught error in try scope: {exc}")
                    if catch_targets:
                        catch_stop = set(finally_targets) | (stop_nodes or set())
                        for tgt in catch_targets:
                            await execute_node_and_downstream(tgt, catch_stop, scope_executed, activity_timeout)
                        context[node_id] = {"success": True, "data": {"status": "CATCH_COMPLETED", "error": context["error"]}}
                    else:
                        raise
                finally:
                    for tgt in finally_targets:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm in ("for_each", "foreach", "for_each_row"):
                items_val = resolve_value(
                    node_params.get("items") or node_params.get("collection") or node_params.get("rows"),
                    context,
                    strict=False,
                )
                if isinstance(items_val, str):
                    stripped_items = items_val.strip()
                    if stripped_items.startswith("["):
                        try:
                            import json as _json
                            parsed_items = _json.loads(stripped_items)
                            if isinstance(parsed_items, list):
                                items_val = parsed_items
                        except Exception:
                            pass
                    elif "." in stripped_items and not stripped_items.startswith("{"):
                        auto_val = resolve_value(f"{{{{{stripped_items}}}}}", context, strict=False)
                        if isinstance(auto_val, (list, tuple)):
                            items_val = auto_val

                if not isinstance(items_val, (list, tuple)):
                    items_val = [items_val] if items_val is not None else []


                raw_max = node_params.get("max_iterations")
                try:
                    max_iter = int(raw_max) if raw_max is not None else 1000
                    if max_iter <= 0:
                        max_iter = 1000
                except (ValueError, TypeError):
                    max_iter = 1000

                body_targets: list[str] = []
                exit_targets: list[str] = []

                for e in outgoing_map.get(node_id, []):
                    h = str(e.get("sourceHandle") or e.get("label") or "").strip().lower()
                    tgt = e.get("target")
                    if not tgt:
                        continue
                    if h in ("body", "loop", "each", "iterate"):
                        body_targets.append(tgt)
                    elif h in ("done", "exit", "completed", "finish"):
                        exit_targets.append(tgt)
                    else:
                        if not body_targets:
                            body_targets.append(tgt)
                        else:
                            exit_targets.append(tgt)

                loop_stop = set(exit_targets) | {node_id} | (stop_nodes or set())

                # Save outer loop context for nested loop isolation
                prev_item = context.get("currentItem")
                prev_index = context.get("currentIndex")
                prev_row = context.get("currentRow")

                try:
                    for idx, item in enumerate(items_val):
                        if idx >= max_iter:
                            raise ApplicationError(
                                f"For Each node '{node_id}' exceeded max iterations ({max_iter})",
                                non_retryable=True,
                            )
                        context["currentItem"] = item
                        context["currentIndex"] = idx
                        if key_norm == "for_each_row":
                            context["currentRow"] = item
                        context[node_id] = {"success": True, "data": {"item": item, "index": idx, "total": len(items_val)}}

                        # Fresh scope_executed set for each iteration ensures body nodes execute repeatedly!
                        iteration_scope = set()
                        try:
                            for tgt in body_targets:
                                await execute_node_and_downstream(tgt, loop_stop, iteration_scope, activity_timeout)
                        except BreakLoopSignal:
                            workflow.logger.info(f"[{activity_key.upper()}] break encountered at index={idx}")
                            break
                        except ContinueLoopSignal:
                            workflow.logger.info(f"[{activity_key.upper()}] continue encountered at index={idx}")
                            continue
                finally:
                    # Restore outer loop context if nested
                    if prev_item is not None:
                        context["currentItem"] = prev_item
                    if prev_index is not None:
                        context["currentIndex"] = prev_index
                    if prev_row is not None:
                        context["currentRow"] = prev_row

                for tgt in exit_targets:
                    if tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "while":
                cond = node_params.get("condition")
                raw_max = node_params.get("max_iterations")
                try:
                    max_iter = int(raw_max) if raw_max is not None else 1000
                    if max_iter <= 0:
                        max_iter = 1000
                except (ValueError, TypeError):
                    max_iter = 1000

                body_targets = []
                exit_targets = []
                for e in outgoing_map.get(node_id, []):
                    h = str(e.get("sourceHandle") or e.get("label") or "").strip().lower()
                    tgt = e.get("target")
                    if not tgt:
                        continue
                    if h in ("body", "loop"):
                        body_targets.append(tgt)
                    else:
                        exit_targets.append(tgt)

                loop_stop = set(exit_targets) | {node_id} | (stop_nodes or set())
                iteration = 0

                prev_index = context.get("currentIndex")
                context["currentIndex"] = 0
                context[node_id] = {"success": True, "data": {"iteration": 0}}
                try:
                    while evaluate_condition(cond, context):
                        if iteration >= max_iter:
                            raise ApplicationError(
                                f"While node '{node_id}' exceeded max iterations ({max_iter})",
                                non_retryable=True,
                            )
                        iteration += 1
                        context["currentIndex"] = iteration - 1
                        context[node_id] = {"success": True, "data": {"iteration": iteration}}

                        iteration_scope = set()
                        try:
                            for tgt in body_targets:
                                await execute_node_and_downstream(tgt, loop_stop, iteration_scope, activity_timeout)
                        except BreakLoopSignal:
                            break
                        except ContinueLoopSignal:
                            pass

                        # Prepare currentIndex for next condition evaluation
                        context["currentIndex"] = iteration
                finally:
                    if prev_index is not None:
                        context["currentIndex"] = prev_index
                    else:
                        context.pop("currentIndex", None)

                for tgt in exit_targets:
                    if tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "do_while":
                cond = node_params.get("condition")
                raw_max = node_params.get("max_iterations")
                try:
                    max_iter = int(raw_max) if raw_max is not None else 1000
                    if max_iter <= 0:
                        max_iter = 1000
                except (ValueError, TypeError):
                    max_iter = 1000

                body_targets = []
                exit_targets = []
                for e in outgoing_map.get(node_id, []):
                    h = str(e.get("sourceHandle") or e.get("label") or "").strip().lower()
                    tgt = e.get("target")
                    if not tgt:
                        continue
                    if h in ("body", "loop"):
                        body_targets.append(tgt)
                    else:
                        exit_targets.append(tgt)

                loop_stop = set(exit_targets) | {node_id} | (stop_nodes or set())
                iteration = 0

                prev_index = context.get("currentIndex")
                try:
                    while True:
                        if iteration >= max_iter:
                            raise ApplicationError(
                                f"Do While node '{node_id}' exceeded max iterations ({max_iter})",
                                non_retryable=True,
                            )
                        iteration += 1
                        context["currentIndex"] = iteration - 1
                        context[node_id] = {"success": True, "data": {"iteration": iteration}}

                        iteration_scope = set()
                        try:
                            for tgt in body_targets:
                                await execute_node_and_downstream(tgt, loop_stop, iteration_scope, activity_timeout)
                        except BreakLoopSignal:
                            break
                        except ContinueLoopSignal:
                            pass

                        if not evaluate_condition(cond, context):
                            break
                finally:
                    if prev_index is not None:
                        context["currentIndex"] = prev_index

                for tgt in exit_targets:
                    if tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm == "repeat":
                repeat_count = int(safe_eval(node_params.get("count") or node_params.get("repeat_count") or 1, context) or 1)
                raw_max = node_params.get("max_iterations")
                try:
                    max_iter = int(raw_max) if raw_max is not None else 1000
                    if max_iter <= 0:
                        max_iter = 1000
                except (ValueError, TypeError):
                    max_iter = 1000

                body_targets = []
                exit_targets = []
                for e in outgoing_map.get(node_id, []):
                    h = str(e.get("sourceHandle") or e.get("label") or "").strip().lower()
                    tgt = e.get("target")
                    if not tgt:
                        continue
                    if h in ("body", "loop"):
                        body_targets.append(tgt)
                    else:
                        exit_targets.append(tgt)

                loop_stop = set(exit_targets) | {node_id} | (stop_nodes or set())

                prev_index = context.get("currentIndex")
                try:
                    for idx in range(min(repeat_count, max_iter)):
                        context["currentIndex"] = idx
                        context[node_id] = {"success": True, "data": {"index": idx, "count": repeat_count}}

                        iteration_scope = set()
                        try:
                            for tgt in body_targets:
                                await execute_node_and_downstream(tgt, loop_stop, iteration_scope, activity_timeout)
                        except BreakLoopSignal:
                            break
                        except ContinueLoopSignal:
                            continue
                finally:
                    if prev_index is not None:
                        context["currentIndex"] = prev_index

                for tgt in exit_targets:
                    if tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

            elif key_norm in ("invoke_workflow", "child_workflow"):
                target_wf_name = str(node_params.get("workflow_name") or "DynamicWorkflow")
                target_wf_id = node_params.get("workflow_id") or workflow_id
                target_def = node_params.get("workflow_definition") or {}
                resolved_child_input = resolve_value(
                    node_params.get("input_data") or node_params.get("input") or {},
                    context,
                    strict=False,
                )
                parent_vars = dict(context.get("variables") or {})
                child_input = (
                    {**parent_vars, **resolved_child_input}
                    if isinstance(resolved_child_input, dict)
                    else parent_vars
                )

                try:
                    parent_wf_id = workflow.info().workflow_id
                except Exception:
                    parent_wf_id = f"wf_{workflow_id}_{execution_id}"
                child_exec_id = f"{parent_wf_id}_child_{node_id}"
                if context.get("currentIndex") is not None:
                    child_exec_id += f"_i{context['currentIndex']}"

                workflow.logger.info(f"[INVOKE_WORKFLOW] executing child workflow: {target_wf_name} (id={child_exec_id})")

                child_res = await workflow.execute_child_workflow(
                    target_wf_name,
                    {
                        "execution_id": execution_id,
                        "workflow_id": target_wf_id,
                        "workflow_definition": target_def,
                        "input_data": child_input,
                        "is_child_workflow": True,
                    },
                    id=child_exec_id,
                )
                context[node_id] = {"success": True, "data": child_res}
                if isinstance(child_res, dict):
                    context["last_workflow"] = child_res
                    if "__output" in child_res and child_res["__output"] is not None:
                        context["__output"] = child_res["__output"]
                    if isinstance(child_res.get("variables"), dict):
                        cur_vars = dict(context.get("variables") or {})
                        cur_vars.update(child_res["variables"])
                        context["variables"] = cur_vars
                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)

        async def _record_control_flow(
            node_id: str,
            activity_key: str,
            status: str,
            row_id: int | None = None,
            input_data: Any = None,
            output_data: Any = None,
            error: str | None = None,
        ) -> int | None:
            """Best-effort: a recording failure must never fail the workflow."""
            try:
                return await workflow.execute_activity(
                    "record_control_flow_node",
                    {
                        "execution_id": execution_id,
                        "node_id": node_id,
                        "activity_key": activity_key,
                        "status": status,
                        "row_id": row_id,
                        "input_data": input_data,
                        "output_data": output_data,
                        "error": error,
                    },
                    schedule_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(maximum_attempts=2),
                )
            except Exception as rec_exc:
                workflow.logger.warning(
                    f"[WORKFLOW] failed to record control-flow node {node_id}: {rec_exc}"
                )
                return row_id

        async def execute_node_and_downstream(
            node_id: str,
            stop_nodes: set[str] | None = None,
            scope_executed: set[str] | None = None,
            activity_timeout: float | None = None,
        ) -> None:
            """Run a node, emitting RUNNING/COMPLETED/FAILED events for control-flow nodes.

            Normal activities already emit their own events inside
            `execute_activity`; control-flow nodes are interpreted here, so
            they must be recorded explicitly. For branching nodes the
            COMPLETED event fires once their selected branch/loop finishes.
            """
            node = nodes_map.get(node_id)
            activity_key = resolve_node_activity_key(node)
            skip = (
                node is None
                or not is_control_flow_node(activity_key)
                or (stop_nodes is not None and node_id in stop_nodes)
                or (scope_executed is not None and node_id in scope_executed)
            )
            if skip:
                await _run_node(node_id, stop_nodes, scope_executed, activity_timeout)
                return

            _inp, _cfg = self._extract_node_payload(
                node, node.get("data", {}) or {}, activity_key
            )
            node_input = {**_cfg, **_inp}

            row_id = await _record_control_flow(
                node_id, activity_key, "RUNNING", input_data=node_input
            )

            def _output() -> Any:
                res = context.get(node_id)
                return res.get("data") if isinstance(res, dict) else None

            try:
                await _run_node(node_id, stop_nodes, scope_executed, activity_timeout)
            except ControlFlowSignal:
                # break/continue/end are normal completions of this node
                await _record_control_flow(
                    node_id, activity_key, "COMPLETED", row_id, node_input, _output()
                )
                raise
            except Exception as exc:
                await _record_control_flow(
                    node_id, activity_key, "FAILED", row_id, node_input, _output(), str(exc)
                )
                raise
            await _record_control_flow(
                node_id, activity_key, "COMPLETED", row_id, node_input, _output()
            )

        # Start execution from graph entry node
        start_id = find_start_node_id(workflow_definition)
        root_executed: set[str] = set()
        if start_id:
            await execute_node_and_downstream(start_id, scope_executed=root_executed)
        else:
            for nid in nodes_map.keys():
                if nid not in root_executed:
                    await execute_node_and_downstream(nid, scope_executed=root_executed)