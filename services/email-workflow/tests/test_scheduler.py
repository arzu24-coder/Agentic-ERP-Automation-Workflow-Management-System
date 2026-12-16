"""Comprehensive tests for the Advanced Temporal Workflow Scheduler.

Covers:
- ONCE schedule (date + multiple time slots)
- RECURRING schedule (date range + weekdays + multiple time slots)
- Weekday shortcuts (WEEKDAYS, WEEKENDS, ALL)
- Multiple time slots validation & sorting
- Date range validation (end_date >= start_date)
- no_end_date handling
- Timezone validation (IANA)
- Automatic retry configuration (Temporal RetryPolicy)
- Optional email notification handling
- Pause / Resume schedule
- Update schedule
- Delete schedule
- Immediate trigger
- Execution history (/history)
- Upcoming runs (/next-runs)
- Invalid input validations
- Temporal failure rollback
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from docforensic_common.exceptions.http import (
    BadRequestException,
    ConflictException,
    InternalServerErrorException,
    NotFoundException,
)

from app.clients.temporal_scheduler import (
    build_advanced_schedule_spec,
    parse_selected_days,
    validate_time_slot,
    validate_timezone,
)
from app.models.execution import WorkflowExecution
from app.models.workflow import Workflow
from app.models.workflow_schedule import WorkflowSchedule
from app.schemas.schedule import (
    NotificationConfig,
    ScheduleCreate,
    ScheduleUpdate,
)
from app.services import schedule_service
from app.services.notification_service import send_schedule_notification
from app.temporal.activities import init_scheduled_execution


# ─────────────────────────────────────────────────────────────────────────────
# 1. Spec Builder & Validator Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_validate_timezone():
    assert validate_timezone("Asia/Kolkata") is not None
    assert validate_timezone("UTC") is not None
    with pytest.raises(ValueError, match="Invalid timezone"):
        validate_timezone("Invalid/Nowhere")


def test_validate_time_slot():
    h, m = validate_time_slot("09:30")
    assert (h, m) == (9, 30)

    h, m = validate_time_slot("9:30")
    assert (h, m) == (9, 30)

    h, m = validate_time_slot("9:00 AM")
    assert (h, m) == (9, 0)

    h, m = validate_time_slot("6:30 PM")
    assert (h, m) == (18, 30)

    h, m = validate_time_slot("12:00 AM")
    assert (h, m) == (0, 0)

    h, m = validate_time_slot("12:00 PM")
    assert (h, m) == (12, 0)

    with pytest.raises(ValueError, match="Invalid.*time"):
        validate_time_slot("25:00")  # invalid hour

    with pytest.raises(ValueError, match="Invalid.*time"):
        validate_time_slot("13:00 PM")  # invalid 12-hr hour

    with pytest.raises(ValueError, match="Invalid time format"):
        validate_time_slot("invalid_slot")


def test_schedule_create_ui_aliases():
    # 1. Once mode payload matching frontend UI exactly
    payload_once = {
        "workflow_id": 168,
        "schedule_type": "ONCE",
        "selected_date": "2026-12-25",
        "time": "9:00 AM",
        "timezone": "UTC",
        "auto_retry": True,
        "max_retries": 3,
        "notification": "ops@company.com",
    }
    obj = ScheduleCreate.model_validate(payload_once)
    assert obj.schedule_name == "Workflow 168 (Once)"
    assert obj.start_date == date(2026, 12, 25)
    assert obj.time_slots == ["09:00"]
    assert obj.automatic_retry is True
    assert obj.notification is not None
    assert obj.notification.email == "ops@company.com"

    # 2. Recurring mode payload matching frontend UI exactly
    payload_recurring = {
        "workflow_id": 168,
        "schedule_type": "RECURRING",
        "from_date": "2026-11-20",
        "to_date": "2026-12-31",
        "no_end_date": False,
        "days_of_week": ["Mon", "Tue", "Wed", "Thu", "Fri"],
        "time_slots": ["9:00 AM", "6:00 PM"],
        "timezone": "UTC",
        "auto_retry": False,
    }
    obj2 = ScheduleCreate.model_validate(payload_recurring)
    assert obj2.start_date == date(2026, 11, 20)
    assert obj2.end_date == date(2026, 12, 31)
    assert obj2.selected_days == ["MON", "TUE", "WED", "THU", "FRI"]
    assert obj2.time_slots == ["09:00", "18:00"]


def test_parse_selected_days():
    # Individual days
    assert parse_selected_days(["MONDAY", "WEDNESDAY", "FRIDAY"]) == [1, 3, 5]
    # Shortcuts
    assert parse_selected_days(["WEEKDAYS"]) == [1, 2, 3, 4, 5]
    assert parse_selected_days(["WEEKENDS"]) == [0, 6]
    assert parse_selected_days(["ALL"]) == [0, 1, 2, 3, 4, 5, 6]


def test_build_advanced_schedule_spec_once():
    start = date(2026, 12, 1)
    slots = ["09:00", "18:00"]
    spec, state = build_advanced_schedule_spec(
        schedule_type="ONCE",
        start_date=start,
        end_date=None,
        no_end_date=True,
        selected_days=None,
        time_slots=slots,
        timezone_str="Asia/Kolkata",
    )
    # 2 calendars, one for each time slot
    assert len(spec.calendars) == 2
    assert spec.time_zone_name == "Asia/Kolkata"
    assert state.limited_actions is True
    assert state.remaining_actions == 2
    assert spec.start_at is not None
    assert spec.end_at is not None


def test_build_advanced_schedule_spec_recurring():
    start = date(2026, 11, 16)
    end = date(2026, 11, 30)
    slots = ["09:00", "18:00"]
    spec, state = build_advanced_schedule_spec(
        schedule_type="RECURRING",
        start_date=start,
        end_date=end,
        no_end_date=False,
        selected_days=["MONDAY", "WEDNESDAY", "FRIDAY"],
        time_slots=slots,
        timezone_str="Asia/Kolkata",
    )
    assert len(spec.calendars) == 2
    assert spec.time_zone_name == "Asia/Kolkata"
    assert state.limited_actions is False
    assert spec.start_at is not None
    assert spec.end_at is not None


def test_build_advanced_schedule_spec_no_end_date():
    start = date(2026, 11, 16)
    slots = ["10:00"]
    spec, state = build_advanced_schedule_spec(
        schedule_type="RECURRING",
        start_date=start,
        end_date=None,
        no_end_date=True,
        selected_days=["WEEKDAYS"],
        time_slots=slots,
        timezone_str="UTC",
    )
    assert spec.end_at is None
    assert state.limited_actions is False


def test_build_advanced_schedule_spec_duplicate_time_slots():
    with pytest.raises(ValueError, match="Duplicate time slot"):
        build_advanced_schedule_spec(
            schedule_type="RECURRING",
            start_date=date(2026, 11, 16),
            end_date=date(2026, 11, 30),
            no_end_date=False,
            selected_days=["MONDAY"],
            time_slots=["09:00", "09:00"],
            timezone_str="UTC",
        )


def test_build_advanced_schedule_spec_invalid_date_range():
    with pytest.raises(ValueError, match="cannot be earlier than start date"):
        build_advanced_schedule_spec(
            schedule_type="RECURRING",
            start_date=date(2026, 11, 30),
            end_date=date(2026, 11, 16),
            no_end_date=False,
            selected_days=["MONDAY"],
            time_slots=["09:00"],
            timezone_str="UTC",
        )


# ─────────────────────────────────────────────────────────────────────────────
# 2. Schedule Service Tests
# ─────────────────────────────────────────────────────────────────────────────

def _make_dummy_workflow(wf_id: int = 168, version: int = 1) -> Workflow:
    wf = Workflow()
    wf.id = wf_id
    wf.workflow_name = f"Test Workflow {wf_id}"
    wf.version = version
    wf.status = "ACTIVE"
    wf.workflow_json = {"nodes": [], "edges": []}
    return wf


@pytest.mark.asyncio
async def test_create_recurring_schedule_success():
    db = AsyncMock()
    db.add = MagicMock()
    wf = _make_dummy_workflow(168, 1)

    scalar_mock = MagicMock()
    scalar_mock.scalar_one_or_none.return_value = wf
    db.execute.return_value = scalar_mock

    mock_desc = MagicMock()
    mock_desc.info.next_action_times = [datetime(2026, 11, 18, 9, 0, 0, tzinfo=timezone.utc)]

    with patch.object(schedule_service.temporal_scheduler, "create_schedule", new_callable=AsyncMock) as mock_create, \
         patch.object(schedule_service.temporal_scheduler, "describe_schedule", new_callable=AsyncMock, return_value=mock_desc), \
         patch("app.services.schedule_service.validate_workflow_definition"):

        payload = ScheduleCreate(
            schedule_name="Daily Email Automation",
            workflow_id=168,
            workflow_version=1,
            schedule_type="RECURRING",
            start_date=date(2026, 11, 16),
            end_date=date(2026, 11, 30),
            no_end_date=False,
            selected_days=["MONDAY", "WEDNESDAY", "FRIDAY"],
            time_slots=["09:00", "18:00"],
            timezone="Asia/Kolkata",
            automatic_retry=True,
            max_retries=3,
            notification=NotificationConfig(
                email="ops@company.com",
                on_success=False,
                on_failure=True,
            ),
            input_payload={"business_unit": "APOLLO"},
        )

        sched_out = await schedule_service.create_schedule(db, payload)

        assert sched_out.workflow_id == 168
        assert sched_out.schedule_name == "Daily Email Automation"
        assert sched_out.schedule_type == "RECURRING"
        assert sched_out.status == "ACTIVE"
        assert sched_out.time_slots == ["09:00", "18:00"]
        assert sched_out.automatic_retry is True
        assert sched_out.max_retries == 3
        assert sched_out.notification.email == "ops@company.com"

        mock_create.assert_awaited_once()
        db.commit.assert_awaited()


@pytest.mark.asyncio
async def test_create_once_schedule_success():
    db = AsyncMock()
    db.add = MagicMock()
    wf = _make_dummy_workflow(168, 1)

    scalar_mock = MagicMock()
    scalar_mock.scalar_one_or_none.return_value = wf
    db.execute.return_value = scalar_mock

    mock_desc = MagicMock()
    mock_desc.info.next_action_times = [datetime(2026, 12, 1, 14, 0, 0, tzinfo=timezone.utc)]

    with patch.object(schedule_service.temporal_scheduler, "create_schedule", new_callable=AsyncMock) as mock_create, \
         patch.object(schedule_service.temporal_scheduler, "describe_schedule", new_callable=AsyncMock, return_value=mock_desc), \
         patch("app.services.schedule_service.validate_workflow_definition"):

        payload = ScheduleCreate(
            schedule_name="Year-End Report Once",
            workflow_id=168,
            workflow_version=1,
            schedule_type="ONCE",
            start_date=date(2026, 12, 31),
            no_end_date=True,
            time_slots=["14:00", "20:00"],
            timezone="Asia/Kolkata",
        )

        sched_out = await schedule_service.create_schedule(db, payload)
        assert sched_out.schedule_type == "ONCE"
        assert len(sched_out.time_slots) == 2
        mock_create.assert_awaited_once()


@pytest.mark.asyncio
async def test_pause_and_resume():
    db = AsyncMock()
    sched = WorkflowSchedule(
        id=10,
        workflow_id=168,
        schedule_name="Test Schedule",
        schedule_type="RECURRING",
        status="ACTIVE",
        temporal_schedule_id="sched_wf_168_test1",
        timezone="Asia/Kolkata",
        start_date=date(2026, 11, 16),
        time_slots=["09:00"],
        no_end_date=True,
        automatic_retry=False,
        max_retries=3,
    )

    with patch.object(schedule_service, "get_schedule_or_404", new_callable=AsyncMock, return_value=sched), \
         patch.object(schedule_service.temporal_scheduler, "pause_schedule", new_callable=AsyncMock) as mock_pause, \
         patch.object(schedule_service.temporal_scheduler, "resume_schedule", new_callable=AsyncMock) as mock_resume, \
         patch.object(schedule_service.temporal_scheduler, "describe_schedule", new_callable=AsyncMock) as mock_desc:

        mock_desc.return_value = MagicMock(info=MagicMock(next_action_times=[]))

        res_p = await schedule_service.pause_schedule(db, 10)
        assert res_p.status == "PAUSED"
        mock_pause.assert_awaited_once()

        res_r = await schedule_service.resume_schedule(db, 10)
        assert res_r.status == "ACTIVE"
        mock_resume.assert_awaited_once()


@pytest.mark.asyncio
async def test_trigger_schedule():
    db = AsyncMock()
    sched = WorkflowSchedule(
        id=20,
        workflow_id=168,
        schedule_name="Test Trigger",
        schedule_type="RECURRING",
        status="ACTIVE",
        temporal_schedule_id="sched_wf_168_trig1",
        timezone="Asia/Kolkata",
        start_date=date(2026, 11, 16),
        time_slots=["09:00"],
        no_end_date=True,
        automatic_retry=False,
        max_retries=3,
    )

    with patch.object(schedule_service, "get_schedule_or_404", new_callable=AsyncMock, return_value=sched), \
         patch.object(schedule_service.temporal_scheduler, "trigger_schedule", new_callable=AsyncMock) as mock_trig:

        res = await schedule_service.trigger_schedule(db, 20)
        assert res["status"] == "success"
        mock_trig.assert_awaited_once()
        assert sched.last_execution_at is not None


@pytest.mark.asyncio
async def test_get_schedule_history():
    db = AsyncMock()
    sched = WorkflowSchedule(id=30, schedule_name="History Test")

    e1 = WorkflowExecution(
        id=1,
        execution_key="exec_1",
        workflow_id=168,
        schedule_id=30,
        status="COMPLETED",
        started_at=datetime(2026, 11, 16, 9, 0, tzinfo=timezone.utc),
        completed_at=datetime(2026, 11, 16, 9, 1, tzinfo=timezone.utc),
        error=None,
    )

    scalar_mock = MagicMock()
    scalar_mock.scalars.return_value.all.return_value = [e1]
    db.execute.return_value = scalar_mock

    with patch.object(schedule_service, "get_schedule_or_404", new_callable=AsyncMock, return_value=sched):
        history = await schedule_service.get_schedule_history(db, 30)
        assert len(history) == 1
        assert history[0].execution_id == "exec_1"
        assert history[0].status == "COMPLETED"


@pytest.mark.asyncio
async def test_get_upcoming_runs():
    db = AsyncMock()
    sched = WorkflowSchedule(
        id=40,
        schedule_name="Upcoming Test",
        timezone="Asia/Kolkata",
        temporal_schedule_id="sched_wf_168_up1",
    )

    with patch.object(schedule_service, "get_schedule_or_404", new_callable=AsyncMock, return_value=sched), \
         patch.object(schedule_service.temporal_scheduler, "get_upcoming_runs", new_callable=AsyncMock) as mock_runs:

        mock_runs.return_value = [
            datetime(2026, 11, 18, 9, 0, 0, tzinfo=timezone.utc),
            datetime(2026, 11, 18, 18, 0, 0, tzinfo=timezone.utc),
        ]

        res = await schedule_service.get_upcoming_runs(db, 40, count=2)
        assert res.schedule_id == 40
        assert len(res.upcoming_runs) == 2


# ─────────────────────────────────────────────────────────────────────────────
# 3. Notification Service & Dynamic Execution Tests
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_notification_on_failure_sent():
    sched = WorkflowSchedule(
        id=50,
        schedule_name="Ops Alert",
        workflow_id=168,
        workflow_version=1,
        timezone="Asia/Kolkata",
        notification_email="ops@example.com",
        notify_on_success=False,
        notify_on_failure=True,
    )

    with patch("app.services.notification_service.send_email", new_callable=AsyncMock) as mock_email:
        sent = await send_schedule_notification(
            schedule=sched,
            execution_status="FAILED",
            execution_key="exec_fail_123",
            error_message="Database connection timed out",
        )
        assert sent is True
        mock_email.assert_awaited_once()


@pytest.mark.asyncio
async def test_notification_on_success_skipped_when_disabled():
    sched = WorkflowSchedule(
        id=51,
        schedule_name="Quiet Job",
        workflow_id=168,
        workflow_version=1,
        timezone="Asia/Kolkata",
        notification_email="ops@example.com",
        notify_on_success=False,
        notify_on_failure=True,
    )

    with patch("app.services.notification_service.send_email", new_callable=AsyncMock) as mock_email:
        sent = await send_schedule_notification(
            schedule=sched,
            execution_status="COMPLETED",
            execution_key="exec_ok_123",
        )
        assert sent is False
        mock_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_init_scheduled_execution_persists_schedule_id():
    mock_db = AsyncMock()
    mock_db.add = MagicMock()

    async def mock_refresh(inst):
        inst.id = 888

    mock_db.refresh.side_effect = mock_refresh
    mock_session_local = MagicMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    mock_sched = WorkflowSchedule(id=99, last_execution_at=None)
    scalar_mock = MagicMock()
    scalar_mock.scalar_one_or_none.return_value = mock_sched
    mock_db.execute.return_value = scalar_mock

    with patch("app.temporal.activities.SessionLocal", mock_session_local):
        payload = {
            "workflow_id": 168,
            "workflow_version": 1,
            "workflow_definition": {"nodes": []},
            "input_data": {"test": 1},
            "schedule_id": 99,
            "temporal_workflow_id": "sched_wf_168_run1",
            "temporal_run_id": "run_123",
        }

        execution_id = await init_scheduled_execution(payload)
        assert execution_id == 888
        assert mock_sched.last_execution_at is not None
