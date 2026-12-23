# Roll a worker revision: canary, then the fleet

Run by the global supervisor with `worker.rollout.start` and
`worker.rollout.show` from aq-server add07564. One rollout first updates a
single canary node to the revision and verifies it. Only then does the fleet
follow. A failed verification rolls the canary or fleet back automatically.

## Trigger

An aq-worker revision on its `main` carries a fix that the fleet needs. Typical
causes:

- a merged repair task ([repeated-failure.md](repeated-failure.md)) whose
  signature is a worker fault;
- the owner asked for a rollout.

The revision is a full 40-hex commit.

## Thresholds

- `global.supervisor_limits.digest_interval_ms`: read `worker.rollout.show` on
  each digest wake while the rollout is open. Do not poll faster.
- `global.supervisor_limits.repair_failure_count` and
  `global.supervisor_limits.repair_failure_window_ms`: a rollout that ends
  `rolled_back` or `failed` counts as one occurrence of its signature in
  [repeated-failure.md](repeated-failure.md). Reaching the count files one fix
  task. A single rollback still gets a comment on the task that asked for the
  rollout.

The rollout's own timing and verification limits belong to the server, not to
this runbook.

## Steps

1. **One at a time.** Read `server.status`. If a restart or deploy is open,
   wait. Read `worker.rollout.show` for the newest rollout operation the
   supervisor started (its notes keep the id). If it is in `canary`,
   `verifying`, `fleet` or `rolling_back`, wait. Never start a second rollout
   over an open one.
2. **Choose the canary.** From `worker.list`, choose a node that is online and
   seen recently, has storage headroom, and has finished an attempt recently
   (`attempt.show` of an attempt on it). Choose a node that runs ordinary
   project work, so an agent can start on it soon. Do not choose a node whose
   slot is held ([exhausted-slot.md](exhausted-slot.md)). Record the node id and
   its current `worker_build` (`attempt.show` reports the `worker_commit` the
   node ran).
3. **Start.** Run `worker.rollout.start` with:
   - `canary_node_id`;
   - `revision`;
   - `operation_id`: uuid5 of `worker-rollout:<revision>:<canary_node_id>`;
   - `reason`: the tasks or results it ships.

   There is no fleet-only mode. A canary is always required.
4. **Watch.** On each digest wake read `worker.rollout.show` with the operation.
   The states are:
   - in progress: `canary`, `verifying`, `fleet`, `rolling_back`;
   - terminal: `succeeded`, `rolled_back`, `rollback_failed`, `failed`.

   While the canary runs, start no other worker, slot or server control.

## Verification

The server moves past `verifying` only after the canary succeeds at that exact
revision. The supervisor checks the same chain independently before it reports
`succeeded`. Note that no command reads a node's revision directly.

1. **The node runs the new revision.** An attempt that started on the canary
   after the rollout began shows `worker_build.worker_commit` equal to the
   revision, or to its prefix, in `attempt.show`.
2. **An agent started.** That attempt has agent turns (`task.work` /
   `attempt.show`). It is not a launch failure.
3. **The agent finished.** That attempt ended.
4. **A result was recorded.** `result.show` / `result.list` shows the attempt's
   result.

After `succeeded`, a later attempt on another node shows the same
`worker_commit` (the fleet followed).

Then post the outcome with `supervisor.post`. Comment the evidence on the task
that asked for the rollout.

## Failure and rollback

Rollback is automatic. There is no separate rollback command.

- `rolled_back`: verification failed and the server put the nodes back. Do not
  start the same revision again. Record the occurrence for
  [repeated-failure.md](repeated-failure.md) with signature
  `worker-rollout:<revision>:<state the rollout failed in>`. Wait for a new
  revision that carries a fix.
- `failed`: the rollout did not start or could not proceed. Read its reason in
  `worker.rollout.show`. Fix what is in the supervisor's authority, such as a
  canary that went offline: choose another canary and use a new operation id. A
  refusal for the revision itself is a failure signature, as above.
- `rollback_failed`: some nodes may run the bad revision. Do not start a new
  rollout and do not release slots on those nodes. Run
  `supervisor.owner_escalate` at once with the operation id and the nodes
  `worker.list` shows. The decision is how to restore the fleet: by hand, or by
  a new rollout to the previous revision with a healthy canary. Recommend the
  rollout to the previous revision.
- **A regression found after `succeeded`.** For example, the
  [repeated-failure.md](repeated-failure.md) count is reached on the new revision.
  Roll back with a new `worker.rollout.start` to the previous revision (from step
  2's `worker_commit`), with a canary, through this same runbook.

## Evidence

Record these in the rollout pass's comment and in the supervisor notes:

- the revision and the canary node id;
- the operation id;
- each state `worker.rollout.show` reported, with when it was read;
- the verifying attempt and result ids with their `worker_commit`;
- the terminal state.
