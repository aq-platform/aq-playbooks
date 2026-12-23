# Deploy an aq-server fix

Run by the global supervisor. The host builds, migrates, activates and checks
health, and rolls the deploy back by itself (aq-server
`docs/operations/host-control.md`). This runbook decides when to ask for a
deploy, what blocks it, and what to do with each outcome.

## Trigger

An aq-server commit on `main` carries a fix that AQ needs now. Typical causes:

- the result of a repair task ([repeated-failure.md](repeated-failure.md)) was
  merged, and `result.delivery.merged` names it;
- the owner asked for a deploy.

Deploy only a full 40-hex commit of `main`. A newer commit on `main` includes
older ones, so deploy the newest qualified commit rather than one deploy per
fix.

## Thresholds

- `global.supervisor_limits.server_deploy_enabled`: 1 lets `server.deploy` run.
  At 0, stop. Tell the owner once with `supervisor.post` that a qualified fix is
  waiting. Turning it on is the owner's opt-in; never ask for it as a question.
- `global.supervisor_limits.server_control_cooldown_ms`: the least time between
  two `server.restart` or `server.deploy` requests. A refusal with
  `cooling_down` gives `retry_after_ms`. Wait that long and do not count the
  refusal as a failure.
- `global.supervisor_limits.server_control_timeout_ms` and
  `global.supervisor_limits.server_control_health_timeout_ms`: how long the host
  has for the whole operation and for the health check. Wait that long before
  reading an operation as stuck. A longer wait is the host's `timed_out`, not
  yours to call.
- `global.supervisor_limits.digest_interval_ms`: re-read `server.status` on each
  digest wake while an operation is open. Do not poll faster.

## Steps

1. **Read the switches.** Run `settings.get` with key
   `global.supervisor_limits`. If `server_deploy_enabled` is 0, follow
   *Thresholds* and stop.
2. **One operation at a time.** Read `server.status`. If `control.open_operation`
   is not null, a restart or deploy is in flight: do nothing this pass. Also do
   nothing if a worker rollout is open (`worker.rollout.show` of the newest
   rollout operation reports `canary`, `verifying`, `fleet` or `rolling_back`).
   Never call `server.restart` while a deploy is open, nor to "help" a deploy
   along.
3. **Gate on release checks.** Run `server.release_checks` for the commit.
   Deploy only when `state` is `qualified` and `ready_to_deploy` is true. For
   each blocker in `not_ready`:
   - `checks_pending`: wait for the next digest wake and read again.
   - `checks_failed`, `checks_cancelled`, `checks_superseded`: do not deploy
     this commit. If a newer commit of `main` exists, start again with it.
     Otherwise the failing run is a failure signature: hand it to
     [repeated-failure.md](repeated-failure.md).
   - `operation_in_progress`: as step 2.
   - `already_deployed`: nothing to do. Record it and go to *Verification*.
   - `last_deploy_of_commit_failed`: never deploy the same commit twice. Wait
     for a newer commit that carries a fix.
   - `deploy_disabled`: as step 1.
4. **Deploy.** Run `server.deploy` with:
   - `commit`;
   - `operation_id`: uuid5 of `deploy:<commit>`;
   - `reason`: the tasks or results it ships, and the release check run ids.

   A 202 answer names the operation. Each refusal has its own response:
   - `in_progress`: step 2.
   - `cooling_down`: *Thresholds*.
   - `not_on_main`, `invalid_commit`: read the commit again.
   - `disabled`: step 1.
   - `not_configured`, `fetch_failed`, `host_unavailable`: these are host faults.
     Go to *Failure and rollback*.
5. **Watch.** On each digest wake read `server.status` (or `server.deployment`,
   which carries the same state and progress without the reason or detail). Wait
   until the operation's `state` is terminal. `progress` shows the phase:
   `build`, `migrate`, `activate`, `health`, and `rollback` after a failure.

## Verification

A deploy is done only when all of these hold:

- the operation's `state` is `succeeded`;
- `server.status` shows `deployed_commit` and `source_revision` equal to the
  commit;
- `control.boot_id` differs from the boot before the deploy;
- `server.release_checks` for the commit reports `already_deployed`.

Then post the outcome with `supervisor.post`. Comment it on each task the deploy
ships with `task.comment.add`: the operation id, the commit and the new boot id.

## Failure and rollback

The host rolls back by itself. Never retry the same commit as a diagnostic.

- `rolled_back` (`health_check_failed` or `activation_failed`): the previous
  build runs again. File the failure through
  [repeated-failure.md](repeated-failure.md) with signature
  `deploy:<error>:<first failing phase>`, and wait for a fix commit.
- `failed` with `build_failed` or `migration_failed`: nothing changed. Treat it
  like `rolled_back`.
- `failed` with `rollback_failed`: neither build passed readiness. The host
  needs the owner. Run `supervisor.owner_escalate` at once. The decision is the
  host repair. Choices: restore the previous build by hand, or hold all deploys.
  Recommend restoring the previous build.
- `timed_out` (`host_timeout`), or the host faults from step 4: the host is
  down or misconfigured. Run `supervisor.owner_escalate` with the operation id
  and `control.last_operation`'s detail. Start no further deploy or restart until
  the owner answers.
- A record that `server.status` corrects to `succeeded` after a `failed`,
  `rolled_back` or `timed_out` outcome means two deployers are active on the
  host (host-control.md). Tell the owner with `supervisor.post`. That is a host
  setting, not a supervisor action.

## Evidence

Record these in the deploy pass's comment and in the supervisor notes:

- the commit;
- the `server.release_checks` answer (`state`, run ids, `ready_to_deploy`);
- the `server.deploy` operation id;
- the terminal `state`, typed error and `progress`;
- the `deployed_commit` and `boot_id` before and after.
