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

        return context