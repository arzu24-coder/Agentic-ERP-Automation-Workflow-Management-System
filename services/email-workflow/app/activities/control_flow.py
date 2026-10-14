"""Control-flow activity definitions and metadata classes.

These 25 classes implement the standard BaseActivity contract for schema,
catalog, validation, and frontend consistency.

IMPORTANT ARCHITECTURAL RULE:
Actual runtime control-flow semantics (branching, loops, signals, timers,
parallel execution, child workflows, try/catch/finally) are interpreted
directly inside `DynamicWorkflow` within the Temporal workflow environment.
These classes provide the required activity catalog definitions and BaseActivity
implementations.
"""

from __future__ import annotations

import logging
from typing import Any

from app.activities.base import BaseActivity, build_result

logger = logging.getLogger(__name__)


class StartActivity(BaseActivity):
    """Workflow Start node."""

    activity_key = "start"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"started": True}, activity_key=self.activity_key)


class EndActivity(BaseActivity):
    """Workflow End node."""

    activity_key = "end"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"ended": True, "result": input_data.get("result")},
            activity_key=self.activity_key,
        )


class IfActivity(BaseActivity):
    """Conditional branching node."""

    activity_key = "if"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"condition": input_data.get("condition")},
            activity_key=self.activity_key,
        )


class ElseActivity(BaseActivity):
    """Else branch fallback node."""

    activity_key = "else"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"branch": "else"}, activity_key=self.activity_key)


class ElseIfActivity(BaseActivity):
    """Else-If conditional branching node."""

    activity_key = "else_if"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"condition": input_data.get("condition")},
            activity_key=self.activity_key,
        )


class SwitchActivity(BaseActivity):
    """Multi-way switch branch node."""

    activity_key = "switch"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"expression": input_data.get("expression")},
            activity_key=self.activity_key,
        )


class ForEachActivity(BaseActivity):
    """Loop over a collection."""

    activity_key = "for_each"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"collection": input_data.get("collection")},
            activity_key=self.activity_key,
        )


class ForEachRowActivity(BaseActivity):
    """Loop over rows of tabular data."""

    activity_key = "for_each_row"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"collection": input_data.get("collection")},
            activity_key=self.activity_key,
        )


class WhileActivity(BaseActivity):
    """Pre-condition while loop."""

    activity_key = "while"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"condition": input_data.get("condition")},
            activity_key=self.activity_key,
        )


class DoWhileActivity(BaseActivity):
    """Post-condition do-while loop."""

    activity_key = "do_while"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"condition": input_data.get("condition")},
            activity_key=self.activity_key,
        )


class RepeatActivity(BaseActivity):
    """Count-based loop."""

    activity_key = "repeat"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"count": input_data.get("count")},
            activity_key=self.activity_key,
        )


class BreakActivity(BaseActivity):
    """Break loop signal node."""

    activity_key = "break"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"signal": "break"}, activity_key=self.activity_key)


class ContinueActivity(BaseActivity):
    """Continue loop signal node."""

    activity_key = "continue"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"signal": "continue"}, activity_key=self.activity_key)


class SequenceActivity(BaseActivity):
    """Sequential sub-pipeline execution node."""

    activity_key = "sequence"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"executed": True}, activity_key=self.activity_key)


class ParallelActivity(BaseActivity):
    """Concurrent branch execution node."""

    activity_key = "parallel"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"executed": True}, activity_key=self.activity_key)


class DelayActivity(BaseActivity):
    """Workflow timer/delay node."""

    activity_key = "delay"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"duration": input_data.get("duration")},
            activity_key=self.activity_key,
        )


class TimeoutActivity(BaseActivity):
    """Workflow execution timeout scope node."""

    activity_key = "timeout"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"timeout": input_data.get("timeout")},
            activity_key=self.activity_key,
        )


class TryActivity(BaseActivity):
    """Error handling Try block node."""

    activity_key = "try"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"block": "try"}, activity_key=self.activity_key)


class CatchActivity(BaseActivity):
    """Error handling Catch block node."""

    activity_key = "catch"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"block": "catch"}, activity_key=self.activity_key)


class FinallyActivity(BaseActivity):
    """Error handling Finally block node."""

    activity_key = "finally"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(True, data={"block": "finally"}, activity_key=self.activity_key)


class ThrowActivity(BaseActivity):
    """Explicit error throw node."""

    activity_key = "throw"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        error_msg = input_data.get("error") or input_data.get("message") or "Workflow error thrown"
        return build_result(False, error=error_msg, activity_key=self.activity_key)


class RethrowActivity(BaseActivity):
    """Rethrow caught exception node."""

    activity_key = "rethrow"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(False, error="Rethrown workflow error", activity_key=self.activity_key)


class LogMessageActivity(BaseActivity):
    """Log message node."""

    activity_key = "log_message"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        message = input_data.get("message", "")
        level = (input_data.get("level") or "info").lower()
        if level == "error":
            logger.error("Workflow log: %s", message)
        elif level == "warning" or level == "warn":
            logger.warning("Workflow log: %s", message)
        else:
            logger.info("Workflow log: %s", message)
        return build_result(True, data={"message": message, "level": level}, activity_key=self.activity_key)


class CommentActivity(BaseActivity):
    """Non-executable documentation/comment node."""

    activity_key = "comment"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={"comment": input_data.get("comment", "")},
            activity_key=self.activity_key,
        )


class InvokeWorkflowActivity(BaseActivity):
    """Invoke child/sub-workflow node."""

    activity_key = "invoke_workflow"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        return build_result(
            True,
            data={
                "workflow_id": input_data.get("workflow_id") or input_data.get("target_workflow"),
                "status": "invoked",
            },
            activity_key=self.activity_key,
        )


CONTROL_FLOW_ACTIVITIES: dict[str, type[BaseActivity]] = {
    StartActivity.activity_key: StartActivity,
    EndActivity.activity_key: EndActivity,
    IfActivity.activity_key: IfActivity,
    ElseActivity.activity_key: ElseActivity,
    ElseIfActivity.activity_key: ElseIfActivity,
    SwitchActivity.activity_key: SwitchActivity,
    ForEachActivity.activity_key: ForEachActivity,
    ForEachRowActivity.activity_key: ForEachRowActivity,
    WhileActivity.activity_key: WhileActivity,
    DoWhileActivity.activity_key: DoWhileActivity,
    RepeatActivity.activity_key: RepeatActivity,
    BreakActivity.activity_key: BreakActivity,
    ContinueActivity.activity_key: ContinueActivity,
    SequenceActivity.activity_key: SequenceActivity,
    ParallelActivity.activity_key: ParallelActivity,
    DelayActivity.activity_key: DelayActivity,
    TimeoutActivity.activity_key: TimeoutActivity,
    TryActivity.activity_key: TryActivity,
    CatchActivity.activity_key: CatchActivity,
    FinallyActivity.activity_key: FinallyActivity,
    ThrowActivity.activity_key: ThrowActivity,
    RethrowActivity.activity_key: RethrowActivity,
    LogMessageActivity.activity_key: LogMessageActivity,
    CommentActivity.activity_key: CommentActivity,
    InvokeWorkflowActivity.activity_key: InvokeWorkflowActivity,
}
