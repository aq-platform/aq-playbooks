# Repeated failure: one signature, one top-priority fix task

Run by the global supervisor. A project supervisor that sees a signature
repeat in its own project hands it up with `supervisor.escalate`, naming the
signature and its evidence. The aim is one open fix task per signature, at the
highest priority. Never file a task per occurrence, and never file a second
task for a signature that already has an open one.

## Trigger

The same failure keeps coming back across tasks, attempts or control
operations. Sources the supervisor reads:

- **Attempts:** `task.work` (`last_closure`) and `attempt.show` (closure,
  stage, error), from the digest.
- **Result reviews** (add07564): reviews of `criteria_not_met` and
  `partial_result`, read with `result.review.list` / `result.review.show`.
- **Failed release checks** (`server.release_checks`).
- **Deploy outcomes** ([deploy.md](deploy.md)).
- **Rollout outcomes** ([worker-rollout.md](worker-rollout.md)).

A **signature** is the failure without its instance. It has three parts:

- the failing **component**, such as `worker-launch`, `delivery`, `deploy` or
  `worker-rollout`;
- the typed **error or closure code**;
- the first error line, normalised: ids, hashes, paths, numbers and times are
  removed.

Its key is `sha256(component + "\n" + code + "\n" + line)`, the first 32 hex
digits. The task's label is `aq-repair:<key>`, 43 bytes, inside the 128-byte
label limit. A failure the platform already pays for counts too, because the
fix is AQ's. One example is a launch that never reached an agent, which
self-repair rule 1 does not charge to the task. Do not count:

- a failure a task's own instructions cause (handle it in its task);
- a blocked result with a stated need (rule 3);
- a person's or owner's pending decision.

## Thresholds

- `global.supervisor_limits.repair_failure_count`: the occurrences of one
  signature that make it repeated.
- `global.supervisor_limits.repair_failure_window_ms`: those occurrences must
  fall within this window, counted back from now.
- `global.supervisor_limits.repair_tasks_per_tick`: the most new fix tasks one
  pass files. Comments on existing tasks do not count.
- `global.supervisor_limits.repair_evidence_rows`: the most evidence rows in
  one task body or comment.
- `global.supervisor_limits.repair_project`: the project fix tasks are filed
  in. The owner sets it.
- `global.supervisor_limits.repair_workspace_projects`: the projects, at most
  16, whose sources a fix task may be given access to. The owner sets it.
- `global.swarm.limits.result_review_window_ms`: how far back result reviews
  exist. 0 means none are recorded, so do not count them.

## Steps

1. **Read the limits.** Run `settings.get` for `global.supervisor_limits` and
   for `global.swarm`, whose `limits` hold `result_review_window_ms`. If
   `repair_project` is not set, file nothing. Ask the owner once with
   `supervisor.owner_escalate`, `decision_id` uuid5 of `repair-project`. The decision is which project receives AQ fix tasks. The
   choices are the AQ projects; recommend aq-server.
2. **Count.** Group the failures seen in the last `repair_failure_window_ms` by
   signature. Keep those with at least `repair_failure_count` occurrences on
   more than one task or operation. Then order them by count, and by the newest
   occurrence on a tie.
3. **Dedupe.** For each signature, run `task.list` with `project_id`
   `repair_project` and `label` `aq-repair:<key>`.
   - **An open task exists** (not finished or cancelled). Add the new occurrences
     with `task.comment.add`, at most `repair_evidence_rows`. If its priority is
     below the highest (300), raise it with `task.reprioritize`. File nothing
     new.
   - **Only finished or cancelled tasks exist.** The fix did not hold, or a
     deploy or rollout did not ship it. Read the newest one first:
     - its result is merged but not deployed: run [deploy.md](deploy.md) or
       [worker-rollout.md](worker-rollout.md), not a new task;
     - otherwise file a new task as below, naming the earlier task in its body.
4. **File.** At most `repair_tasks_per_tick` new tasks per pass. The rest wait
   for the next pass, keeping step 2's order. Run `task.create` in
   `repair_project` with these fields:
   - `operation_id`: uuid5 of `repair:<key>:<n>`, where `n` is one more than the
     number of earlier tasks with the label, so a repeated pass files the task
     once.
   - `priority`: 300.
   - `labels`: `aq-repair:<key>`, `self-healing`.
   - `title`: the component and code in words.
   - `body`:
     - the signature;
     - the count and window;
     - at most `repair_evidence_rows` rows (task, attempt, result or operation
       id, time, the error line);
     - the project the fix belongs to.
   - `acceptance_criteria`: criteria an agent can show in its sandbox
     (aq-server `skills/aq-tasks/SKILL.md`). Never "deployed" or "verified
     live".

   If the fix belongs in another project than `repair_project`, file it there
   with a dependency edge (`task.dependency.cross_project.add`). Request source
   access only for projects in `repair_workspace_projects`.
5. **Tell.** Post one `supervisor.post` notice per pass, listing the tasks
   filed or raised. This is a notice, not a question.

## Verification

- `task.list` for the label shows exactly one open task.
- That task has priority 300.
- Its body or comments carry the newest occurrences.
- After its result is merged, [deploy.md](deploy.md) or
  [worker-rollout.md](worker-rollout.md) ships it.
- The signature then stops: no new occurrence within `repair_failure_window_ms`
  of the deploy or rollout. A new occurrence returns to step 3, which comments on
  the same task or files the next `n`.

## Failure and rollback

- `task.create` refused, or its outcome uncertain: retry with the same
  `operation_id`, which returns the first answer. Never retry with a new id.
- Two open tasks with one label (for example, one filed by hand): keep the
  older one. Cancel the newer one with `task.cancel` and leave a comment naming
  the one kept.
- The fix task itself makes no progress: [no-progress.md](no-progress.md).

## Evidence

For each signature, record in the supervisor notes and in the task:

- the signature key;
- the count and the window;
- the occurrences used, at most `repair_evidence_rows`;
- the `task.list` answer that decided whether to file or comment;
- the task id and its `operation_id`.
