"""Generic Temporal workflow."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError


with workflow.unsafe.imports_passed_through():
    from app.services.graph import (
        EMAIL_ACTIVITY_KEYS,
        S3_ACTIVITY_KEYS,
        compute_execution_order,
        find_email_connection_node,
        find_email_receive_node,
        find_s3_connection_node,
    )

BROWSER_ACTIVITY_PREFIX = "browser_"
BROWSER_OPEN_ACTIVITY_KEY = "browser_open"


@workflow.defn(name="DynamicWorkflow")
class DynamicWorkflow:

    @workflow.run
    async def run(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:

        execution_id = payload["execution_id"]

        workflow_definition = payload[
            "workflow_definition"
        ]

        nodes = {
            node["id"]: node
            for node in workflow_definition["nodes"]
        }

        order = compute_execution_order(
            workflow_definition
        )

        workflow.logger.info(
            f"[WORKFLOW] starting "
            f"workflow_id={payload.get('workflow_id')} "
            f"execution_id={execution_id} "
            f"nodes={order}"
        )

        await workflow.execute_activity(
            "mark_execution_started",
            execution_id,
            schedule_to_close_timeout=timedelta(
                seconds=30
            ),
        )

         # ---------------------------------------------------------
        # Runtime context
        # ---------------------------------------------------------
        #
        # This context exists only for this workflow execution.
        #
        # It is NOT saved as part of the workflow definition.
        #
        # Example:
        #
        # {
        #     "browser_session_id": "browser_abc123"
        # }
        #
        # browser_open creates the session.
        # Every following browser activity receives the same session.
        #

        context: dict[str, Any] = {}

        browser_session_id: str | None = None

        try:

            for node_id in order:

                node = nodes[node_id]

                data = node.get(
                    "data",
                    {},
                ) or {}

                activity_key = (
                    node.get("activity_key")
                    or node.get("type")
                )

                if not activity_key:
                    raise ApplicationError(
                        f"Node '{node_id}' does not contain "
                        "activity_key or type",
                        non_retryable=True,
                    )

                workflow.logger.info(
                    f"[WORKFLOW] executing node: "
                    f"node_id={node_id} "
                    f"activity={activity_key}"
                )

                # -------------------------------------------------
                # Email connection handling
                # -------------------------------------------------

                email_connection_node_id = None
                if activity_key in EMAIL_ACTIVITY_KEYS:
                    email_connection_node_id = (
                        find_email_connection_node(
                            workflow_definition,
                            node_id,
                        )
                    )

                email_receive_node_id = None
                if activity_key in (
                    "email_reply",
                    "email_forward",
                    "email_move",
                    "email_delete",
                    "email_mark_read",
                ):
                    email_receive_node_id = (
                        find_email_receive_node(
                            workflow_definition,
                            node_id,
                        )
                    )

                # -------------------------------------------------
                # S3 connection handling
                # -------------------------------------------------

                s3_connection_node_id = None
                if activity_key in S3_ACTIVITY_KEYS:
                    s3_connection_node_id = (
                        find_s3_connection_node(
                            workflow_definition,
                            node_id,
                        )
                    )

                # Build input/config from the workflow node.
                #
                # Frontend workflow nodes currently store their
                # values inside:
                #
                # data.fields = [
                #     {"label": "...", "value": "..."},
                #     ...
                # ]
                #
                # Keep support for the existing input/config structure
                # (both on ``data`` and at the node top level) so older
                # workflows continue working.

                # Include direct parameters from data (excluding structural keys 'input', 'config', 'fields')
                direct_data = {
                    k: v for k, v in data.items()
                    if k not in ("input", "config", "fields")
                } if isinstance(data, dict) else {}

                input_data = {**direct_data, **dict(data.get("input") or {})}
                if isinstance(node.get("input"), dict):
                    input_data.update(node["input"])

                config = {**direct_data, **dict(data.get("config") or {})}
                if isinstance(node.get("config"), dict):
                    config.update(node["config"])

                # Convert frontend fields into a dictionary.
                fields = data.get("fields") or []

                if fields:
                    field_values: dict[str, Any] = {}
                    for field in fields:
                        if not isinstance(field, dict):
                            continue
                        val = field.get("value")
                        # Priority for field identification:
                        # 1. id
                        # 2. name
                        # 3. key
                        # 4. label as last-resort backward compatibility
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

                        # Keep label as fallback for older activities that might reference label
                        label = field.get("label")
                        if label and str(label) not in field_values:
                            field_values[str(label)] = val

                    # Fields should be treated as activity input.
                    input_data = {
                        **field_values,
                        **input_data,
                    }

                    config = {
                        **field_values,
                        **config,
                    }

                    if activity_key == "http_api_request":
                        # Check whether an explicit body with non-empty content was already configured
                        # in data.config, node.config, data.input, node.input, or
                        # as a field specifically identifying "body" or "payload".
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
                        }
                        http_config_labels = {
                            "request url",
                            "http method",
                            "query params",
                            "query parameters",
                            "body type",
                            "timeout (seconds)",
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

                            # Skip HTTP configuration controls unless it's a file field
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


                result = await workflow.execute_activity(
                    "execute_activity",
                    {
                        "execution_id": execution_id,
                        "node_id": node_id,
                        "activity_key": activity_key,
                        "input_data": input_data,
                        "config": config,
                        "context": context,
                        # Runtime-only value.
                        "browser_session_id": (
                            browser_session_id
                        ),
                        "email_connection_node_id": (
                            email_connection_node_id
                        ),
                        "email_receive_node_id": (
                            email_receive_node_id
                        ),
                        "s3_connection_node_id": (
                            s3_connection_node_id
                        ),
                    },
                    schedule_to_close_timeout=timedelta(
                        minutes=5
                    ),
                )

                context[node_id] = result

                if not result.get("success"):
                    raise ApplicationError(
                        f"Node '{node_id}' "
                        f"({activity_key}) failed: "
                        f"{result.get('error')}",
                        non_retryable=True,
                    )

                # -------------------------------------------------
                # Browser session propagation
                # -------------------------------------------------
                #
                # browser_open creates the browser.
                #
                # Example result:
                #
                # {
                #     "success": true,
                #     "data": {
                #         "session_id": "browser_abc123"
                #     }
                # }
                #
                # Store it in runtime memory.
                #
                # The NEXT activity automatically receives it.
                #

                if activity_key == BROWSER_OPEN_ACTIVITY_KEY:

                    browser_data = (
                        result.get("data")
                        or {}
                    )

                    created_session_id = (
                        browser_data.get(
                            "session_id"
                        )
                    )

                    if (
                        not isinstance(
                            created_session_id,
                            str,
                        )
                        or not created_session_id.strip()
                    ):

                        raise ApplicationError(
                            "browser_open completed successfully "
                            "but did not return a valid session_id",
                            non_retryable=True,
                        )

                    browser_session_id = (
                        created_session_id.strip()
                    )

                    workflow.logger.info(
                        f"[WORKFLOW] browser session created "
                        f"execution_id={execution_id} "
                        f"session_id={browser_session_id}"
                    )

                # -------------------------------------------------
                # Log browser session propagation
                # -------------------------------------------------

                elif activity_key.startswith(
                    BROWSER_ACTIVITY_PREFIX
                ):

                    workflow.logger.info(
                        f"[WORKFLOW] browser activity completed "
                        f"node_id={node_id} "
                        f"session_id={browser_session_id}"
                    )

        except Exception as exc:

            await workflow.execute_activity(
                "mark_execution_finished",
                {
                    "execution_id": execution_id,
                    "status": "FAILED",
                    "output_data": context,
                    "error": str(exc),
                },
                schedule_to_close_timeout=timedelta(
                    seconds=30
                ),
            )

            raise

        await workflow.execute_activity(
            "mark_execution_finished",
            {
                "execution_id": execution_id,
                "status": "COMPLETED",
                "output_data": context,
                "error": None,
            },
            schedule_to_close_timeout=timedelta(
                seconds=30
            ),
        )

        workflow.logger.info(
            "[WORKFLOW] workflow completed"
            f"execution_id={execution_id}"
        )

<<<<<<< Updated upstream
        return context
=======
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

        # Use activity_timeout if provided, else preserve default 5 minutes
        timeout_delta = (
            timedelta(seconds=max(1.0, activity_timeout))
            if activity_timeout is not None
            else timedelta(minutes=5)
        )

        result = await workflow.execute_activity(
            "execute_activity",
            {
                "execution_id": execution_id,
                "node_id": node_id,
                "activity_key": activity_key,
                "input_data": input_data,
                "config": config,
                "context": context,
                "browser_session_id": browser_session_id,
                "email_connection_node_id": email_connection_node_id,
                "email_receive_node_id": email_receive_node_id,
                "s3_connection_node_id": s3_connection_node_id,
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
            activity_key = str(node.get("activity_key") or node.get("type") or "").strip()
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
                context[node_id] = result

                for e in outgoing_map.get(node_id, []):
                    tgt = e.get("target")
                    if tgt and tgt not in scope_executed:
                        await execute_node_and_downstream(tgt, stop_nodes, scope_executed, activity_timeout)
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

                    if any(h in ("true", "then", "yes", "1") for h in handle_strs):
                        true_edges.append(tgt)
                    elif any(h in ("false", "else", "no", "0") for h in handle_strs):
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
                switch_val = safe_eval(node_params.get("value") or node_params.get("expression"), context)
                norm_val = str(switch_val).strip().lower()
                context[node_id] = {"success": True, "data": {"value": switch_val}}

                matched_targets: list[str] = []
                default_targets: list[str] = []
                for e in outgoing_map.get(node_id, []):
                    data = e.get("data") if isinstance(e.get("data"), dict) else {}
                    handles = [
                        e.get("sourceHandle"),
                        e.get("source_handle"),
                        e.get("handle"),
                        e.get("label"),
                        data.get("case"),
                        data.get("value"),
                        data.get("sourceHandle"),
                        data.get("source_handle"),
                        data.get("handle"),
                        data.get("label"),
                    ]
                    handle_strs = [str(h).strip().lower() for h in handles if h is not None and str(h).strip()]
                    tgt = e.get("target")
                    if not tgt:
                        continue
                    if norm_val in handle_strs or any(str(h) == str(switch_val) for h in handles if h is not None):
                        matched_targets.append(tgt)
                    elif any(h in ("default", "fallback", "else") for h in handle_strs):
                        default_targets.append(tgt)

                targets_to_run = [matched_targets[0]] if matched_targets else (default_targets[:1] if default_targets else [])
                for tgt in targets_to_run:
                    if tgt not in scope_executed:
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
                            continue
                finally:
                    if prev_index is not None:
                        context["currentIndex"] = prev_index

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
                child_input = resolve_value(node_params.get("input_data") or node_params.get("input") or {}, context, strict=False)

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
                    },
                    id=child_exec_id,
                )
                context[node_id] = {"success": True, "data": child_res}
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
            activity_key = str(
                (node or {}).get("activity_key") or (node or {}).get("type") or ""
            ).strip()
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
>>>>>>> Stashed changes
