# No-progress hold: escalate with the root cause

Run first by the project supervisor of the held task. It hands up with
`supervisor.escalate` what it cannot fix. The global supervisor then fixes it,
files it, or asks the owner. A hold is escalated with its root cause: what
stops it, and why the event that should end it has not come. "Still held" is
not a cause, and "retry" is not an escalation.

## Trigger

A task or delivery result makes no progress. The digest reports it, or
`task.work` shows it, with none of these for longer than the no-progress
threshold:

- a new attempt;
- new agent turns;
- a new result;
- an input change (task text, a dependency, a comment, an answer);
- the end of its hold.

Not a trigger:

- **A dependency wait** shorter than its threshold.
- **A pending owner question** (`owner_question_pending`): the answer ends it.
- **A hold whose `ends_on` event is a Setting** the owner chose to keep.

## Thresholds

- `global.supervisor_limits.repair_no_progress_ms`: how long a hold may make no
  progress before this runbook starts.
- `global.supervisor_limits.digest_dependency_wait_ms`: a wait on an unfinished
  dependency is normal for this long. After it, the dependency is itself the
  cause to find.
- `global.supervisor_limits.digest_interval_ms`: look again on each digest
  wake. Each step below is one pass, not a loop.

## Steps

1. **Read the hold.** Use these reads:
   - `task.work`: the hold, its `ends_on`, `last_closure` and `routing`;
   - `task.history`;
   - `attempt.show` of the newest attempt;
   - `wait.list` and `question.show` for pending questions.

   Name the event the hold waits for (`ends_on`) and why it has not come.
2. **Find the root cause.** Choose one class and act on it:
   - **Platform** (launch, node, harness, held slot): a held slot goes to
     [exhausted-slot.md](exhausted-slot.md). A launch streak or node fault is
     counted for [repeated-failure.md](repeated-failure.md).
   - **AQ defect** (delivery, playbook, server behaviour): follow
     [repeated-failure.md](repeated-failure.md). When the task waits on a fix
     task, record a dependency edge (`task.dependency.add`), so the hold ends
     when the fix lands.
   - **Task input** (its own instructions make it fail, or a criterion cannot be
     met in a sandbox): narrow it inside the project with `task.edit`, when the
     change can be undone. File each dropped promise with `task.create`, and post
     a `supervisor.post` notice (self-repair rule 6). The edit is new input, so
     the task goes back to its agent.
   - **Dependency** (a wait longer than `digest_dependency_wait_ms`): find the
     dependency's own root cause with this runbook. The dependency is the task
     to fix.
   - **A decision outside the supervisor's authority**: escalate (step 3).
3. **Escalate the cause.**
   - **The project supervisor** runs `supervisor.escalate` with `project_id`,
     `task_id`, and `decision_needed`. `decision_needed` states the class, the
     evidence and the action it cannot take, and why that action is not its own.
   - **The global supervisor** acts if the action is in its authority: a
     control command, a fix task, a cross-project dependency.
   - **The owner** is asked only for a choice that widens scope, crosses
     projects or cannot be undone. Use `supervisor.owner_escalate` with:
     - the project, the task, and the exact decision;
     - two to ten choices and the recommended one;
     - `decision_id` uuid5 of `no-progress:<task>:<cause>`, at `revision` 1;
     - a higher revision only when the decision or its choices change.
4. **Leave a trail.** Comment the cause and the action taken on the task
   (`task.comment.add`). The next wake then sees that the hold was owned, and
   does not escalate it again for the same cause.

## Verification

Within the next `repair_no_progress_ms`, the task makes progress: a new
attempt, new turns, a result, or its hold ends. It may instead be parked on a
named event that is now on its way, such as a dependency edge to a fix task, an
open owner decision or a deploy operation. If neither happened, the cause was
wrong. Start again at step 1, and record why the first cause did not hold.

## Failure and rollback

- The same task reaches this runbook twice for the same cause: the action did
  not work. Escalate one level up with both passes' evidence. Never repeat the
  same action.
- Many tasks are held for one cause: that is one signature for
  [repeated-failure.md](repeated-failure.md), not one escalation per task.
- An owner question already open for this decision: do not ask again. Comment
  the new evidence on the task.

## Evidence

Record these in the comment on the task and in the supervisor notes:

- the hold and its `ends_on`;
- how long it made no progress, and the `repair_no_progress_ms` it was compared
  with;
- the cause class and the readings that show it;
- the action taken (command and operation id) or the escalation (message, or
  `decision_id` and revision).
