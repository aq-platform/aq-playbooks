# Self-healing: supervisors ship and roll AQ's own fixes

These runbooks are the policy half of aq-server task
`add07564-d864-4d06-b8ab-bf8dd8e79625` (AQ self-healing, aq-server pull request
#1039, branch `aq/add07564-d864-4d06-b8ab-bf8dd8e79625`). They were written
under aq-playbooks task `539fa4f2-2ec5-46f1-a922-5c57620f1fef`. AQ's database
holds the state: operations, holds, result reviews, Settings. These pages hold
the policy: when a supervisor acts, which command it uses, how it verifies the
outcome and where it stops.

| Runbook | Flow |
| --- | --- |
| [deploy.md](deploy.md) | Deploy an aq-server commit: release checks gate it, and nothing restarts while a deploy is open |
| [worker-rollout.md](worker-rollout.md) | Roll a worker revision to one canary, then the fleet, with verification and automatic rollback |
| [repeated-failure.md](repeated-failure.md) | Turn one failure signature that keeps coming back into a single top-priority fix task |
| [exhausted-slot.md](exhausted-slot.md) | Archive the attempt behind an exhausted worker slot and free the slot |
| [no-progress.md](no-progress.md) | Escalate a hold that makes no progress, with its root cause |

## Who runs them

The **global supervisor** runs every step that names an `owner_only` command
(`server.*`, `worker.*`, `attempt.abandon`, `settings.get`). It reaches them
through its owner bridge. A **project supervisor** runs the steps scoped to its
own project and hands the rest up with `supervisor.escalate`. The owner is asked
only for a choice that widens scope, crosses projects or cannot be undone
(self-repair rule 6 in aq-server `docs/operations/self-repair-policy.md`).
"Retry", "CI failed", "conflict" and "no changes" are never owner questions.

## Rules shared by every runbook

- **Thresholds are Settings.** Read them with `settings.get` at the start of each
  pass. Never copy a number into a document, a note or a task. A runbook's
  *Thresholds* section names each key it uses.
  - The `global.supervisor_limits.repair_*` keys,
    `global.supervisor_limits.digest_dependency_wait_ms` and
    `global.swarm.limits.result_review_window_ms` come from add07564.
  - `global.supervisor_limits.server_*` and
    `global.supervisor_limits.digest_interval_ms` are on aq-server main.
- **Retries are safe.** Every mutation carries an `operation_id`. Derive it from
  what the step is about, so a repeated pass sends the same request and gets the
  first answer back:

  ```sh
  python3 -c 'import sys, uuid; print(uuid.uuid5(uuid.NAMESPACE_URL, "aq-self-healing:" + sys.argv[1]))' "deploy:<commit>"
  ```

- **One control operation at a time.** No `server.restart` or `server.deploy`
  starts while `server.status` shows an `open_operation`. No server control
  starts while a worker rollout is in `canary`, `verifying`, `fleet` or
  `rolling_back`. The host refuses a second server operation with
  `in_progress` either way. The rollout rule has no server guard, so the
  supervisor enforces it.
- **Every pass leaves evidence.** Record the operation id, the command
  answers that decided the step, and the task or result ids. Put it in a
  comment on the task the pass serves (`task.comment.add`) and in the
  supervisor's notes. A step whose evidence is missing did not happen.
- **Notices are not questions.** Tell the owner what happened with
  `supervisor.post`. Use `supervisor.owner_escalate` only for a real decision,
  with choices and a recommendation. Its `decision_id` comes from the
  `operation_id` rule above, so a repeated pass does not prompt twice.

## Where each command comes from

[`inventory.json`](inventory.json) lists every command and Settings key these
runbooks name, with its source:

- **aq-server main:** revision `c21d9e68e338033d69dc532e4b8d1eadf86c57f4`.
- **add07564:** the inventory in task comment
  `de5c4b88-f508-4602-8e6a-07b98d10eeb4`.

`scripts/tests/test_self_healing_runbooks.py` fails when a runbook names a
command or key that is not in the inventory. It also fails when a *Thresholds*
bullet names no Settings key. With `AQ_SERVER_CHECKOUT` set to an aq-server
checkout, it also checks that every name the inventory attributes to main exists
there:

```sh
python3 -B -m unittest discover -s scripts/tests -p test_self_healing_runbooks.py -v
AQ_SERVER_CHECKOUT=/path/to/aq-server python3 -B -m unittest discover -s scripts/tests -p test_self_healing_runbooks.py -v
```

## What a sealed playbook cannot do yet

None of these flows is a sealed playbook. The commands that act are
`server.deploy`, `server.release_checks`, `worker.rollout.start`,
`worker.rollout.show`, `worker.slot.recover`, `worker.slot.release`,
`attempt.abandon` and `supervisor.owner_escalate`. They are supervisor and owner
commands, not host-catalog commands: neither aq-server main nor add07564 lets a
playbook call them.

Host catalog 2.14.0 is the newest catalog in this repository. None of its events
or reads carries:

- a failure signature;
- a held slot;
- a node's revision;
- the state of a deploy or rollout.

add07564 adds no host-catalog command, event or catalog version. Its only
playbook-host change is to record result reviews from `judgment.assess`
(`labels.criteria` met or not_met against `delivery_result_id`) and from
`task.delivery.hold` with reason `partial_result` or `criteria_not_met`. For that
reason this repository publishes no catalog 2.15.0 for it.

Automating these flows as sealed playbooks needs new host-catalog commands and
events for:

- server deploy and release checks;
- worker rollout start and readback;
- slot recovery;
- attempt archive;
- owner escalation;
- a failure-signature or no-progress signal.

The global supervisor files that as a follow-up. Until it lands, these runbooks
are the policy, and the supervisor documents (`global.documents.global_supervisor`,
`global.documents.project_supervisor`) should point at them.

## Assumptions

Comment de5c4b88 lists some names but not their exact meaning. These runbooks
read them as follows. Correct the runbook if add07564's implementation differs.

- **`repair_failure_count` and `repair_failure_window_ms`:** the number of
  occurrences of one signature, and the time window they must fall in, before a
  fix task is filed.
- **`repair_tasks_per_tick`:** the most new fix tasks one supervisor pass files.
- **`repair_evidence_rows`:** the most evidence rows one fix task or comment
  carries.
- **`repair_no_progress_ms`:** how long a hold may go without progress before it
  is escalated.
- **`digest_dependency_wait_ms`:** how long a dependency wait is normal before
  the digest reports it.
- **`repair_project`:** the project fix tasks are filed in.
- **`repair_workspace_projects`:** the projects whose sources a fix task may be
  given access to.
- **`result_review_window_ms`:** how long result reviews are kept. 0 means none
  are kept.
- **`worker.slot.recover`'s `archive_id`:** these runbooks do not choose this
  value themselves. Take it from the command's own help
  (`aq worker slot recover --help`) or from the held-slot diagnosis.
