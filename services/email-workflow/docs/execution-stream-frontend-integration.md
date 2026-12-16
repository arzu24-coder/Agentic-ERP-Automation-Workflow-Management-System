# Workflow Execution — Live Status Stream (Frontend Integration Guide)

## Endpoint

```
GET /executions/{execution_key}/stream
```

`execution_key` is the same string you already get back from starting a run (e.g. `exec_abc123...`) — no new ID concept, just a new endpoint on it.

## How to connect

Use the browser's native `EventSource` — no library needed.

```js
const stream = new EventSource(`/executions/${executionKey}/stream`);

stream.onmessage = (e) => {
  const event = JSON.parse(e.data);
  handleEvent(event);
};

stream.onerror = () => {
  // See "Error handling" below.
};
```

Open this **once**, right after you get `execution_key` back from starting a run. Do not poll, do not call it repeatedly — it's a single long-lived connection that pushes updates to you.

## Event shape

Every message on `onmessage` is one JSON object:

```ts
type ExecutionEvent = {
  type: "activity" | "workflow";
  node_id: string | null;        // null for "workflow" events
  activity_key: string | null;   // null for "workflow" events
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED";
  input_data: object | null;
  output_data: object | null;
  error: string | null;
  started_at: string | null;     // ISO timestamp
  completed_at: string | null;   // ISO timestamp
};
```

- **`type: "activity"`** → one specific node changed status. Use `node_id` to find it on your canvas/graph and update its badge/color.
- **`type: "workflow"`** → the whole run's status changed (started, or finished). This is your signal for overall run state, separate from any individual node.

## What to do with each event

```js
function handleEvent(event) {
  if (event.type === "activity") {
    updateNode(event.node_id, {
      status: event.status,        // drive color/badge/spinner
      output: event.output_data,   // show on click/hover
      error: event.error,          // show if FAILED
    });
  }

  if (event.type === "workflow") {
    updateRunBanner(event.status); // e.g. "Running" / "Completed" / "Failed"

    if (event.status === "COMPLETED" || event.status === "FAILED") {
      stream.close();  // stop listening, run is over
    }
  }
}
```

## Closing the connection — your responsibility, 3 triggers

1. **Terminal status received** (as shown above) — call `stream.close()` yourself once you see `type: "workflow"` with `status: "COMPLETED"` or `"FAILED"`. The server also closes its side at that point, but closing from your side too avoids the browser trying to reconnect to a finished run.
2. **User navigates away / component unmounts** — always clean up:
   ```js
   useEffect(() => {
     const stream = new EventSource(`/executions/${executionKey}/stream`);
     stream.onmessage = ...;
     return () => stream.close();  // React cleanup
   }, [executionKey]);
   ```
3. **User cancels/reruns manually** — close the old stream before opening a new one for a new run.

## Error handling

```js
stream.onerror = () => {
  // If we already saw a terminal status, this is expected — ignore.
  // Otherwise: the connection dropped before completion.
  //   - EventSource auto-retries by default — usually nothing to do.
  //   - If you want a hard fallback, do one GET to the existing
  //     polling endpoint to get the current true state:
  fetch(`/executions/${executionKey}`).then(r => r.json()).then(showFinalState);
};
```

You don't need to write reconnect logic — `EventSource` retries automatically and the backend resumes exactly where it left off (you don't need to do anything for this either, it's transparent).

## Joining mid-run (user opens the page while it's already running)

No special handling needed on your end — just open the `EventSource` the same way. The first few messages you receive will be the already-completed nodes' results (delivered instantly), immediately followed by live updates for whatever's still running. Your `onmessage` handler doesn't need to know or care whether an event is "catch-up" or "live" — treat every message identically.

## What you don't need to build

- No polling / `setInterval`.
- No manual reconnect logic.
- No manual "have I seen this event before" dedup logic.
- No separate initial fetch before opening the stream — backlog arrives on the same connection.

## Fallback that already exists

`GET /executions/{execution_key}` (unchanged, still works) — returns the full current snapshot in one JSON response. Useful as a one-off fallback (e.g. on `onerror`, or for a "run history" list view that doesn't need live updates).
