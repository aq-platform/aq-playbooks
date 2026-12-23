# Exhausted slot: archive the attempt and free the slot

Run by the global supervisor. A project supervisor may cancel or abandon an
attempt its project launched. The slot commands are the global supervisor's
and the owner's.

## Trigger

A worker slot is **exhausted** when it is held, no agent runs in it, and
in-place recovery has nothing left to do. The node then cannot take work on
that slot. Signs of one:

- the digest or `worker.list` reports the slot held;
- the attempt behind it is stopped but unsettled;
- `task.work` keeps the task on that attempt.

A slot whose agent is still running is not exhausted. Leave it to its attempt.

## Thresholds

- `global.supervisor_limits.repair_no_progress_ms`: a held slot whose attempt
  has made no progress for this long is treated as exhausted. Progress means new
  agent turns, a new result, or a hold that ended.
- `global.supervisor_limits.digest_interval_ms`: re-read the diagnosis and the
  slot on each digest wake, no faster.
- `global.supervisor_limits.repair_failure_count` and
  `global.supervisor_limits.repair_failure_window_ms`: exhausted slots with one
  cause count toward [repeated-failure.md](repeated-failure.md).

## Steps

1. **Diagnose fresh.** Run `worker.hold_diagnosis.request` for the slot. Give
   it `operation_id` uuid5 of `slot-diagnosis:<node>:<boot>:<slot>:<attempt>`
   and a `target` with the `machine_id`, `node_id`, `boot_id`, `slot`,
   `expected_attempt_id` and `expected_generation` from the held-slot report.
   Then read `worker.hold_diagnosis.show`. Act only on verified evidence from
   the node's current boot. "Fresh evidence unavailable" means wait for the next
   wake, not act.
2. **Make sure no agent runs.** Read `attempt.show`. If the attempt is still
   running, stop it first with `attempt.cancel` and a reason, then wait until it
   reports stopped.
3. **Keep the work.** The attempt's recorded commits are already on its task
   branch. If the diagnosis shows unpublished source, do not discard it. Settle
   a finished result that is retained elsewhere through its own command (for
   example `attempt.settle_external` for a verified merge).
4. **Archive and free the slot.** On a server with add07564, run
   `worker.slot.recover` with:
   - `node_id` and `slot`;
   - `kind` `slot_recover_archive_v1`;
   - `archive_id` (see the assumptions in [README.md](README.md));
   - `operation_id`: uuid5 of `slot-recover:<node>:<boot>:<slot>`.

   It archives the slot's state and frees the slot. On a server without it, run
   `worker.slot.release` (`kind` `slot_release_v1`), which archives the state
   without recovering it.
5. **Release the task.** If the attempt is stopped and unsettled, run
   `attempt.abandon` with a reason that names the diagnosis operation. This
   cannot be undone. It ends the attempt's hold on the task, so the task is
   offered again. A platform fault is not charged to the task (self-repair
   rule 1).

## Verification

- `worker.list` (or the next held-slot report) no longer shows the slot held.
- The node takes an offer on it: a later `attempt.show` on that node and slot.
- `task.work` shows the task free or on a new attempt, with `last_closure`
  recording the abandoned one.

## Failure and rollback

- `worker.slot.recover` or `worker.slot.release` refused because the slot is
  not held: someone else freed it. Verify, and stop.
- The slot is held again by the same cause within `repair_failure_window_ms`:
  it counts for [repeated-failure.md](repeated-failure.md), with signature
  `worker-slot:<cause from the diagnosis>`. Do not loop slot recovery on one
  node: after the second time, leave the node for the fix task.
- The command is refused for any other reason, or the node stays unreachable:
  [no-progress.md](no-progress.md).

## Evidence

Record these in the comment on the task and in the supervisor notes:

- the diagnosis operation id and its verified evidence;
- the attempt id and its state before;
- the recover or release operation id;
- the `attempt.abandon` operation id;
- the `worker.list` and `task.work` readings after.
