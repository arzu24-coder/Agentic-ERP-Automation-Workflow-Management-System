"""Pydantic schemas for the Advanced Workflow Scheduler.

Provides strict yet flexible validation tailored directly to the
Schedule Workflow frontend modal UI (Once and Recurring modes).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.clients.temporal_scheduler import normalize_time_slot_str


class NotificationConfig(BaseModel):
    """Optional notification settings for execution results."""

    email: str | None = Field(default=None, description="Notification email address")
    on_success: bool = Field(default=False, description="Send email notification on successful execution")
    on_failure: bool = Field(default=True, description="Send email notification on execution failure")

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError(f"Invalid email address: '{v}'")
        return cleaned


class ScheduleCreate(BaseModel):
    """Payload for creating an advanced workflow schedule matching UI controls."""

    schedule_name: str | None = Field(
        default=None,
        max_length=255,
        description="Optional human-readable schedule name (auto-generated if omitted)",
    )
    workflow_id: int = Field(..., description="ID of the workflow to execute")
    workflow_version: int = Field(default=1, description="Workflow version to execute")
    schedule_type: Literal["ONCE", "RECURRING"] = Field(
        default="RECURRING", description="Schedule type: ONCE (alarm) or RECURRING"
    )
    start_date: date = Field(..., description="Calendar start date (YYYY-MM-DD)")
    end_date: date | None = Field(default=None, description="Calendar end date (YYYY-MM-DD)")
    no_end_date: bool = Field(default=False, description="Whether the schedule has no end date")
    selected_days: list[str] | None = Field(
        default=None,
        description="List of weekdays (MONDAY, TUESDAY, etc.) or shortcuts (WEEKDAYS, WEEKENDS, ALL)",
    )
    time_slots: list[str] = Field(
        ...,
        min_length=1,
        description="List of time slots (HH:MM 24-hr or HH:MM AM/PM), e.g. ['09:00', '18:00'] or ['9:00 AM']",
    )
    timezone: str = Field(default="UTC", description="IANA timezone name, e.g. UTC or Asia/Kolkata")
    automatic_retry: bool = Field(default=False, description="Enable automatic retries on execution failure")
    max_retries: int = Field(default=3, ge=1, le=10, description="Maximum retry attempts (1 to 10)")
    notification: NotificationConfig | None = Field(
        default=None, description="Optional email notification settings"
    )
    input_payload: dict[str, Any] | None = Field(
        default=None, description="Optional JSON input payload passed to the workflow execution"
    )

    @model_validator(mode="before")
    @classmethod
    def preprocess_ui_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        # 1. Alias schedule_name if missing
        if not data.get("schedule_name"):
            wf_id = data.get("workflow_id", "Workflow")
            st = str(data.get("schedule_type", "Schedule")).title()
            data["schedule_name"] = f"Workflow {wf_id} ({st})"

        # 2. Date aliases (UI displays "SELECTED DATE" for ONCE, "DATE RANGE: From / To" for RECURRING)
        if "start_date" not in data or not data["start_date"]:
            for key in ("selected_date", "date", "from_date", "startDate", "selectedDate"):
                if key in data and data[key]:
                    data["start_date"] = data[key]
                    break

        if "end_date" not in data or not data["end_date"]:
            for key in ("to_date", "endDate"):
                if key in data and data[key]:
                    data["end_date"] = data[key]
                    break

        # 3. Time slots & time aliases (UI displays "Run at: 9:00 AM" or "TIME SLOTS")
        raw_slots = data.get("time_slots")
        if not raw_slots:
            for key in ("time", "run_at", "runAt", "times", "timeSlots"):
                if key in data and data[key]:
                    raw_slots = data[key]
                    break

        if raw_slots is not None:
            if isinstance(raw_slots, str):
                data["time_slots"] = [raw_slots]
            elif isinstance(raw_slots, (list, tuple)):
                data["time_slots"] = list(raw_slots)

        # 4. Weekdays aliases (UI displays "DAYS OF WEEK" Sun..Sat, Weekdays, Weekends, Every day)
        if "selected_days" not in data or data["selected_days"] is None:
            for key in ("days_of_week", "daysOfWeek", "days", "selectedDays"):
                if key in data and data[key] is not None:
                    data["selected_days"] = data[key]
                    break

        # 5. Retry alias (UI displays "Auto-retry on failure")
        if "automatic_retry" not in data or data["automatic_retry"] is None:
            for key in ("auto_retry", "autoRetry", "automaticRetry"):
                if key in data and data[key] is not None:
                    data["automatic_retry"] = data[key]
                    break

        # 6. Notification aliases (UI displays single input under "NOTIFICATION (OPTIONAL)")
        if "notification" not in data or data["notification"] is None:
            if "notification_email" in data and data["notification_email"]:
                data["notification"] = {"email": data["notification_email"]}
            elif "notificationEmail" in data and data["notificationEmail"]:
                data["notification"] = {"email": data["notificationEmail"]}
        elif isinstance(data["notification"], str):
            data["notification"] = {"email": data["notification"]}

        return data

    @field_validator("schedule_type", mode="before")
    @classmethod
    def normalize_type(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip().upper()
        return v

    @field_validator("time_slots")
    @classmethod
    def validate_time_slots(cls, slots: list[str]) -> list[str]:
        if not slots:
            raise ValueError("At least one time slot must be provided.")
        normalized: list[str] = []
        seen: set[str] = set()
        for slot in slots:
            cleaned = normalize_time_slot_str(str(slot))
            if cleaned in seen:
                raise ValueError(f"Duplicate time slot '{cleaned}' is not allowed.")
            seen.add(cleaned)
            normalized.append(cleaned)
        return sorted(normalized)

    @field_validator("selected_days")
    @classmethod
    def normalize_days(cls, days: list[str] | None) -> list[str] | None:
        if days is None:
            return None
        return [d.strip().upper() for d in days if d.strip()]

    @model_validator(mode="after")
    def validate_dates_and_days(self) -> ScheduleCreate:
        if self.schedule_type == "RECURRING":
            if not self.selected_days:
                raise ValueError("At least one weekday must be selected for RECURRING schedules.")
            if not self.no_end_date:
                if self.end_date is None:
                    raise ValueError("end_date is required when no_end_date is false.")
                if self.end_date < self.start_date:
                    raise ValueError(
                        f"end_date ({self.end_date}) cannot be earlier than start_date ({self.start_date})."
                    )
        elif self.schedule_type == "ONCE":
            today = date.today()
            if self.start_date < today:
                raise ValueError(f"For ONCE schedule, start_date ({self.start_date}) cannot be in the past.")

        return self


class ScheduleUpdate(BaseModel):
    """Payload for updating an existing workflow schedule. All fields optional."""

    schedule_name: str | None = Field(default=None, min_length=1, max_length=255)
    workflow_id: int | None = None
    workflow_version: int | None = None
    schedule_type: Literal["ONCE", "RECURRING"] | None = None
    start_date: date | None = None
    end_date: date | None = None
    no_end_date: bool | None = None
    selected_days: list[str] | None = None
    time_slots: list[str] | None = None
    timezone: str | None = None
    automatic_retry: bool | None = None
    max_retries: int | None = Field(default=None, ge=1, le=10)
    notification: NotificationConfig | None = None
    input_payload: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def preprocess_update_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        # Date aliases
        if "start_date" not in data or not data["start_date"]:
            for key in ("selected_date", "date", "from_date", "startDate", "selectedDate"):
                if key in data and data[key]:
                    data["start_date"] = data[key]
                    break

        if "end_date" not in data or not data["end_date"]:
            for key in ("to_date", "endDate"):
                if key in data and data[key]:
                    data["end_date"] = data[key]
                    break

        # Time slots
        raw_slots = data.get("time_slots")
        if not raw_slots:
            for key in ("time", "run_at", "runAt", "times", "timeSlots"):
                if key in data and data[key]:
                    raw_slots = data[key]
                    break

        if raw_slots is not None:
            if isinstance(raw_slots, str):
                data["time_slots"] = [raw_slots]
            elif isinstance(raw_slots, (list, tuple)):
                data["time_slots"] = list(raw_slots)

        # Weekdays
        if "selected_days" not in data or data["selected_days"] is None:
            for key in ("days_of_week", "daysOfWeek", "days", "selectedDays"):
                if key in data and data[key] is not None:
                    data["selected_days"] = data[key]
                    break

        # Retry
        if "automatic_retry" not in data or data["automatic_retry"] is None:
            for key in ("auto_retry", "autoRetry", "automaticRetry"):
                if key in data and data[key] is not None:
                    data["automatic_retry"] = data[key]
                    break

        # Notification
        if "notification" not in data or data["notification"] is None:
            if "notification_email" in data and data["notification_email"]:
                data["notification"] = {"email": data["notification_email"]}
            elif "notificationEmail" in data and data["notificationEmail"]:
                data["notification"] = {"email": data["notificationEmail"]}
        elif isinstance(data["notification"], str):
            data["notification"] = {"email": data["notification"]}

        return data

    @field_validator("schedule_type", mode="before")
    @classmethod
    def normalize_type(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip().upper()
        return v

    @field_validator("time_slots")
    @classmethod
    def validate_time_slots(cls, slots: list[str] | None) -> list[str] | None:
        if slots is None:
            return None
        if not slots:
            raise ValueError("time_slots cannot be empty.")
        normalized: list[str] = []
        seen: set[str] = set()
        for slot in slots:
            cleaned = normalize_time_slot_str(str(slot))
            if cleaned in seen:
                raise ValueError(f"Duplicate time slot '{cleaned}'.")
            seen.add(cleaned)
            normalized.append(cleaned)
        return sorted(normalized)


class ScheduleOut(BaseModel):
    """Read-model for a workflow schedule matching frontend UI expectations."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    schedule_name: str
    workflow_id: int
    workflow_version: int = 1
    schedule_type: str
    start_date: date
    end_date: date | None = None
    no_end_date: bool = False
    selected_days: list[str] | None = None
    days_of_week: list[str] | None = None
    time_slots: list[str]
    timezone: str
    automatic_retry: bool = False
    max_retries: int = 3
    notification: NotificationConfig | None = None
    notification_email: str | None = None
    input_payload: dict[str, Any] | None = None
    status: str
    temporal_schedule_id: str
    last_execution_at: datetime | None = None
    next_execution_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ScheduleActionResponse(BaseModel):
    """Generic status response for schedule operations."""

    status: str = "success"
    message: str
    schedule_id: int
    temporal_schedule_id: str | None = None


class ExecutionHistoryItem(BaseModel):
    """One run in the schedule's execution history."""

    model_config = ConfigDict(from_attributes=True)

    execution_id: str
    schedule_id: int | None = None
    workflow_id: int
    scheduled_time: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    status: str
    retry_count: int = 0
    error_message: str | None = None


class UpcomingRunsResponse(BaseModel):
    """Upcoming execution timestamps for a schedule."""

    schedule_id: int
    timezone: str
    upcoming_runs: list[datetime]
