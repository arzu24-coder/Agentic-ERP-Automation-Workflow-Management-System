"""Generic Temporal workflow."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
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
                # Frontend workflow nodes may store their values inside:
                # 1. data.fields (array of {id/name/key/label, value} OR dict)
                # 2. data.parameters / data.params / data.values / data.form / data.properties
                # 3. node.parameters / node.params
                # 4. directly as properties on data (e.g. data["files"])
                # 5. data.input / node.input
                # 6. data.config / node.config

                SYSTEM_KEYS = {
                    "id", "type", "activity_key", "label", "name", "description",
                    "category", "executor_type", "version", "icon", "color",
                    "fields", "input", "config", "parameters", "params", "values",
                    "form", "properties", "custom_node_fields", "is_configured",
                    "position", "positionAbsolute", "width", "height", "selected",
                    "dragging", "sourcePosition", "targetPosition",
                }

                extracted_data: dict[str, Any] = {}

                # 1. Direct properties on data (e.g. data["files"], data["output_filename"])
                if isinstance(data, dict):
                    for k, v in data.items():
                        if k not in SYSTEM_KEYS and v is not None:
                            extracted_data[k] = v

                # 2. Intermediate parameter containers
                for container in (
                    node.get("parameters"),
                    node.get("params"),
                    data.get("parameters"),
                    data.get("params"),
                    data.get("values"),
                    data.get("form"),
                    data.get("properties"),
                ):
                    if isinstance(container, dict):
                        for k, v in container.items():
                            if v is not None:
                                extracted_data[k] = v

                # 3. Frontend fields (supports both list of field objects and dict)
                fields = data.get("fields") or []
                if isinstance(fields, dict):
                    for k, v in fields.items():
                        if v is not None:
                            extracted_data[str(k)] = v
                elif isinstance(fields, list):
                    field_values: dict[str, Any] = {}
                    for field in fields:
                        if not isinstance(field, dict):
                            continue
                        val = field.get("value")
                        if val is None and "default" in field:
                            val = field.get("default")

                        keys_to_set = set()
                        for attr in ("id", "name", "key", "label"):
                            k = field.get(attr)
                            if k:
                                k_str = str(k).strip()
                                keys_to_set.add(k_str)
                                norm_k = k_str.lower().replace(" ", "_").replace("-", "_")
                                keys_to_set.add(norm_k)
                                if norm_k in ("input_files", "input_file"):
                                    keys_to_set.add("files" if "files" in norm_k else "file")
                        for k_to_set in keys_to_set:
                            field_values[k_to_set] = val

                    extracted_data.update(field_values)

                # 4. Explicit input & config from data or node
                input_data = dict(data.get("input") or {})
                if isinstance(node.get("input"), dict):
                    input_data.update(node["input"])

                config = dict(data.get("config") or {})
                if isinstance(node.get("config"), dict):
                    config.update(node["config"])

                # Combine: extracted_data is base, explicit input/config overrides
                input_data = {
                    **extracted_data,
                    **input_data,
                }

                config = {
                    **extracted_data,
                    **config,
                }

                    if activity_key == "http_api_request":
                        # Check whether an explicit body was already configured
                        # in data.config, node.config, data.input, node.input, or
                        # as a field specifically identifying "body" or "payload".
                        has_explicit_body = (
                            (isinstance(data.get("config"), dict) and data["config"].get("body") is not None)
                            or (isinstance(node.get("config"), dict) and node["config"].get("body") is not None)
                            or (isinstance(data.get("input"), dict) and data["input"].get("body") is not None)
                            or (isinstance(node.get("input"), dict) and node["input"].get("body") is not None)
                            or any(
                                isinstance(f, dict)
                                and str(
                                    f.get("id")
                                    or f.get("name")
                                    or f.get("key")
                                ).strip().lower()
                                in ("body", "payload")
                                for f in fields
                            )
                        )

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

        return context