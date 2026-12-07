"""Unit and service tests for Agentic Workflows and Published Workflows.

Tests all requirements:
- Old phase3_workflows is untouched.
- agentic_workflows holds workflow metadata and user assignment (without workflow_json).
- published_workflows stores working drafts (status='DRAFT') and immutable published versions (status='PUBLISHED').
- PM sees only published workflows (status='PUBLISHED'); working drafts remain isolated.
- Semantic versioning (v1.0.0, v1.0.1, restore).
- Main Workflow creation referencing published workflows.
"""

from __future__ import annotations

import copy
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

from docforensic_common.exceptions.http import (
    BadRequestException,
    ConflictException,
    NotFoundException,
)
from fastapi import HTTPException

from app.models.agentic_workflow import AgenticWorkflow
from app.models.execution import WorkflowExecution
from app.models.project import Project
from app.models.published_workflow import PublishedWorkflow
from app.models.users import User
from app.schemas.agentic_workflow import (
    AgenticWorkflowAddRequest,
    DraftSaveRequest,
    MainWorkflowPublishRequest,
    MainWorkflowSaveRequest,
    PublishedApiRunRequest,
    WorkflowImportRequest,
    WorkflowPublishRequest,
)
from app.services import agentic_workflow as agentic_service
from app.services.agentic_workflow import calculate_next_semantic_version

VALID_CANVAS = {
    "nodes": [
        {
            "id": "start_1",
            "type": "start",
            "position": {"x": 250, "y": 100},
            "data": {"label": "Start"},
        },
        {
            "id": "end_1",
            "type": "end",
            "position": {"x": 250, "y": 300},
            "data": {"label": "End"},
        },
    ],
    "edges": [
        {"id": "e1-2", "source": "start_1", "target": "end_1"}
    ],
}


class TestSchemaValidation(unittest.TestCase):
    """Verify Phase 1 modal accepts exactly workflow_name and assigned_to."""

    def test_add_workflow_modal_schema_validation(self):
        payload = AgenticWorkflowAddRequest(
            workflow_name="Invoice Extraction",
            assigned_to=3,
        )
        self.assertEqual(payload.workflow_name, "Invoice Extraction")
        self.assertEqual(payload.assigned_to, 3)

        # Accepts alias assigned_user_id
        payload_alias = AgenticWorkflowAddRequest(
            workflow_name="Invoice Extraction",
            assigned_user_id=3,
        )
        self.assertEqual(payload_alias.assigned_to, 3)

        with self.assertRaises(ValidationError):
            AgenticWorkflowAddRequest(workflow_name="", assigned_to=1)

        with self.assertRaises(ValidationError):
            AgenticWorkflowAddRequest(workflow_name="Valid", assigned_to=0)

    def test_semantic_versioning(self):
        """Verify semantic version bump logic."""
        self.assertEqual(calculate_next_semantic_version(None), "v1.0.0")
        self.assertEqual(calculate_next_semantic_version("v1.0.0", bump_type="patch"), "v1.0.1")
        self.assertEqual(calculate_next_semantic_version("v1.0.0", bump_type="minor"), "v1.1.0")
        self.assertEqual(calculate_next_semantic_version("v1.0.0", bump_type="major"), "v2.0.0")

        # Without 'v' prefix (as seen in frontend modal: 1.0.0 -> 1.0.1, 1.1.0, 2.0.0)
        self.assertEqual(calculate_next_semantic_version("1.0.0", bump_type="patch"), "1.0.1")
        self.assertEqual(calculate_next_semantic_version("1.0.0", bump_type="minor"), "1.1.0")
        self.assertEqual(calculate_next_semantic_version("1.0.0", bump_type="major"), "2.0.0")

    def test_publish_modal_schema_payload_variants(self):
        """Verify modal form fields: radio bump_type/version_name, proposed_version, release_comments."""
        # 1. Radio selected: Minor + Release Comments
        p1 = WorkflowPublishRequest(bump_type="minor", release_comments="New extraction model")
        self.assertEqual(p1.bump_type, "minor")
        self.assertEqual(p1.release_comments, "New extraction model")

        # 2. Field named version_name="minor" (from radio group 'Version Name *')
        p2 = WorkflowPublishRequest(version_name="minor", comments="Bug fixes")
        self.assertEqual(p2.bump_type, "minor")
        self.assertEqual(p2.release_comments, "Bug fixes")

        # 3. Form sends proposed_version="1.1.0"
        p3 = WorkflowPublishRequest(proposed_version="1.1.0", release_comments="Minor update")
        self.assertEqual(p3.version, "1.1.0")
        self.assertEqual(p3.proposed_version, "1.1.0")

        # 4. Form sends version_name="1.0.0"
        p4 = WorkflowPublishRequest(version_name="1.0.0", description="Initial release")
        self.assertEqual(p4.version, "1.0.0")
        self.assertEqual(p4.release_comments, "Initial release")


class TestPermissions(unittest.TestCase):
    def test_permission_assigned_user_allowed(self):
        wf = AgenticWorkflow(id=1, workflow_name="Test", assigned_to=5, created_by="PM_User")
        agentic_service.verify_workflow_edit_permission(wf, auth_user_id=5)

    def test_permission_unassigned_user_forbidden(self):
        wf = AgenticWorkflow(id=1, workflow_name="Test", assigned_to=5, created_by="PM_User")
        with self.assertRaises(HTTPException) as ctx:
            agentic_service.verify_workflow_edit_permission(
                wf, auth_user_id=99, auth_user_name="Other_User"
            )
        self.assertEqual(ctx.exception.status_code, 403)


class TestAgenticWorkflowAsync(unittest.IsolatedAsyncioTestCase):
    async def test_pm_create_agentic_workflow(self):
        mock_db = AsyncMock()

        project = Project(id=1, project_name="Finance Workspace", created_by="Arzu Mehreen")
        user = User(id=5, full_name="Arzu", email="arzu@tdf.com", is_active=True)

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "from users" in stmt_str:
                mock_res.scalar_one_or_none.return_value = user
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = None
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        payload = AgenticWorkflowAddRequest(
            workflow_name="Invoice Processing",
            assigned_to=5,
        )

        wf = await agentic_service.create_agentic_workflow(
            db=mock_db,
            project_id=1,
            payload=payload,
            creator_name="PM_User",
        )

        self.assertEqual(wf.workflow_name, "Invoice Processing")
        self.assertEqual(wf.assigned_to, 5)
        self.assertEqual(wf.status, "DRAFT")
        self.assertEqual(wf.version, "v1.0.0")
        self.assertEqual(wf.created_by, "Arzu Mehreen")
        self.assertIsNone(wf.workflow_json)
        self.assertEqual(mock_db.add.call_count, 1)
        self.assertEqual(mock_db.commit.await_count, 1)

    async def test_team_member_save_draft_stays_draft(self):
        mock_db = AsyncMock()

        wf = AgenticWorkflow(id=1, project_id=10, workflow_name="Invoice", assigned_to=5, status="DRAFT", workflow_json=VALID_CANVAS)

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = wf
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        updated_canvas = copy.deepcopy(VALID_CANVAS)
        updated_canvas["nodes"].append({
            "id": "node_new",
            "type": "log_message",
            "position": {"x": 100, "y": 200},
            "data": {},
        })

        res = await agentic_service.save_workflow_draft(
            db=mock_db,
            workflow_id=1,
            payload=DraftSaveRequest(workflow_json=updated_canvas),
            user_name="Arzu",
        )

        self.assertEqual(res["status"], "DRAFT")
        self.assertEqual(len(res["workflow_json"]["nodes"]), 3)
        self.assertEqual(wf.status, "DRAFT")
        self.assertEqual(wf.workflow_json, updated_canvas)

    async def test_team_member_publish_workflow_v1_0_0(self):
        mock_db = AsyncMock()

        wf = AgenticWorkflow(id=1, project_id=10, workflow_name="Invoice", assigned_to=5, status="DRAFT", version="v1.0.0", workflow_json=VALID_CANVAS)

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = wf
            elif "count(published_workflows.id)" in stmt_str:
                mock_res.scalar.return_value = 0
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        published = await agentic_service.publish_agentic_workflow(
            db=mock_db,
            workflow_id=1,
            payload=WorkflowPublishRequest(bump_type="patch"),
            publisher_name="Arzu",
        )

        self.assertEqual(published.status, "PUBLISHED")
        self.assertEqual(published.version, "v1.0.0")
        self.assertEqual(published.published_by, "Arzu")
        self.assertEqual(wf.status, "PUBLISHED")

    async def test_team_member_publish_bump_to_v1_0_1(self):
        mock_db = AsyncMock()

        wf = AgenticWorkflow(id=1, project_id=10, workflow_name="Invoice", assigned_to=5, status="PUBLISHED", version="v1.0.0", workflow_json=VALID_CANVAS)

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = wf
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = ["v1.0.0"]
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        published = await agentic_service.publish_agentic_workflow(
            db=mock_db,
            workflow_id=1,
            payload=WorkflowPublishRequest(bump_type="patch"),
            publisher_name="Arzu",
        )

        self.assertEqual(published.status, "PUBLISHED")
        self.assertEqual(published.version, "v1.0.1")
        # agentic_workflows keeps its own version; only published_workflows gets v1.0.1
        self.assertEqual(wf.version, "v1.0.0")

    def _publish_db(self, wf, published_versions):
        mock_db = AsyncMock()

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = wf
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = list(published_versions)
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)
        return mock_db

    async def test_publish_new_version_does_not_change_agentic_workflow_row(self):
        """Workflow 12 is at v1.1.0; publishing v1.2.0 writes only to published_workflows."""
        canvas = copy.deepcopy(VALID_CANVAS)
        wf = AgenticWorkflow(
            id=12, project_id=10, workflow_name="Invoice", assigned_to=5,
            status="DRAFT", version="v1.1.0", workflow_json=canvas,
        )
        mock_db = self._publish_db(wf, ["v1.1.0", "v1.0.0"])

        for payload in (WorkflowPublishRequest(version="v1.2.0"), WorkflowPublishRequest(bump_type="minor")):
            mock_db.add.reset_mock()
            published = await agentic_service.publish_agentic_workflow(
                db=mock_db, workflow_id=12, payload=payload, publisher_name="Arzu"
            )
            self.assertEqual(published.version, "v1.2.0")
            self.assertEqual(published.workflow_json, canvas)
            mock_db.add.assert_called_once_with(published)  # only the published_workflows row is added

        self.assertEqual(wf.version, "v1.1.0")
        self.assertIs(wf.workflow_json, canvas)
        self.assertEqual(wf.status, "PUBLISHED")

    async def test_publish_rejects_already_published_version(self):
        wf = AgenticWorkflow(
            id=12, project_id=10, workflow_name="Invoice", assigned_to=5,
            status="DRAFT", version="v1.1.0", workflow_json=copy.deepcopy(VALID_CANVAS),
        )
        mock_db = self._publish_db(wf, ["v1.1.0"])

        with self.assertRaises(ConflictException):
            await agentic_service.publish_agentic_workflow(
                db=mock_db, workflow_id=12, payload=WorkflowPublishRequest(version="1.1.0")
            )
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    async def test_publish_bump_skips_versions_already_published(self):
        wf = AgenticWorkflow(
            id=12, project_id=10, workflow_name="Invoice", assigned_to=5,
            status="DRAFT", version="v1.0.0", workflow_json=copy.deepcopy(VALID_CANVAS),
        )
        # latest is v1.0.1, but v1.0.2 already exists from an earlier explicit publish
        mock_db = self._publish_db(wf, ["v1.0.1", "v1.0.2", "v1.0.0"])

        published = await agentic_service.publish_agentic_workflow(
            db=mock_db, workflow_id=12, payload=WorkflowPublishRequest(bump_type="patch")
        )
        self.assertEqual(published.version, "v1.0.3")

    async def test_team_member_publish_with_frontend_explicit_version(self):
        mock_db = AsyncMock()
        wf = AgenticWorkflow(id=1, project_id=10, workflow_name="Invoice", assigned_to=5, status="DRAFT", version="v1.0.0", workflow_json=VALID_CANVAS)

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = wf
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        published = await agentic_service.publish_agentic_workflow(
            db=mock_db,
            workflow_id=1,
            payload=WorkflowPublishRequest(version="v2.5.0"),
            publisher_name="Arzu",
        )

        self.assertEqual(published.status, "PUBLISHED")
        self.assertEqual(published.version, "v2.5.0")
        self.assertEqual(wf.version, "v1.0.0")

    async def test_team_member_publish_with_reactflow_activity_wrapper_node(self):
        """Nodes with type='activity' resolve their real activityKey from data."""
        mock_db = AsyncMock()
        reactflow_canvas = {
            "edges": [],
            "nodes": [
                {
                    "id": "node_1_1796110375439",
                    "data": {
                        "type": "declared_variable",
                        "label": "Declared Variable",
                        "config": {
                            "variables": [{"name": "hgfd", "value": "jhgf"}],
                        },
                        "activityId": 84,
                        "activityKey": "declared_variable",
                    },
                    "type": "activity",
                    "position": {"x": 620, "y": 140},
                }
            ],
        }
        wf = AgenticWorkflow(
            id=3,
            project_id=3,
            workflow_name="Declared Var WF",
            assigned_to=5,
            status="DRAFT",
            version="v1.0.0",
            workflow_json=reactflow_canvas,
        )

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = wf
            elif "count(published_workflows.id)" in stmt_str:
                mock_res.scalar.return_value = 0
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        published = await agentic_service.publish_agentic_workflow(
            db=mock_db,
            workflow_id=3,
            payload=WorkflowPublishRequest(),
            publisher_name="Arzu",
        )

        self.assertEqual(published.status, "PUBLISHED")
        self.assertEqual(published.workflow_id, 3)

    async def test_publish_rejects_activity_wrapper_without_activity_key(self):
        """A bare type='activity' node with no underlying activityKey still fails validation."""
        mock_db = AsyncMock()
        invalid_canvas = {
            "edges": [],
            "nodes": [
                {
                    "id": "node_bad",
                    "type": "activity",
                    "data": {"label": "Unconfigured"},
                }
            ],
        }
        wf = AgenticWorkflow(
            id=99,
            project_id=3,
            workflow_name="Invalid WF",
            assigned_to=5,
            status="DRAFT",
            version="v1.0.0",
            workflow_json=invalid_canvas,
        )

        def mock_execute(stmt):
            mock_res = MagicMock()
            if "from agentic_workflows" in str(stmt).lower():
                mock_res.scalar_one_or_none.return_value = wf
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        with self.assertRaises(BadRequestException):
            await agentic_service.publish_agentic_workflow(
                db=mock_db,
                workflow_id=99,
                payload=WorkflowPublishRequest(),
                publisher_name="Arzu",
            )

    async def test_project_workflow_list_shows_each_workflow_once_with_latest_published_version(self):
        mock_db = AsyncMock()
        project = Project(id=2, project_name="Workspace")
        now = datetime.now(timezone.utc)

        def make_wf(wf_id: int, version: str) -> AgenticWorkflow:
            return AgenticWorkflow(
                id=wf_id, project_id=2, workflow_name=f"WF {wf_id}", status="PUBLISHED",
                version=version, created_at=now, updated_at=now,
            )

        workflows = [make_wf(3, "v1.0.0"), make_wf(2, "v1.0.0"), make_wf(1, "v1.0.0")]
        workflows[0].status = "DRAFT"
        # (workflow_id, version, published_at) rows, newest id first as the query orders them.
        published_rows = [
            (2, "v1.3.0", now),
            (1, "v1.0.1", now),
            (2, "v1.2.0", now),
            (2, "v1.1.0", now),
            (1, "v1.0.0", now),
            (2, "v1.0.0", now),
        ]

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "from published_workflows" in stmt_str:
                mock_res.all.return_value = published_rows
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = workflows
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        results = await agentic_service.list_project_agentic_workflows(mock_db, project_id=2)

        self.assertEqual([r.id for r in results], [3, 2, 1])
        by_id = {r.id: r for r in results}
        self.assertEqual(by_id[2].version, "v1.3.0")
        self.assertEqual(by_id[2].latest_published_version, "v1.3.0")
        self.assertEqual(by_id[1].version, "v1.0.1")
        # Never published: keeps its own draft version.
        self.assertEqual(by_id[3].version, "v1.0.0")
        self.assertIsNone(by_id[3].latest_published_version)
        self.assertIsNone(by_id[3].published_at)

    async def test_pm_published_workflows_view_excludes_drafts(self):
        mock_db = AsyncMock()
        project = Project(id=10, project_name="Finance Workspace")

        user = User(id=5, full_name="Arzu", email="arzu@tdf.com")
        awf1 = AgenticWorkflow(id=1, project_id=10, workflow_name="Published Invoice", assigned_to=5, assigned_user=user)

        pub_row = PublishedWorkflow(
            id=201, project_id=10, workflow_id=1, status="PUBLISHED", version="v1.0.0", published_by="Arzu"
        )

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [pub_row]
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [awf1]
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        results = await agentic_service.list_published_workflows_for_pm(mock_db, project_id=10)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].workflow_name, "Published Invoice")
        self.assertEqual(results[0].latest_published_version, "v1.0.0")
        self.assertEqual(results[0].workflow_status, "PUBLISHED")
        self.assertEqual(results[0].assigned_member.full_name, "Arzu")

    async def test_pm_save_and_publish_main_workflow(self):
        mock_db = AsyncMock()
        project = Project(id=10, project_name="Workspace", status="ACTIVE")

        pub_sub = PublishedWorkflow(
            id=201, project_id=10, workflow_id=1, status="PUBLISHED", version="v1.0.0"
        )

        main_draft = PublishedWorkflow(
            id=999,
            project_id=10,
            workflow_id=10001,
            workflow_json=VALID_CANVAS,
            referenced_workflows=[{"workflow_id": 1, "version": "v1.0.0"}],
            status="DRAFT",
            version="v1.0.0",
            created_by="PM_User",
        )

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [
                    AgenticWorkflow(id=1, project_id=10, workflow_name="WF 1", status="PUBLISHED")
                ]
            elif "in (" in stmt_str or "workflow_id in" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [1]
                mock_res.scalar_one_or_none.return_value = pub_sub
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [1]
                mock_res.scalar_one_or_none.return_value = main_draft
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        published_main = await agentic_service.publish_main_workflow(
            db=mock_db,
            project_id=10,
            payload=MainWorkflowPublishRequest(
                workflow_json=VALID_CANVAS,
                referenced_workflows=[{"workflow_id": 1, "version": "v1.0.0"}],
                proposed_version="1.1.0",
                release_comments="Direct publish without draft save",
            ),
            publisher_name="PM_User",
        )

        self.assertEqual(published_main.status, "PUBLISHED")
        self.assertEqual(published_main.version, "1.1.0")
        self.assertEqual(published_main.release_comments, "Direct publish without draft save")
        self.assertEqual(project.status, "PUBLISHED")
        self.assertEqual(project.version_name, "1.1.0")

    async def test_publish_main_workflow_bumps_version_and_blocks_duplicate_republish(self):
        mock_db = AsyncMock()
        project = Project(id=10, project_name="Workspace", version_name="1.1.0", status="PUBLISHED")
        wf_published = AgenticWorkflow(id=1, project_id=10, workflow_name="WF 1", status="PUBLISHED")

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [wf_published]
            elif "select published_workflows.version" in stmt_str:
                mock_res.scalars.return_value.all.return_value = ["1.1.0"]
                mock_res.scalar_one_or_none.return_value = None
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [1]
                mock_res.scalar_one_or_none.return_value = None
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        # Duplicate explicit version on already-published project must raise ConflictException
        with self.assertRaises(ConflictException):
            await agentic_service.publish_main_workflow(
                db=mock_db,
                project_id=10,
                payload=MainWorkflowPublishRequest(
                    workflow_json=VALID_CANVAS,
                    referenced_workflows=[{"workflow_id": 1, "version": "1.1.0"}],
                    proposed_version="1.1.0",
                ),
                publisher_name="PM_User",
            )

        # Re-publishing with version_name='minor' (no explicit version) bumps 1.1.0 -> 1.2.0 and updates project.version_name
        republished = await agentic_service.publish_main_workflow(
            db=mock_db,
            project_id=10,
            payload=MainWorkflowPublishRequest(
                workflow_json=VALID_CANVAS,
                referenced_workflows=[{"workflow_id": 1, "version": "1.1.0"}],
                version_name="minor",
            ),
            publisher_name="PM_User",
        )
        self.assertEqual(republished.version, "1.2.0")
        self.assertEqual(project.version_name, "1.2.0")
        self.assertEqual(project.status, "PUBLISHED")

    async def test_get_project_published_api_details_fails_when_main_not_published(self):
        mock_db = AsyncMock()
        project = Project(id=10, project_name="Workspace", version_name="v1.0", status="ACTIVE")
        pub_sub = PublishedWorkflow(
            id=101,
            project_id=10,
            workflow_id=1,
            status="PUBLISHED",
            version="1.0.0",
            workflow_json=VALID_CANVAS,
            referenced_workflows=[],
        )

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [pub_sub]
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        with self.assertRaises(NotFoundException):
            await agentic_service.get_project_published_api_details(db=mock_db, project_id=10)

    async def test_publish_main_workflow_blocks_when_project_has_unpublished_workflow(self):
        mock_db = AsyncMock()
        project = Project(id=10, project_name="Workspace", status="ACTIVE")
        wf_published = AgenticWorkflow(id=1, project_id=10, workflow_name="Doc Process", status="PUBLISHED")
        wf_draft = AgenticWorkflow(id=2, project_id=10, workflow_name="Pending Draft", status="DRAFT")

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [wf_published, wf_draft]
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [1]
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        with self.assertRaises(BadRequestException) as ctx:
            await agentic_service.publish_main_workflow(
                db=mock_db,
                project_id=10,
                payload=MainWorkflowPublishRequest(
                    workflow_json=VALID_CANVAS,
                    referenced_workflows=[{"workflow_id": 1, "version": "v1.0.0"}],
                    proposed_version="1.1.0",
                ),
                publisher_name="PM_User",
            )

        self.assertIn("Pending Draft", ctx.exception.detail)
        self.assertEqual(project.status, "ACTIVE")
        mock_db.commit.assert_not_awaited()

    async def test_publish_main_workflow_blocks_when_project_has_no_workflows(self):
        mock_db = AsyncMock()
        project = Project(id=10, project_name="Empty Workspace", status="ACTIVE")

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = []
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        with self.assertRaises(BadRequestException) as ctx:
            await agentic_service.publish_main_workflow(
                db=mock_db,
                project_id=10,
                payload=MainWorkflowPublishRequest(workflow_json=VALID_CANVAS),
                publisher_name="PM_User",
            )

        self.assertIn("no workflows", ctx.exception.detail.lower())
        self.assertEqual(project.status, "ACTIVE")
        mock_db.commit.assert_not_awaited()

    async def test_get_project_published_api_details(self):
        """Test retrieving Published API structure matching the frontend modal under /published-api."""
        mock_db = AsyncMock()
        project = Project(
            id=10,
            project_name="Integration Project",
            version_name="v1.0",
            status="PUBLISHED",
        )
        sub_wf = AgenticWorkflow(
            id=1,
            project_id=10,
            workflow_name="Document Processing",
            status="PUBLISHED",
            version="1.1.0",
        )
        pub_sub = PublishedWorkflow(
            id=101,
            project_id=10,
            workflow_id=1,
            status="PUBLISHED",
            version="1.1.0",
            workflow_json=VALID_CANVAS,
            referenced_workflows=[],
            release_comments="Sub workflow release",
        )
        pub_main = PublishedWorkflow(
            id=102,
            project_id=10,
            workflow_id=10001,
            status="PUBLISHED",
            version="1.1.0",
            workflow_json=VALID_CANVAS,
            referenced_workflows=[{"workflow_id": 1, "version": "1.1.0"}],
            release_comments="Main workflow release",
        )

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt)
            if "FROM projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "FROM published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [pub_main, pub_sub]
            elif "FROM agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [sub_wf]
            elif "FROM workflow_executions" in stmt_str:
                mock_res.scalars.return_value.first.return_value = None
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        api_res = await agentic_service.get_project_published_api_details(
            db=mock_db,
            project_id=10,
            base_url="http://192.168.0.11:8001",
        )

        self.assertEqual(list(api_res.model_dump().keys()), ["curl", "input_payload", "output"])
        self.assertIn("curl --location 'http://192.168.0.11:8001/run/projects/10'", api_res.curl)
        self.assertIn("input_data", api_res.input_payload)
        self.assertEqual(api_res.output["project_id"], "10")
        self.assertEqual(api_res.output["status"], "COMPLETED")

    def test_published_api_run_request_accepts_flat_and_nested_inputs(self):
        flat = PublishedApiRunRequest(file_url="https://example.com/a.pdf", custom_flag=True)
        self.assertEqual(flat.input_data, {"file_url": "https://example.com/a.pdf", "custom_flag": True})

        nested = PublishedApiRunRequest(input_data={"file_url": "https://example.com/b.pdf"}, wait_for_result=False)
        self.assertEqual(nested.input_data, {"file_url": "https://example.com/b.pdf"})
        self.assertFalse(nested.wait_for_result)

    async def test_run_published_project_api_starts_temporal_and_returns_output(self):
        mock_db = AsyncMock()
        added_rows: list = []

        def fake_add(obj):
            if isinstance(obj, WorkflowExecution) and getattr(obj, "id", None) is None:
                obj.id = 777
            added_rows.append(obj)

        mock_db.add = MagicMock(side_effect=fake_add)

        project = Project(id=10, project_name="Integration Project", version_name="1.1.0", status="PUBLISHED")
        sub_wf = AgenticWorkflow(
            id=1, project_id=10, workflow_name="Document Processing", status="PUBLISHED", version="1.1.0"
        )
        canvas_with_input = {
            "nodes": [
                {"id": "start_1", "type": "start", "position": {"x": 0, "y": 0}, "data": {"label": "Start"}},
                {
                    "id": "doc_router_1",
                    "type": "document_router",
                    "position": {"x": 0, "y": 100},
                    "data": {"label": "Router", "config": {"file_url": "https://old.example.com/a.pdf"}},
                },
                {"id": "end_1", "type": "end", "position": {"x": 0, "y": 200}, "data": {"label": "End"}},
            ],
            "edges": [
                {"id": "e1", "source": "start_1", "target": "doc_router_1"},
                {"id": "e2", "source": "doc_router_1", "target": "end_1"},
            ],
        }
        pub_sub = PublishedWorkflow(
            id=101, project_id=10, workflow_id=1, status="PUBLISHED", version="1.1.0", workflow_json=canvas_with_input
        )
        pub_main = PublishedWorkflow(
            id=102,
            project_id=10,
            workflow_id=10001,
            status="PUBLISHED",
            version="1.1.0",
            workflow_json=VALID_CANVAS,
            referenced_workflows=[{"workflow_id": 1, "version": "1.1.0"}],
        )

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt)
            if "FROM projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = project
            elif "FROM published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [pub_main, pub_sub]
            elif "FROM agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [sub_wf]
            elif "FROM activity_executions" in stmt_str:
                mock_res.scalars.return_value.all.return_value = []
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)

        async def fake_refresh(obj):
            if isinstance(obj, WorkflowExecution):
                if obj.status == "RUNNING":
                    obj.status = "COMPLETED"
                    obj.output_data = {"stage_0_wf_1": {"success": True}}

        mock_db.refresh = AsyncMock(side_effect=fake_refresh)

        fake_handle = MagicMock()
        fake_handle.first_execution_run_id = "run_temporal_abc"
        fake_handle.result = AsyncMock(return_value={"stage_0_wf_1": {"success": True}})

        fake_client = MagicMock()
        fake_client.start_workflow = AsyncMock(return_value=fake_handle)

        with patch("app.temporal.client.get_temporal_client", AsyncMock(return_value=fake_client)):
            res = await agentic_service.run_published_project_api(
                db=mock_db,
                project_id=10,
                payload=PublishedApiRunRequest(file_url="https://new.example.com/b.pdf"),
                base_url="http://192.168.0.11:8001",
            )

        self.assertEqual(res.project_id, "10")
        self.assertEqual(res.published_version, "1.1.0")
        self.assertEqual(res.status, "COMPLETED")
        self.assertEqual(res.temporal_run_id, "run_temporal_abc")
        self.assertEqual(res.output, {"stage_0_wf_1": {"success": True}})
        self.assertIsNone(added_rows[0].workflow_id)
        self.assertEqual(added_rows[0].project_id, 10)
        self.assertEqual(added_rows[0].published_workflow_id, 102)
        started_payload = fake_client.start_workflow.call_args.args[1]
        child_node_cfg = started_payload["workflow_definition"]["nodes"][1]["data"]["workflow_definition"]["nodes"][1]["data"]["config"]
        self.assertEqual(child_node_cfg["file_url"], "https://new.example.com/b.pdf")
        # Original DB snapshot JSON must remain untouched
        self.assertEqual(pub_sub.workflow_json["nodes"][1]["data"]["config"]["file_url"], "https://old.example.com/a.pdf")


def _published_row(row_id, project_id, workflow_id, version, canvas=None, status="PUBLISHED"):
    return PublishedWorkflow(
        id=row_id,
        project_id=project_id,
        workflow_id=workflow_id,
        workflow_json=copy.deepcopy(canvas or VALID_CANVAS),
        referenced_workflows=[],
        status=status,
        version=version,
        release_comments=f"release {version}",
        published_by="Member",
        published_at=datetime.now(timezone.utc),
    )


class TestImportPublishedWorkflow(unittest.IsolatedAsyncioTestCase):
    """Import a specific published version of an agentic workflow into another project."""

    def setUp(self):
        self.source_project = Project(id=1, project_name="Source Project", created_by="Owner One")
        self.target_project = Project(id=2, project_name="Target Project", created_by="Owner Two")
        self.source_wf = AgenticWorkflow(
            id=7, project_id=1, workflow_name="Invoice", assigned_to=5, status="PUBLISHED", version="v1.0.1"
        )
        self.source_wf.project = self.source_project
        self.user = User(id=5, full_name="Arzu", email="arzu@tdf.com", is_active=True)

        canvas_v2 = copy.deepcopy(VALID_CANVAS)
        canvas_v2["nodes"][0]["data"]["label"] = "Start v2"
        self.pub_v1 = _published_row(100, 1, 7, "v1.0.0")
        self.pub_v2 = _published_row(101, 1, 7, "v1.0.1", canvas=canvas_v2)
        self.existing_names: set[str] = set()

    def _mock_db(self):
        mock_db = AsyncMock()
        added: list = []
        mock_db.add = MagicMock(side_effect=added.append)
        pub_rows = [self.pub_v2, self.pub_v1]  # newest first

        def mock_execute(stmt):
            mock_res = MagicMock()
            params = stmt.compile().params
            stmt_str = str(stmt).lower()
            if "from projects" in stmt_str:
                pid = next(v for k, v in params.items() if k.startswith("id"))
                project = {1: self.source_project, 2: self.target_project}.get(pid)
                mock_res.scalar_one_or_none.return_value = project
            elif "from published_workflows" in stmt_str:
                wid = params.get("workflow_id_1")
                mock_res.scalars.return_value.all.return_value = [r for r in pub_rows if r.workflow_id == wid]
            elif "from agentic_workflows" in stmt_str:
                if "workflow_name =" in stmt_str:
                    name = params.get("workflow_name_1")
                    mock_res.scalar_one_or_none.return_value = (
                        AgenticWorkflow(id=99) if name in self.existing_names else None
                    )
                else:
                    wid = next(v for k, v in params.items() if k.startswith("id"))
                    mock_res.scalar_one_or_none.return_value = self.source_wf if wid == 7 else None
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)
        return mock_db, added

    @staticmethod
    def _req(**overrides):
        body = {"source_project_id": 1, "source_workflow_id": 7, "version": "1.0.0"}
        body.update(overrides)
        return WorkflowImportRequest(**body)

    def test_import_request_schema(self):
        # Exact frontend payload, including capitalised keys
        req = WorkflowImportRequest(**{
            "Source_project_id": 1,
            "Source_project_name": " Source Project ",
            "source_workflow_id": 7,
            "version": "1.1.0",
            "workflow_name": "Invoice Extractions",
        })
        self.assertEqual(req.source_project_id, 1)
        self.assertEqual(req.source_project_name, "Source Project")
        self.assertEqual(req.version, "1.1.0")
        self.assertEqual(req.workflow_name, "Invoice Extractions")
        for missing in ("source_project_id", "source_workflow_id", "version"):
            body = {"source_project_id": 1, "source_workflow_id": 7, "version": "1.0.0"}
            body.pop(missing)
            with self.assertRaises(ValidationError):
                WorkflowImportRequest(**body)
        with self.assertRaises(ValidationError):
            self._req(version="  ")

    async def test_import_specific_version_creates_draft_only_in_agentic_workflows(self):
        mock_db, added = self._mock_db()
        result = await agentic_service.import_published_workflow(
            db=mock_db,
            target_project_id=2,
            # "1.0.0" matches stored "v1.0.0"; project name compared case-insensitively
            payload=self._req(version="1.0.0", source_project_name="source project"),
            importer_name="PM Two",
        )

        new_wf = result["workflow"]
        self.assertEqual(len(added), 1)
        self.assertIsInstance(added[0], AgenticWorkflow)  # nothing written to published_workflows
        self.assertEqual(new_wf.project_id, 2)
        self.assertEqual(new_wf.workflow_name, "Invoice")
        self.assertIsNone(new_wf.assigned_to)
        self.assertEqual(new_wf.status, "DRAFT")
        self.assertEqual(new_wf.version, "v1.0.0")
        self.assertEqual(new_wf.workflow_json, VALID_CANVAS)
        self.assertIsNot(new_wf.workflow_json, self.pub_v1.workflow_json)
        self.assertEqual(new_wf.created_by, "PM Two")
        self.assertEqual(result["source_project_name"], "Source Project")
        self.assertEqual(result["source_version"], "v1.0.0")
        # Source untouched
        self.assertEqual(self.source_wf.project_id, 1)
        self.assertEqual(self.source_wf.version, "v1.0.1")
        self.assertEqual(self.source_wf.assigned_to, 5)

    async def test_import_other_version_with_new_name(self):
        mock_db, _ = self._mock_db()
        result = await agentic_service.import_published_workflow(
            db=mock_db,
            target_project_id=2,
            payload=self._req(version="v1.0.1", workflow_name="Invoice Extractions"),
        )
        new_wf = result["workflow"]
        self.assertEqual(new_wf.workflow_name, "Invoice Extractions")
        self.assertEqual(new_wf.version, "v1.0.1")
        self.assertEqual(new_wf.workflow_json["nodes"][0]["data"]["label"], "Start v2")
        self.assertEqual(new_wf.created_by, "Owner Two")

    async def test_imported_workflow_is_stored_in_published_workflows_on_publish(self):
        mock_db, _ = self._mock_db()
        result = await agentic_service.import_published_workflow(
            db=mock_db, target_project_id=2, payload=self._req(version="1.0.1"),
        )
        imported = result["workflow"]
        imported.id = 500

        def publish_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = imported
            elif "count(" in stmt_str:
                mock_res.scalar.return_value = 0
            return mock_res

        mock_db.execute = AsyncMock(side_effect=publish_execute)
        published = await agentic_service.publish_agentic_workflow(
            db=mock_db, workflow_id=500, payload=WorkflowPublishRequest(), publisher_name="Member",
        )
        self.assertEqual(published.project_id, 2)
        self.assertEqual(published.workflow_id, 500)
        self.assertEqual(published.status, "PUBLISHED")
        self.assertEqual(published.version, "v1.0.1")  # keeps the imported version
        self.assertEqual(imported.status, "PUBLISHED")

    async def test_import_name_conflict(self):
        self.existing_names.add("Invoice")
        mock_db, added = self._mock_db()
        with self.assertRaises(ConflictException):
            await agentic_service.import_published_workflow(
                db=mock_db, target_project_id=2, payload=self._req(),
            )
        self.assertEqual(added, [])

    async def test_import_into_source_project_rejected(self):
        mock_db, _ = self._mock_db()
        with self.assertRaises(BadRequestException):
            await agentic_service.import_published_workflow(
                db=mock_db, target_project_id=1, payload=self._req(),
            )

    async def test_import_workflow_not_in_source_project_rejected(self):
        mock_db, added = self._mock_db()
        with self.assertRaises(BadRequestException):
            await agentic_service.import_published_workflow(
                db=mock_db, target_project_id=1, payload=self._req(source_project_id=2),
            )
        self.assertEqual(added, [])

    async def test_import_source_project_name_mismatch(self):
        mock_db, _ = self._mock_db()
        with self.assertRaises(BadRequestException):
            await agentic_service.import_published_workflow(
                db=mock_db, target_project_id=2, payload=self._req(source_project_name="Other Project"),
            )

    async def test_import_unknown_source_project(self):
        mock_db, _ = self._mock_db()
        with self.assertRaises(NotFoundException):
            await agentic_service.import_published_workflow(
                db=mock_db, target_project_id=2, payload=self._req(source_project_id=99),
            )

    async def test_import_not_null_error_is_not_reported_as_name_conflict(self):
        from docforensic_common.exceptions.http import InternalServerErrorException
        from sqlalchemy.exc import IntegrityError

        class FakePgError(Exception):
            sqlstate = "23502"  # not_null_violation

        mock_db, _ = self._mock_db()
        mock_db.commit = AsyncMock(side_effect=IntegrityError("INSERT", {}, FakePgError("null value in assigned_to")))
        with self.assertRaises(InternalServerErrorException):
            await agentic_service.import_published_workflow(
                db=mock_db, target_project_id=2, payload=self._req(),
            )

        class FakeUniqueError(Exception):
            sqlstate = "23505"  # unique_violation

        mock_db, _ = self._mock_db()
        mock_db.commit = AsyncMock(side_effect=IntegrityError("INSERT", {}, FakeUniqueError("duplicate key")))
        with self.assertRaises(ConflictException):
            await agentic_service.import_published_workflow(
                db=mock_db, target_project_id=2, payload=self._req(),
            )

    async def test_import_unpublished_version(self):
        mock_db, _ = self._mock_db()
        with self.assertRaises(NotFoundException):
            await agentic_service.import_published_workflow(
                db=mock_db, target_project_id=2, payload=self._req(version="9.9.9"),
            )

    async def test_list_importable_groups_all_versions_and_skips_main_workflow(self):
        mock_db = AsyncMock()
        main_wf_row = _published_row(102, 1, 1001, "v1.0.0")  # main workflow: no agentic_workflows row
        self.source_wf.assigned_user = self.user

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            if "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [main_wf_row, self.pub_v2, self.pub_v1]
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [self.source_wf]
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)
        items = await agentic_service.list_importable_published_workflows(mock_db, exclude_project_id=2)

        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.source_workflow_id, 7)
        self.assertEqual(item.source_project_name, "Source Project")
        self.assertEqual(item.latest_version, "v1.0.1")
        self.assertEqual(item.total_versions, 2)
        self.assertEqual([v.published_id for v in item.versions], [101, 100])

    async def test_list_project_importable_workflows_returns_all_versions(self):
        self.source_wf.assigned_user = self.user
        other_wf = AgenticWorkflow(id=8, project_id=1, workflow_name="PAN", assigned_to=None)
        other_wf.project = self.source_project
        captured: list[str] = []

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            captured.append(stmt_str)
            if "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = self.source_project
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [
                    _published_row(103, 1, 8, "v1.0.0"), self.pub_v2, self.pub_v1,
                ]
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [self.source_wf, other_wf]
            return mock_res

        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(side_effect=mock_execute)
        items = await agentic_service.list_project_importable_workflows(mock_db, 1)

        by_id = {item.source_workflow_id: item for item in items}
        self.assertEqual(set(by_id), {7, 8})
        self.assertEqual([v.version for v in by_id[7].versions], ["v1.0.1", "v1.0.0"])
        self.assertEqual(by_id[7].latest_version, "v1.0.1")
        self.assertEqual(by_id[7].total_versions, 2)
        self.assertEqual(by_id[8].total_versions, 1)
        pub_query = next(s for s in captured if "from published_workflows" in s)
        self.assertIn("published_workflows.project_id =", pub_query)

    async def test_list_project_importable_workflows_unknown_project(self):
        def mock_execute(stmt):
            mock_res = MagicMock()
            mock_res.scalar_one_or_none.return_value = None
            return mock_res

        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(side_effect=mock_execute)
        with self.assertRaises(NotFoundException):
            await agentic_service.list_project_importable_workflows(mock_db, 99)

    async def test_list_importable_source_projects(self):
        mock_db = AsyncMock()
        other_wf = AgenticWorkflow(id=8, project_id=1, workflow_name="PAN", assigned_to=None)
        other_wf.project = self.source_project
        captured: list[str] = []

        def mock_execute(stmt):
            mock_res = MagicMock()
            stmt_str = str(stmt).lower()
            captured.append(stmt_str)
            if "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [
                    _published_row(103, 1, 8, "v1.0.0"), self.pub_v2, self.pub_v1,
                ]
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = [self.source_wf, other_wf]
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)
        projects = await agentic_service.list_importable_source_projects(mock_db, exclude_project_id=3)

        self.assertEqual(len(projects), 1)
        self.assertEqual(projects[0].project_id, 1)
        self.assertEqual(projects[0].project_name, "Source Project")
        self.assertEqual(projects[0].workflow_count, 2)
        self.assertIn("published_workflows.project_id !=", captured[0])


class TestDeleteAgenticWorkflow(unittest.IsolatedAsyncioTestCase):
    """DELETE /agentic-workflows/{workflow_id}."""

    def setUp(self):
        self.wf = AgenticWorkflow(id=7, project_id=1, workflow_name="Invoice", assigned_to=5, status="PUBLISHED")
        self.main_rows: list[PublishedWorkflow] = []
        self.version_rows: list[PublishedWorkflow] = []
        self.statements: list[str] = []

    def _mock_db(self, wf_found=True):
        mock_db = AsyncMock()

        def mock_execute(stmt):
            stmt_str = str(stmt).lower()
            self.statements.append(stmt_str)
            mock_res = MagicMock()
            if stmt_str.startswith("delete from published_workflows"):
                mock_res.rowcount = 2
            elif "from agentic_workflows" in stmt_str and stmt_str.startswith("select"):
                mock_res.scalar_one_or_none.return_value = self.wf if wf_found else None
            elif "published_workflows.workflow_id !=" in stmt_str:
                mock_res.scalars.return_value.all.return_value = self.main_rows
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = self.version_rows
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)
        return mock_db

    async def test_delete_removes_workflow_and_published_versions(self):
        db = self._mock_db()
        res = await agentic_service.delete_agentic_workflow(db, 7)

        self.assertEqual(res.workflow_id, 7)
        self.assertEqual(res.project_id, 1)
        self.assertEqual(res.deleted_published_versions, 2)
        self.assertTrue(any(s.startswith("delete from published_workflows") for s in self.statements))
        self.assertTrue(any(s.startswith("delete from agentic_workflows") for s in self.statements))
        db.commit.assert_awaited_once()

    async def test_delete_unknown_workflow_returns_not_found(self):
        db = self._mock_db(wf_found=False)
        with self.assertRaises(NotFoundException):
            await agentic_service.delete_agentic_workflow(db, 999)
        db.commit.assert_not_awaited()

    async def test_delete_blocked_when_referenced_by_published_main_workflow(self):
        main = _published_row(200, 1, 1001, "v1.0.0")
        main.referenced_workflows = [{"workflow_id": 7, "version": "v1.0.0"}]
        self.main_rows = [main]
        db = self._mock_db()

        with self.assertRaises(ConflictException):
            await agentic_service.delete_agentic_workflow(db, 7)
        self.assertFalse(any(s.startswith("delete") for s in self.statements))
        db.commit.assert_not_awaited()

    # ── Single version delete ────────────────────────────────────────────────

    def _versions(self):
        canvas_new = copy.deepcopy(VALID_CANVAS)
        canvas_new["nodes"][0]["data"]["label"] = "Start v1.0.1"
        v101 = _published_row(101, 1, 7, "v1.0.1", canvas=canvas_new)
        v100 = _published_row(100, 1, 7, "v1.0.0")
        self.version_rows = [v101, v100]  # newest first
        self.wf.version = "v1.0.1"
        self.wf.workflow_json = copy.deepcopy(canvas_new)
        return v101, v100

    async def test_delete_old_version_keeps_current_version(self):
        self._versions()
        db = self._mock_db()

        res = await agentic_service.delete_published_workflow_version(db, 7, "1.0.0")  # 'v' prefix optional

        self.assertEqual(res.deleted_version, "v1.0.0")
        self.assertEqual(res.remaining_versions, ["v1.0.1"])
        self.assertEqual(res.current_version, "v1.0.1")
        self.assertEqual(res.workflow_status, "PUBLISHED")
        self.assertFalse(any(s.startswith("delete from agentic_workflows") for s in self.statements))
        db.commit.assert_awaited_once()

    async def test_delete_latest_version_keeps_agentic_version_and_canvas(self):
        self._versions()
        self.wf.version = "v1.0.0"  # agentic row is independent of published history
        canvas = self.wf.workflow_json
        db = self._mock_db()

        res = await agentic_service.delete_published_workflow_version(db, 7, "v1.0.1")

        self.assertEqual(res.remaining_versions, ["v1.0.0"])
        self.assertEqual(self.wf.version, "v1.0.0")
        self.assertIs(self.wf.workflow_json, canvas)
        self.assertEqual(self.wf.status, "PUBLISHED")

    async def test_delete_only_version_makes_workflow_draft(self):
        self.version_rows = [_published_row(100, 1, 7, "v1.0.0")]
        self.wf.version = "v1.0.0"
        db = self._mock_db()

        res = await agentic_service.delete_published_workflow_version(db, 7, "v1.0.0")

        self.assertEqual(res.remaining_versions, [])
        self.assertEqual(res.workflow_status, "DRAFT")
        self.assertFalse(any(s.startswith("delete from agentic_workflows") for s in self.statements))

    async def test_delete_unknown_version_returns_not_found(self):
        self._versions()
        db = self._mock_db()
        with self.assertRaises(NotFoundException):
            await agentic_service.delete_published_workflow_version(db, 7, "v9.9.9")
        db.commit.assert_not_awaited()

    async def test_delete_version_blocked_only_when_main_workflow_pins_it(self):
        self._versions()
        main = _published_row(200, 1, 1001, "v1.0.0")
        main.referenced_workflows = [{"workflow_id": 7, "version": "v1.0.1"}]
        self.main_rows = [main]

        with self.assertRaises(ConflictException):
            await agentic_service.delete_published_workflow_version(self._mock_db(), 7, "v1.0.1")

        # A version the Main Workflow does not use can still be deleted.
        res = await agentic_service.delete_published_workflow_version(self._mock_db(), 7, "v1.0.0")
        self.assertEqual(res.deleted_version, "v1.0.0")

    async def test_unpinned_main_reference_blocks_only_the_last_version(self):
        self.version_rows = [_published_row(100, 1, 7, "v1.0.0")]
        main = _published_row(200, 1, 1001, "v1.0.0")
        main.referenced_workflows = [{"workflow_id": 7}]
        self.main_rows = [main]

        with self.assertRaises(ConflictException):
            await agentic_service.delete_published_workflow_version(self._mock_db(), 7, "v1.0.0")


class TestRemoveWorkflowFromProject(unittest.IsolatedAsyncioTestCase):
    """DELETE /agentic-workflows/projects/{pid}/versions/{pver}/workflows/{wid}/versions/{wver}."""

    def setUp(self):
        self.project = Project(id=1, project_name="Proj", version_name="v1.0.0")
        self.wf = AgenticWorkflow(
            id=7, project_id=1, workflow_name="Invoice", assigned_to=5, status="PUBLISHED", version="v1.0.1"
        )
        self.published_versions = ["v1.0.1", "v1.0.0"]
        self.main_rows: list[PublishedWorkflow] = []
        self.statements: list[str] = []

    def _mock_db(self):
        mock_db = AsyncMock()

        def mock_execute(stmt):
            stmt_str = str(stmt).lower()
            self.statements.append(stmt_str)
            mock_res = MagicMock()
            if stmt_str.startswith("delete from published_workflows"):
                mock_res.rowcount = len(self.published_versions)
            elif stmt_str.startswith("delete"):
                pass
            elif "from projects" in stmt_str:
                mock_res.scalar_one_or_none.return_value = self.project
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = self.wf
            elif "published_workflows.workflow_id !=" in stmt_str:
                mock_res.scalars.return_value.all.return_value = self.main_rows
            elif "from published_workflows" in stmt_str:
                mock_res.scalars.return_value.all.return_value = self.published_versions
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)
        return mock_db

    async def test_removes_workflow_from_project(self):
        db = self._mock_db()
        res = await agentic_service.remove_workflow_from_project(db, 1, "1.0.0", 7, "v1.0.1")

        self.assertEqual(res.project_id, 1)
        self.assertEqual(res.project_version, "v1.0.0")
        self.assertEqual(res.workflow_id, 7)
        self.assertEqual(res.workflow_name, "Invoice")
        self.assertEqual(res.deleted_published_versions, 2)
        self.assertTrue(any(s.startswith("delete from published_workflows") for s in self.statements))
        self.assertTrue(any(s.startswith("delete from agentic_workflows") for s in self.statements))
        db.commit.assert_awaited_once()

    async def test_older_published_version_is_accepted(self):
        db = self._mock_db()
        res = await agentic_service.remove_workflow_from_project(db, 1, "v1.0.0", 7, "1.0.0")
        self.assertEqual(res.workflow_version, "1.0.0")
        db.commit.assert_awaited_once()

    async def test_project_version_mismatch_returns_not_found(self):
        db = self._mock_db()
        with self.assertRaises(NotFoundException):
            await agentic_service.remove_workflow_from_project(db, 1, "v2.0.0", 7, "v1.0.1")
        self.assertFalse(any(s.startswith("delete") for s in self.statements))
        db.commit.assert_not_awaited()

    async def test_workflow_from_other_project_returns_not_found(self):
        self.wf.project_id = 2
        db = self._mock_db()
        with self.assertRaises(NotFoundException):
            await agentic_service.remove_workflow_from_project(db, 1, "v1.0.0", 7, "v1.0.1")
        db.commit.assert_not_awaited()

    async def test_unknown_workflow_version_returns_not_found(self):
        db = self._mock_db()
        with self.assertRaises(NotFoundException):
            await agentic_service.remove_workflow_from_project(db, 1, "v1.0.0", 7, "v9.9.9")
        self.assertFalse(any(s.startswith("delete") for s in self.statements))
        db.commit.assert_not_awaited()

    async def test_blocked_when_referenced_by_published_main_workflow(self):
        main = _published_row(200, 1, 1001, "v1.0.0")
        main.referenced_workflows = [{"workflow_id": 7, "version": "v1.0.1"}]
        self.main_rows = [main]
        db = self._mock_db()
        with self.assertRaises(ConflictException):
            await agentic_service.remove_workflow_from_project(db, 1, "v1.0.0", 7, "v1.0.1")
        self.assertFalse(any(s.startswith("delete") for s in self.statements))
        db.commit.assert_not_awaited()


class TestUpdateAgenticWorkflow(unittest.IsolatedAsyncioTestCase):
    """PATCH /agentic-workflows/{workflow_id}: rename and/or reassign."""

    def setUp(self):
        self.project = Project(id=1, project_name="Finance", created_by="PM Owner", user_id=10)
        self.wf = AgenticWorkflow(
            id=7, project_id=1, workflow_name="Invoice", assigned_to=5, status="PUBLISHED", version="v1.0.1",
            workflow_json=copy.deepcopy(VALID_CANVAS), created_by="PM Owner",
        )
        self.wf.project = self.project
        self.users = {
            5: User(id=5, full_name="Arzu", email="arzu@tdf.com", is_active=True),
            6: User(id=6, full_name="Ravi", email="ravi@tdf.com", is_active=True),
            8: User(id=8, full_name="Gone", email="gone@tdf.com", is_active=False),
        }
        self.taken_names: set[str] = {"Payroll"}

    def _mock_db(self):
        mock_db = AsyncMock()

        def mock_execute(stmt):
            mock_res = MagicMock()
            params = stmt.compile().params
            stmt_str = str(stmt).lower()
            if "from users" in stmt_str:
                mock_res.scalar_one_or_none.return_value = self.users.get(params.get("id_1"))
            elif "agentic_workflows.workflow_name =" in stmt_str:
                name = params.get("workflow_name_1")
                mock_res.scalar_one_or_none.return_value = 99 if name in self.taken_names else None
            elif "from agentic_workflows" in stmt_str:
                mock_res.scalar_one_or_none.return_value = self.wf
            return mock_res

        mock_db.execute = AsyncMock(side_effect=mock_execute)
        return mock_db

    def test_schema_requires_a_field_and_accepts_aliases(self):
        from app.schemas.agentic_workflow import AgenticWorkflowUpdate

        with self.assertRaises(ValidationError):
            AgenticWorkflowUpdate()
        with self.assertRaises(ValidationError):
            AgenticWorkflowUpdate(workflow_name="   ")
        p = AgenticWorkflowUpdate.model_validate({"name": "  New  ", "assigned_user_id": 6})
        self.assertEqual((p.workflow_name, p.assigned_to), ("New", 6))

    async def test_rename_and_reassign(self):
        from app.schemas.agentic_workflow import AgenticWorkflowUpdate

        db = self._mock_db()
        wf = await agentic_service.update_agentic_workflow(
            db, 7, AgenticWorkflowUpdate(workflow_name="Invoice v2", assigned_to=6), user_name="PM Owner"
        )
        self.assertEqual(wf.workflow_name, "Invoice v2")
        self.assertEqual(wf.assigned_to, 6)
        self.assertEqual(wf.updated_by, "PM Owner")
        # Canvas, status and version are untouched
        self.assertEqual(wf.workflow_json, VALID_CANVAS)
        self.assertEqual((wf.status, wf.version), ("PUBLISHED", "v1.0.1"))
        db.commit.assert_awaited_once()

    async def test_rename_only_keeps_assignee(self):
        from app.schemas.agentic_workflow import AgenticWorkflowUpdate

        wf = await agentic_service.update_agentic_workflow(
            self._mock_db(), 7, AgenticWorkflowUpdate(workflow_name="Renamed")
        )
        self.assertEqual((wf.workflow_name, wf.assigned_to), ("Renamed", 5))

    async def test_rename_to_existing_name_conflicts(self):
        from app.schemas.agentic_workflow import AgenticWorkflowUpdate

        db = self._mock_db()
        with self.assertRaises(ConflictException):
            await agentic_service.update_agentic_workflow(db, 7, AgenticWorkflowUpdate(workflow_name="Payroll"))
        db.commit.assert_not_awaited()

    async def test_reassign_to_missing_or_inactive_user_fails(self):
        from app.schemas.agentic_workflow import AgenticWorkflowUpdate

        with self.assertRaises(NotFoundException):
            await agentic_service.update_agentic_workflow(self._mock_db(), 7, AgenticWorkflowUpdate(assigned_to=404))
        with self.assertRaises(BadRequestException):
            await agentic_service.update_agentic_workflow(self._mock_db(), 7, AgenticWorkflowUpdate(assigned_to=8))
        self.assertEqual(self.wf.assigned_to, 5)

    def test_only_project_manager_may_rename_or_reassign(self):
        check = agentic_service.verify_workflow_manage_permission
        check(self.wf, auth_user_id=10)  # project owner by id
        check(self.wf, auth_user_id=None, auth_user_name="PM Owner")  # owner by name
        check(self.wf, auth_user_id=None)  # no identity: not blocked (same as other routes)
        with self.assertRaises(HTTPException) as ctx:
            check(self.wf, auth_user_id=5, auth_user_name="Arzu")  # assigned member
        self.assertEqual(ctx.exception.status_code, 403)


class TestPublishedApiProxyBaseUrl(unittest.TestCase):
    def _make_request(self, headers: dict[str, str], base_url: str = "http://127.0.0.1:8001"):
        from types import SimpleNamespace
        from starlette.datastructures import URL, Headers

        return SimpleNamespace(headers=Headers(headers), base_url=URL(base_url))

    def test_resolve_base_url_respects_x_forwarded_proto_and_host(self):
        from app.routes.published_api import _resolve_base_url

        req = self._make_request(
            {
                "host": "127.0.0.1:8001",
                "x-forwarded-proto": "https",
                "x-forwarded-host": "api.agentflow.thedocforensics.com",
            }
        )
        self.assertEqual(_resolve_base_url(req), "https://api.agentflow.thedocforensics.com")

    def test_resolve_base_url_respects_rfc_forwarded_and_ssl_headers(self):
        from app.routes.published_api import _resolve_base_url

        req_fwd = self._make_request(
            {"forwarded": 'for=10.0.0.1;proto=https;host="api.agentflow.thedocforensics.com"'}
        )
        self.assertEqual(_resolve_base_url(req_fwd), "https://api.agentflow.thedocforensics.com")

        req_ssl = self._make_request(
            {"host": "api.agentflow.thedocforensics.com", "x-forwarded-ssl": "on"}
        )
        self.assertEqual(_resolve_base_url(req_ssl), "https://api.agentflow.thedocforensics.com")

    def test_resolve_base_url_falls_back_to_request_base_url_without_proxy_headers(self):
        from app.routes.published_api import _resolve_base_url

        req = self._make_request({"host": "192.168.1.44:8001"}, base_url="http://192.168.1.44:8001/")
        self.assertEqual(_resolve_base_url(req), "http://192.168.1.44:8001")


class TestPublishedApiConnectionInputsAndOverrides(unittest.TestCase):
    def test_extract_prefilled_inputs_includes_filled_credentials(self):
        from app.schemas.agentic_workflow import PublishedWorkflowItem

        wf_item = PublishedWorkflowItem(
            id="4",
            name="Email Flow",
            version="1.0.0",
            status="PUBLISHED",
            workflow_json={
                "nodes": [
                    {
                        "id": "node_email_conn",
                        "type": "activity",
                        "data": {
                            "type": "email_connection",
                            "config": {
                                "provider": "gmail",
                                "email_address": "ibotixtesting@gmail.com",
                                "connection_name": "test app flow",
                                "app_password": "abcd efgh ijkl mnop",
                            },
                        },
                    },
                    {
                        "id": "node_email_send",
                        "type": "activity",
                        "data": {
                            "type": "email_send",
                            "config": {
                                "to": "arzu.mehreen@ibotix.ai",
                                "subject": "Test",
                                "body": "Hello",
                            },
                        },
                    },
                ],
                "edges": [],
            },
        )

        extracted = agentic_service._extract_prefilled_inputs([wf_item])
        self.assertEqual(
            extracted["input_data"],
            {
                "provider": "gmail",
                "email_address": "ibotixtesting@gmail.com",
                "connection_name": "test app flow",
                "app_password": "abcd efgh ijkl mnop",
                "to": "arzu.mehreen@ibotix.ai",
                "subject": "Test",
                "body": "Hello",
            },
        )

    def test_apply_runtime_input_overrides_updates_email_connection_and_scoped_nodes(self):
        graph = {
            "nodes": [
                {
                    "id": "node_email_conn",
                    "type": "activity",
                    "data": {
                        "type": "email_connection",
                        "activityKey": "email_connection",
                        "config": {
                            "provider": "gmail",
                            "email_address": "old@gmail.com",
                            "owner_email": "old@gmail.com",
                            "connection_name": "old conn",
                            "app_password": "old_password",
                        },
                    },
                },
                {
                    "id": "node_s3_conn",
                    "type": "activity",
                    "data": {
                        "type": "s3_connection",
                        "activityKey": "s3_connection",
                        "config": {
                            "connection_name": "s3 main",
                            "bucket_name": "old-bucket",
                        },
                    },
                },
            ],
            "edges": [],
        }

        updated = agentic_service._apply_runtime_input_overrides(
            graph,
            {
                "email_address": "new@gmail.com",
                "app_password": "new_password",
                "email_connection": {"connection_name": "new gmail conn"},
                "s3_connection": {"connection_name": "new s3 conn", "bucket_name": "new-bucket"},
            },
        )

        email_cfg = updated["nodes"][0]["data"]["config"]
        self.assertEqual(email_cfg["email_address"], "new@gmail.com")
        self.assertEqual(email_cfg["owner_email"], "new@gmail.com")
        self.assertEqual(email_cfg["app_password"], "new_password")
        self.assertEqual(email_cfg["connection_name"], "new gmail conn")

        s3_cfg = updated["nodes"][1]["data"]["config"]
        self.assertEqual(s3_cfg["connection_name"], "new s3 conn")
        self.assertEqual(s3_cfg["bucket_name"], "new-bucket")


if __name__ == "__main__":
    unittest.main()
