# Control-Flow Node Input/Output Visibility

## Summary

Control-flow nodes (`if`, `else`, `else_if`, `switch`, `for_each`, `for_each_row`,
`while`, `do_while`, `repeat`, `break`, `continue`, `sequence`, `parallel`,
`start`, `end`) now show up in the execution UI with their **input**, **output**,
**status** and **timing**, the same as normal activities.

## Why they were not displayed before

The UI is driven by two things:

1. `ActivityExecution` rows in the database (one per node run), and
2. live events published through `publish_execution_event` (SSE stream).

Both were produced **only inside `execute_activity`**
([activities.py](../app/temporal/activities.py)), the generic Temporal activity
that runs registry activities.

Control-flow nodes never go through `execute_activity`. They are interpreted
directly **inside the Temporal workflow** (`DynamicWorkflow` in
[workflows.py](../app/temporal/workflows.py)), because they decide graph
traversal (branching, looping, break/continue) and that logic must be
deterministic workflow code, not an activity. So:

- no `ActivityExecution` row was created for them,
- no event was published,
- the frontend had nothing to render for those nodes.

## What changed and where

### 1. New Temporal activity: `record_control_flow_node`
File: [app/temporal/activities.py](../app/temporal/activities.py)

A small activity whose only job is to persist and publish a control-flow node's
lifecycle (workflow code can't touch the DB, so it must be an activity).

- `row_id=None` + status `RUNNING` → creates an `ActivityExecution` row
  (stores `node_id`, `activity_key`, `input_data`, `started_at`).
- Called again with the returned `row_id` + `COMPLETED` / `FAILED` → updates the
  same row with `output_data`, `error`, `completed_at`.
- After each commit it calls `publish_execution_event` with `type: "activity"`,
  the same event shape normal activities use, so the frontend needs no special
  handling.
- Returns the row id.

### 2. Registered in the worker
File: [app/temporal/worker.py](../app/temporal/worker.py)

`record_control_flow_node` added to the worker's `activities=[...]` list.
**The worker must be restarted** for this to take effect.

### 3. Workflow wrapper around node execution
File: [app/temporal/workflows.py](../app/temporal/workflows.py)

- The original inner `execute_node_and_downstream` was renamed to `_run_node`
  (logic untouched).
- A new `execute_node_and_downstream` wraps it. All existing recursive calls
  (downstream nodes, branches, loop bodies) resolve by name to the wrapper, so
  every node passes through it.
- Helper `_record_control_flow(...)` calls the `record_control_flow_node`
  activity.

Wrapper logic:

1. Look up the node. If it is **not** a control-flow node, or is skipped
   (in `stop_nodes` or already in `scope_executed`), just call `_run_node`
   unchanged. Normal activities keep emitting their own events.
2. Otherwise build the input via `_extract_node_payload` (config merged with
   input) and record **RUNNING**.
3. Run `_run_node`.
4. Output is read from `context[node_id]["data"]` (where the control-flow
   handlers already store results).
5. Record the final status:
   - success → `COMPLETED`
   - `ControlFlowSignal` (break / continue / end) → `COMPLETED`, then re-raise,
     because these are normal completions, not errors
   - any other exception → `FAILED` with the error message, then re-raise

## Design notes

- **Best-effort recording.** `_record_control_flow` catches all exceptions and
  logs a warning. A DB or publish failure must never fail the user's workflow.
  Retry policy is capped at 2 attempts, 30s timeout.
- **Determinism preserved.** Control-flow decisions still happen in workflow
  code; only the side effect (DB write and event) is delegated to an activity.
- **COMPLETED timing for branching nodes.** For `if`, loops, etc. the COMPLETED
  event fires after the selected branch or whole loop finishes, since
  `_run_node` includes the downstream execution. The RUNNING event shows
  immediately, so the UI shows the node as running while its branch executes.
- **Replay safety.** Adding a new activity call changes workflow history.
  In-flight executions started before deploy may hit a non-determinism error on
  replay; new executions are fine.

## How to verify

1. Restart the worker (`python -m app.temporal.worker`).
2. Run a workflow containing an `if` or `for_each` node.
3. Check the SSE stream or the execution's activity list: the control-flow node
   should appear with `RUNNING` then `COMPLETED`, with `input_data` and
   `output_data` populated.
