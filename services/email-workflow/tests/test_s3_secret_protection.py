"""Tests for S3 credential encryption and masking across workflows, activities, and execution outputs."""

from __future__ import annotations

import copy
import json
import os
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.fernet import Fernet

os.environ.setdefault("ENCRYPTION_KEY", Fernet.generate_key().decode())

import pytest  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.activities.http_request import (  # noqa: E402
    ENC_PREFIX,
    MASK_PLACEHOLDER,
    encrypt_http_node_secrets,
    mask_encrypted_values,
    mask_http_node_secrets,
)
from app.activities.s3 import S3ConnectionActivity  # noqa: E402
from app.models.execution import ActivityExecution, WorkflowExecution  # noqa: E402
from app.models.s3 import S3Connection  # noqa: E402
from app.schemas.agentic_workflow import PublishedApiRunResponse, PublishedWorkflowItem  # noqa: E402
from app.schemas.execution import ActivityExecutionOut, ExecutionEventOut, WorkflowExecutionOut  # noqa: E402
from app.services.agentic_workflow import _extract_prefilled_inputs  # noqa: E402
from app.temporal import activities as temporal_activities  # noqa: E402


def test_mask_encrypted_values_masks_s3_keys_everywhere_in_execution_payload():
    raw_output = {
        "workflow": {"workflow_id": 10001, "execution_id": 700},
        "variables": {
            "prefix": "testing",
            "region": "ap-south-1",
            "bucket_name": "the-doc-forensics",
            "access_key_id": "AKIAEXAMPLEKEY123456",
            "secret_access_key": "superSecretAccessKeyValue1234567890",
        },
        "start_master": {
            "data": {
                "bucket_name": "the-doc-forensics",
                "access_key_id": "AKIAEXAMPLEKEY123456",
                "secret_access_key": "superSecretAccessKeyValue1234567890",
            },
            "success": True,
        },
        "last_workflow": {
            "variables": {
                "access_key_id": "AKIAEXAMPLEKEY123456",
                "secret_access_key": "superSecretAccessKeyValue1234567890",
            },
        },
        "stage_0_wf_25": {
            "data": {
                "variables": {
                    "aws_access_key_id": "AKIAEXAMPLEKEY123456",
                    "aws_secret_access_key": "superSecretAccessKeyValue1234567890",
                },
                "workflow_definition": {
                    "nodes": [
                        {
                            "id": "node_14",
                            "type": "activity",
                            "data": {
                                "type": "s3_connection",
                                "config": {
                                    "region": "ap-south-1",
                                    "bucket_name": "the-doc-forensics",
                                    "access_key_id": "AKIAEXAMPLEKEY123456",
                                    "secret_access_key": "superSecretAccessKeyValue1234567890",
                                },
                            },
                        },
                        {
                            "id": "node_tpl",
                            "type": "activity",
                            "data": {
                                "type": "s3_connection",
                                "config": {
                                    "access_key_id": "{{variables.access_key_id}}",
                                    "secret_access_key": "{{variables.secret_access_key}}",
                                },
                            },
                        },
                    ],
                },
            },
        },
    }

    masked = mask_encrypted_values(raw_output)
    serialized = json.dumps(masked)

    assert "AKIAEXAMPLEKEY123456" not in serialized
    assert "superSecretAccessKeyValue1234567890" not in serialized
    assert masked["variables"]["access_key_id"] == MASK_PLACEHOLDER
    assert masked["variables"]["secret_access_key"] == MASK_PLACEHOLDER
    assert masked["start_master"]["data"]["access_key_id"] == MASK_PLACEHOLDER
    assert masked["start_master"]["data"]["secret_access_key"] == MASK_PLACEHOLDER
    assert masked["last_workflow"]["variables"]["access_key_id"] == MASK_PLACEHOLDER
    assert masked["last_workflow"]["variables"]["secret_access_key"] == MASK_PLACEHOLDER
    assert masked["stage_0_wf_25"]["data"]["variables"]["aws_access_key_id"] == MASK_PLACEHOLDER
    assert masked["stage_0_wf_25"]["data"]["variables"]["aws_secret_access_key"] == MASK_PLACEHOLDER
    node_cfg = masked["stage_0_wf_25"]["data"]["workflow_definition"]["nodes"][0]["data"]["config"]
    assert node_cfg["access_key_id"] == MASK_PLACEHOLDER
    assert node_cfg["secret_access_key"] == MASK_PLACEHOLDER
    assert node_cfg["bucket_name"] == "the-doc-forensics"
    # Template expressions remain intact
    tpl_cfg = masked["stage_0_wf_25"]["data"]["workflow_definition"]["nodes"][1]["data"]["config"]
    assert tpl_cfg["access_key_id"] == "{{variables.access_key_id}}"
    assert tpl_cfg["secret_access_key"] == "{{variables.secret_access_key}}"


def test_execution_and_published_response_schemas_mask_s3_credentials():
    raw_vars = {
        "bucket_name": "the-doc-forensics",
        "access_key_id": "AKIAEXAMPLEKEY123456",
        "secret_access_key": "superSecretAccessKeyValue1234567890",
    }

    act_out = ActivityExecutionOut.model_validate(
        {
            "node_id": "node_14",
            "activity_key": "s3_connection",
            "status": "COMPLETED",
            "input_data": dict(raw_vars),
            "output_data": dict(raw_vars),
        }
    )
    assert act_out.input_data["access_key_id"] == MASK_PLACEHOLDER
    assert act_out.input_data["secret_access_key"] == MASK_PLACEHOLDER
    assert act_out.output_data["access_key_id"] == MASK_PLACEHOLDER
    assert act_out.output_data["secret_access_key"] == MASK_PLACEHOLDER

    wf_out = WorkflowExecutionOut.model_validate(
        {
            "execution_id": "exec_123",
            "status": "COMPLETED",
            "result": {"variables": dict(raw_vars)},
            "activities": [act_out],
        }
    )
    assert wf_out.result["variables"]["access_key_id"] == MASK_PLACEHOLDER
    assert wf_out.result["variables"]["secret_access_key"] == MASK_PLACEHOLDER

    pub_out = PublishedApiRunResponse.model_validate(
        {
            "execution_id": "exec_123",
            "project_id": "10",
            "published_version": "1.11.0",
            "status": "COMPLETED",
            "output": {"variables": dict(raw_vars)},
            "activities": [act_out],
        }
    )
    assert pub_out.output["variables"]["access_key_id"] == MASK_PLACEHOLDER
    assert pub_out.output["variables"]["secret_access_key"] == MASK_PLACEHOLDER

    ev_out = ExecutionEventOut.model_validate(
        {
            "type": "activity",
            "node_id": "node_14",
            "activity_key": "s3_connection",
            "status": "COMPLETED",
            "input_data": dict(raw_vars),
            "output_data": {"variables": dict(raw_vars)},
        }
    )
    assert ev_out.input_data["access_key_id"] == MASK_PLACEHOLDER
    assert ev_out.output_data["variables"]["secret_access_key"] == MASK_PLACEHOLDER


def test_s3_connection_node_encrypts_at_rest_masks_on_read_and_omits_from_prefill():
    wf_json = {
        "nodes": [
            {
                "id": "node_s3",
                "type": "activity",
                "data": {
                    "type": "s3_connection",
                    "activityKey": "s3_connection",
                    "config": {
                        "region": "ap-south-1",
                        "bucket_name": "the-doc-forensics",
                        "access_key_id": "AKIAEXAMPLEKEY123456",
                        "secret_access_key": "superSecretAccessKeyValue1234567890",
                    },
                },
            }
        ],
        "edges": [],
    }

    encrypted = encrypt_http_node_secrets(wf_json)
    enc_cfg = encrypted["nodes"][0]["data"]["config"]
    assert enc_cfg["access_key_id"].startswith(ENC_PREFIX)
    assert enc_cfg["secret_access_key"].startswith(ENC_PREFIX)
    assert "AKIAEXAMPLEKEY123456" not in json.dumps(encrypted)
    assert "superSecretAccessKeyValue1234567890" not in json.dumps(encrypted)

    masked = mask_http_node_secrets(encrypted)
    masked_cfg = masked["nodes"][0]["data"]["config"]
    assert masked_cfg["access_key_id"] == MASK_PLACEHOLDER
    assert masked_cfg["secret_access_key"] == MASK_PLACEHOLDER

    # Re-saving with masked "****" preserves stored ciphertext
    resaved = encrypt_http_node_secrets(copy.deepcopy(masked), existing_workflow_json=encrypted)
    resaved_cfg = resaved["nodes"][0]["data"]["config"]
    assert resaved_cfg["access_key_id"] == enc_cfg["access_key_id"]
    assert resaved_cfg["secret_access_key"] == enc_cfg["secret_access_key"]

    # Prefilled inputs for View API cURL must not leak encrypted or plaintext keys
    prefilled = _extract_prefilled_inputs(
        [
            PublishedWorkflowItem(
                id="1",
                name="S3 Flow",
                version="1.0.0",
                status="PUBLISHED",
                workflow_json=encrypted,
            )
        ]
    )
    assert "access_key_id" not in prefilled["input_data"]
    assert "secret_access_key" not in prefilled["input_data"]
    assert ENC_PREFIX not in json.dumps(prefilled)


@pytest.mark.asyncio
async def test_s3_connection_activity_decrypts_enc_v1_and_rejects_masked_placeholder(tmp_path, monkeypatch):
    from app.activities import s3 as s3_module

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 's3_conn.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(S3Connection.__table__.create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(s3_module, "SessionLocal", session_factory)

    activity = S3ConnectionActivity()

    # Rejects masked placeholder
    bad_res = await activity.run(
        input_data={
            "bucket_name": "the-doc-forensics",
            "region": "ap-south-1",
            "access_key_id": MASK_PLACEHOLDER,
            "secret_access_key": MASK_PLACEHOLDER,
        },
        config={},
        context={},
    )
    assert bad_res["success"] is False
    assert MASK_PLACEHOLDER in (bad_res.get("error") or "")

    # Decrypts enc:v1:... before storing in S3Connection
    encrypted_wf = encrypt_http_node_secrets(
        {
            "nodes": [
                {
                    "id": "node_s3",
                    "type": "activity",
                    "data": {
                        "type": "s3_connection",
                        "config": {
                            "bucket_name": "the-doc-forensics",
                            "region": "ap-south-1",
                            "access_key_id": "AKIAEXAMPLEKEY123456",
                            "secret_access_key": "superSecretAccessKeyValue1234567890",
                        },
                    },
                }
            ],
            "edges": [],
        }
    )
    cfg = encrypted_wf["nodes"][0]["data"]["config"]
    ok_res = await activity.run(input_data=dict(cfg), config=dict(cfg), context={})
    assert ok_res["success"] is True

    async with session_factory() as db:
        row = (await db.execute(S3Connection.__table__.select())).mappings().one()
        from docforensic_common.security.crypto import decrypt

        assert decrypt(row["access_key_id_encrypted"]) == "AKIAEXAMPLEKEY123456"
        assert decrypt(row["secret_access_key_encrypted"]) == "superSecretAccessKeyValue1234567890"

    await engine.dispose()


@pytest.mark.asyncio
async def test_temporal_activities_mask_s3_secrets_in_db_and_sse(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'temporal_s3.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(WorkflowExecution.__table__.create)
        await conn.run_sync(ActivityExecution.__table__.create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    monkeypatch.setattr(temporal_activities, "SessionLocal", session_factory)
    published_events: list[dict] = []

    async def fake_publish(execution_id, event):
        published_events.append(event)

    monkeypatch.setattr(temporal_activities, "publish_execution_event", fake_publish)

    async with session_factory() as db:
        wf_exec = WorkflowExecution(
            execution_key="exec_s3_test",
            workflow_id=1,
            status="RUNNING",
            input_data={},
        )
        db.add(wf_exec)
        await db.commit()
        await db.refresh(wf_exec)
        exec_id = wf_exec.id

    secret_vars = {
        "bucket_name": "the-doc-forensics",
        "region": "ap-south-1",
        "access_key_id": "AKIAEXAMPLEKEY123456",
        "secret_access_key": "superSecretAccessKeyValue1234567890",
    }

    await temporal_activities.record_control_flow_node(
        {
            "execution_id": exec_id,
            "node_id": "start_master",
            "activity_key": "start",
            "status": "COMPLETED",
            "input_data": {"input_data": dict(secret_vars)},
            "output_data": dict(secret_vars),
        }
    )

    await temporal_activities.mark_execution_finished(
        {
            "execution_id": exec_id,
            "status": "COMPLETED",
            "output_data": {"variables": dict(secret_vars)},
            "error": None,
        }
    )

    async with session_factory() as db:
        wf_row = (await db.execute(WorkflowExecution.__table__.select())).mappings().one()
        act_row = (await db.execute(ActivityExecution.__table__.select())).mappings().one()
        for blob in (wf_row["output_data"], act_row["input_data"], act_row["output_data"]):
            text = json.dumps(blob)
            assert "AKIAEXAMPLEKEY123456" not in text
            assert "superSecretAccessKeyValue1234567890" not in text

    for ev in published_events:
        ev_text = json.dumps(ev, default=str)
        assert "AKIAEXAMPLEKEY123456" not in ev_text
        assert "superSecretAccessKeyValue1234567890" not in ev_text

    await engine.dispose()

