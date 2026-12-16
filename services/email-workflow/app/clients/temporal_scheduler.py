"""Temporal Schedule API client adapter for Advanced Workflow Scheduler.

Encapsulates Temporal Schedule creation, update, pausing, resuming,
triggering, upcoming run calculations, and deletion using Temporal's native Schedule API.
Supports multi-time-slot calendar specifications, date ranges, retry policies, and timezones.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import re
from typing import Any
import zoneinfo

from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleCalendarSpec,
    ScheduleDescription,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleRange,
    ScheduleSpec,
    ScheduleState,
    ScheduleUpdate,
    ScheduleUpdateInput,
)
from temporalio.common import RetryPolicy

from app.config import logger, settings
from app.temporal.client import get_temporal_client

WEEKDAY_NAME_TO_INT: dict[str, int] = {
    "sunday": 0,
    "sun": 0,
    "monday": 1,
    "mon": 1,
    "tuesday": 2,
    "tue": 2,
    "tues": 2,
    "wednesday": 3,
    "wed": 3,
    "thursday": 4,
    "thu": 4,
    "thur": 4,
    "thurs": 4,
    "friday": 5,
    "fri": 5,
    "saturday": 6,
    "sat": 6,
}

TIME_SLOT_12H_REGEX = re.compile(r"^(\d{1,2}):(\d{2})\s*(AM|PM|am|pm)$")
TIME_SLOT_24H_REGEX = re.compile(r"^(\d{1,2}):(\d{2})$")


def validate_timezone(tz_name: str) -> zoneinfo.ZoneInfo:
    """Validate that the timezone string is a valid IANA timezone."""
    try:
        return zoneinfo.ZoneInfo(tz_name)
    except Exception as exc:
        raise ValueError(f"Invalid timezone '{tz_name}': {exc}") from exc


def validate_time_slot(time_slot: str) -> tuple[int, int]:
    """Validate time format (HH:MM, H:MM, or H:MM AM/PM) and return (hour, minute)."""
    s = time_slot.strip()
    m_12 = TIME_SLOT_12H_REGEX.match(s)
    if m_12:
        hour = int(m_12.group(1))
        minute = int(m_12.group(2))
        period = m_12.group(3).upper()
        if not (1 <= hour <= 12 and 0 <= minute <= 59):
            raise ValueError(f"Invalid 12-hour time '{time_slot}'. Hour must be 1..12 and minute 0..59.")
        if period == "AM":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
        return hour, minute

    m_24 = TIME_SLOT_24H_REGEX.match(s)
    if m_24:
        hour = int(m_24.group(1))
        minute = int(m_24.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"Invalid 24-hour time '{time_slot}'. Hour must be 0..23 and minute 0..59.")
        return hour, minute

    raise ValueError(f"Invalid time format '{time_slot}'. Expected HH:MM or HH:MM AM/PM (e.g. '09:00' or '9:00 AM').")


def normalize_time_slot_str(time_slot: str) -> str:
    """Normalize any supported time format into standard 24-hour 'HH:MM' string."""
    hour, minute = validate_time_slot(time_slot)
    return f"{hour:02d}:{minute:02d}"


def parse_selected_days(selected_days: list[str | int] | None) -> list[int]:
    """Parse list of weekday names, integers, or shortcuts to 0..6 (0=Sunday, 6=Saturday)."""
    if not selected_days:
        return []

    result: set[int] = set()
    for item in selected_days:
        if isinstance(item, int):
            if 0 <= item <= 6:
                result.add(item)
            else:
                raise ValueError(f"Weekday integer must be between 0 (Sunday) and 6 (Saturday), got: {item}")
            continue

        raw = str(item).strip().lower()
        if raw in ("weekdays", "weekday"):
            result.update([1, 2, 3, 4, 5])
        elif raw in ("weekends", "weekend"):
            result.update([0, 6])
        elif raw in ("all", "every_day", "everyday", "daily"):
            result.update([0, 1, 2, 3, 4, 5, 6])
        elif raw in WEEKDAY_NAME_TO_INT:
            result.add(WEEKDAY_NAME_TO_INT[raw])
        elif raw.isdigit():
            val = int(raw)
            if 0 <= val <= 6:
                result.add(val)
            else:
                raise ValueError(f"Weekday index must be 0..6, got: {val}")
        else:
            raise ValueError(f"Unrecognized weekday value: '{item}'")

    return sorted(result)


def build_advanced_schedule_spec(
    schedule_type: str,
    start_date: date,
    end_date: date | None,
    no_end_date: bool,
    selected_days: list[str | int] | None,
    time_slots: list[str],
    timezone_str: str,
) -> tuple[ScheduleSpec, ScheduleState]:
    """Build a Temporal ScheduleSpec and ScheduleState for ONCE or RECURRING schedules."""
    tz = validate_timezone(timezone_str)
    type_upper = schedule_type.strip().upper()

    if not time_slots:
        raise ValueError("At least one time slot is required (e.g. ['09:00']).")

    # Validate each time slot and ensure no duplicates
    parsed_slots: list[tuple[int, int]] = []
    seen_slots: set[tuple[int, int]] = set()
    for slot in time_slots:
        h, m = validate_time_slot(slot)
        if (h, m) in seen_slots:
            raise ValueError(f"Duplicate time slot '{slot}' detected.")
        seen_slots.add((h, m))
        parsed_slots.append((h, m))

    # Sort time slots chronologically
    parsed_slots.sort()

    calendars: list[ScheduleCalendarSpec] = []

    if type_upper == "ONCE":
        # Exactly on start_date for each specified time slot
        for hour, minute in parsed_slots:
            calendars.append(
                ScheduleCalendarSpec(
                    year=[ScheduleRange(start_date.year)],
                    month=[ScheduleRange(start_date.month)],
                    day_of_month=[ScheduleRange(start_date.day)],
                    hour=[ScheduleRange(hour)],
                    minute=[ScheduleRange(minute)],
                    second=[ScheduleRange(0)],
                )
            )

        start_at = datetime.combine(start_date, time(0, 0, 0), tzinfo=tz)
        end_at = datetime.combine(start_date, time(23, 59, 59), tzinfo=tz)

        spec = ScheduleSpec(
            calendars=calendars,
            time_zone_name=timezone_str,
            start_at=start_at,
            end_at=end_at,
        )
        state = ScheduleState(
            note=f"One-time schedule on {start_date} for slots: {time_slots}",
            paused=False,
            limited_actions=True,
            remaining_actions=len(time_slots),
        )
        return spec, state

    elif type_upper == "RECURRING":
        parsed_days = parse_selected_days(selected_days)
        if not parsed_days:
            raise ValueError("At least one weekday must be selected for RECURRING schedules.")

        if not no_end_date and end_date is not None and end_date < start_date:
            raise ValueError(f"End date ({end_date}) cannot be earlier than start date ({start_date}).")

        # Create one CalendarSpec per time slot across the selected weekdays
        for hour, minute in parsed_slots:
            calendars.append(
                ScheduleCalendarSpec(
                    day_of_week=[ScheduleRange(d) for d in parsed_days],
                    hour=[ScheduleRange(hour)],
                    minute=[ScheduleRange(minute)],
                    second=[ScheduleRange(0)],
                )
            )

        start_at = datetime.combine(start_date, time(0, 0, 0), tzinfo=tz)
        end_at = None if no_end_date or end_date is None else datetime.combine(end_date, time(23, 59, 59), tzinfo=tz)

        spec = ScheduleSpec(
            calendars=calendars,
            time_zone_name=timezone_str,
            start_at=start_at,
            end_at=end_at,
        )
        state = ScheduleState(
            note=f"Recurring schedule starting {start_date} on weekdays {selected_days}",
            paused=False,
            limited_actions=False,
        )
        return spec, state

    else:
        raise ValueError(f"Unsupported schedule_type '{schedule_type}'. Must be 'ONCE' or 'RECURRING'.")


class TemporalSchedulerClient:
    """Wrapper around Temporal Client Schedule APIs for Advanced Workflow Scheduler."""

    def __init__(self, client: Client | None = None) -> None:
        self._client = client

    async def _get_client(self) -> Client:
        if self._client is None:
            self._client = await get_temporal_client()
        return self._client

    async def create_schedule(
        self,
        schedule_id: str,
        workflow_id: int,
        workflow_version: int,
        workflow_definition: dict[str, Any],
        input_payload: dict[str, Any] | None,
        spec: ScheduleSpec,
        state: ScheduleState,
        automatic_retry: bool = False,
        max_retries: int = 3,
        db_schedule_id: int | None = None,
    ) -> None:
        """Create a new Temporal Schedule entity with retry and execution parameters."""
        client = await self._get_client()

        # Build execution payload passing workflow details and schedule tracking ID
        payload: dict[str, Any] = {
            "workflow_id": workflow_id,
            "workflow_version": workflow_version,
            "workflow_definition": workflow_definition,
            "input_data": input_payload or {},
            "schedule_id": db_schedule_id,
        }

        # Configure workflow-level retry policy
        retry_policy: RetryPolicy | None = None
        if automatic_retry:
            retry_policy = RetryPolicy(
                maximum_attempts=max(1, max_retries),
                initial_interval=timedelta(seconds=15),
                maximum_interval=timedelta(minutes=10),
                backoff_coefficient=2.0,
            )
        else:
            retry_policy = RetryPolicy(maximum_attempts=1)

        action = ScheduleActionStartWorkflow(
            workflow="DynamicWorkflow",
            args=[payload],
            id=f"sched_wf_{workflow_id}_{schedule_id}",
            task_queue=settings.temporal_task_queue,
            retry_policy=retry_policy,
        )

        policy = SchedulePolicy(
            overlap=ScheduleOverlapPolicy.BUFFER_ONE,
            catchup_window=timedelta(minutes=15),
            pause_on_failure=False,
        )

        schedule = Schedule(
            action=action,
            spec=spec,
            state=state,
            policy=policy,
        )

        logger.info(
            "Creating Temporal schedule",
            temporal_schedule_id=schedule_id,
            workflow_id=workflow_id,
            automatic_retry=automatic_retry,
            max_retries=max_retries,
        )

        await client.create_schedule(
            id=schedule_id,
            schedule=schedule,
        )

    async def update_schedule(
        self,
        schedule_id: str,
        spec: ScheduleSpec | None = None,
        state: ScheduleState | None = None,
        workflow_id: int | None = None,
        workflow_version: int | None = None,
        workflow_definition: dict[str, Any] | None = None,
        input_payload: dict[str, Any] | None = None,
        automatic_retry: bool | None = None,
        max_retries: int | None = None,
        db_schedule_id: int | None = None,
    ) -> None:
        """Update an existing Temporal Schedule and its action definition."""
        client = await self._get_client()
        handle = client.get_schedule_handle(schedule_id)

        async def _updater(input_data: ScheduleUpdateInput) -> ScheduleUpdate:
            curr_schedule = input_data.description.schedule
            new_spec = spec if spec is not None else curr_schedule.spec
            new_state = state if state is not None else curr_schedule.state

            new_action = curr_schedule.action
            existing_args = getattr(curr_schedule.action, "args", [{}])[0]

            new_payload: dict[str, Any] = {
                "workflow_id": workflow_id or existing_args.get("workflow_id"),
                "workflow_version": workflow_version or existing_args.get("workflow_version", 1),
                "workflow_definition": workflow_definition or existing_args.get("workflow_definition"),
                "input_data": input_payload if input_payload is not None else existing_args.get("input_data", {}),
                "schedule_id": db_schedule_id or existing_args.get("schedule_id"),
            }

            # Update retry policy if requested
            retry_policy = getattr(curr_schedule.action, "retry_policy", None)
            if automatic_retry is not None or max_retries is not None:
                is_retry = automatic_retry if automatic_retry is not None else (retry_policy is not None and retry_policy.maximum_attempts > 1)
                retries_cnt = max_retries if max_retries is not None else (retry_policy.maximum_attempts if retry_policy else 3)
                if is_retry:
                    retry_policy = RetryPolicy(
                        maximum_attempts=max(1, retries_cnt),
                        initial_interval=timedelta(seconds=15),
                        maximum_interval=timedelta(minutes=10),
                        backoff_coefficient=2.0,
                    )
                else:
                    retry_policy = RetryPolicy(maximum_attempts=1)

            new_action = ScheduleActionStartWorkflow(
                workflow="DynamicWorkflow",
                args=[new_payload],
                id=f"sched_wf_{new_payload['workflow_id']}_{schedule_id}",
                task_queue=settings.temporal_task_queue,
                retry_policy=retry_policy,
            )

            return ScheduleUpdate(
                schedule=Schedule(
                    action=new_action,
                    spec=new_spec,
                    state=new_state,
                    policy=curr_schedule.policy,
                )
            )

        logger.info("Updating Temporal schedule", temporal_schedule_id=schedule_id)
        await handle.update(_updater)

    async def pause_schedule(self, schedule_id: str, note: str = "Paused by user") -> None:
        """Pause a Temporal Schedule."""
        client = await self._get_client()
        handle = client.get_schedule_handle(schedule_id)
        logger.info("Pausing Temporal schedule", temporal_schedule_id=schedule_id)
        await handle.pause(note=note)

    async def resume_schedule(self, schedule_id: str, note: str = "Resumed by user") -> None:
        """Resume a Temporal Schedule."""
        client = await self._get_client()
        handle = client.get_schedule_handle(schedule_id)
        logger.info("Resuming Temporal schedule", temporal_schedule_id=schedule_id)
        await handle.unpause(note=note)

    async def delete_schedule(self, schedule_id: str) -> None:
        """Delete a Temporal Schedule."""
        client = await self._get_client()
        handle = client.get_schedule_handle(schedule_id)
        logger.info("Deleting Temporal schedule", temporal_schedule_id=schedule_id)
        await handle.delete()

    async def trigger_schedule(self, schedule_id: str) -> None:
        """Trigger an immediate execution of a Temporal Schedule."""
        client = await self._get_client()
        handle = client.get_schedule_handle(schedule_id)
        logger.info("Triggering Temporal schedule immediately", temporal_schedule_id=schedule_id)
        await handle.trigger()

    async def describe_schedule(self, schedule_id: str) -> ScheduleDescription:
        """Fetch current status and metadata of a Temporal Schedule."""
        client = await self._get_client()
        handle = client.get_schedule_handle(schedule_id)
        return await handle.describe()

    async def get_upcoming_runs(self, schedule_id: str, count: int = 5) -> list[datetime]:
        """Query next upcoming action execution times from Temporal."""
        desc = await self.describe_schedule(schedule_id)
        action_times = desc.info.next_action_times
        return list(action_times[:count]) if action_times else []


temporal_scheduler = TemporalSchedulerClient()
