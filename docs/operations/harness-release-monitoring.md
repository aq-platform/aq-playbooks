# Harness release monitoring

`.github/workflows/harness-releases.yml` runs daily at 08:17 UTC and on manual
dispatch. It checks out aq-worker at `3f06b424743bb89838a676092e48511c69634862`,
which includes `scripts/harness-release-check.py` and the qualified release feeds.
Updating this revision is an explicit reviewed change; no moving worker branch is
executed. The catalog in that checkout defines the baseline and public feeds:
Codex GitHub releases, Claude Code and OpenCode platform npm packages. Antigravity
has no qualified public feed and always appears as unavailable until one is
qualified in the worker catalog and the checkout pin is updated.

The job needs only `contents: read`. It uses no secret and calls no GitHub Issues
API; the former `HARNESS_RELEASE_ISSUES_TOKEN` secret is no longer used and can
be deleted from the repository Actions secrets. Bump requests are AQ tickets in
the aq-worker project, filed by an AQ supervisor from the job's report.

## Flow

1. `scripts/schedule-harness-releases.py` invokes the worker checker once per
   catalog harness with a temporary single-entry catalog and **without
   `--write`**. Downloads and scratch files stay in temporary storage. Upstream
   stdout supplies the version and computed archive and executable pins; the
   archive member comes from the same catalog entry. The checker rejects GitHub
   prereleases/drafts and selects the npm `latest` stable tag. Failures are
   isolated per feed.
2. For each harness with a new stable release the script adds a **ticket
   proposal** to the JSON report and marks the feed `ticket_proposed`. A proposal
   has `title`, `body` (release source, archive, complete pasteable pins, runbook),
   `acceptance_checks`, `dedupe_label` (`harness-cli-bump:<harness>:<version>`)
   and `worker_revision`.
3. The report is written to the job summary and uploaded as the workflow
   artifact `harness-release-proposals` (`harness-releases.json`).

Feed statuses: `current`, `ticket_proposed`, `unavailable` (no stable feed
qualified, never up to date) and `failed`. A new release is not a failure: the job
exits 0 when all feeds are healthy, however many proposals it produced. Only a
feed or checker failure (`failed`) makes the job exit nonzero. A proposal is
repeated by every run until the worker pin is bumped, so the supervisor dedupes.

## Supervisor filing procedure

Run after a workflow run that proposed tickets (or when a run's summary shows
`ticket_proposed`):

1. Download the `harness-release-proposals` artifact from the run.
2. Read the current aq-worker project revision (the project's `revision` from
   the AQ project read); it is passed as `expected_project_revision`.
3. Print the AQ params (offline, no credential, nothing is sent), replacing
   `<REVISION>` with that decimal revision string:

   ```sh
   python3 -B scripts/file-harness-release-tasks.py harness-releases.json --project-revision <REVISION>
   ```

   `--project-revision` is required and must match `^[1-9][0-9]{0,18}$`;
   otherwise the script exits nonzero. Add `--draft` to emit `task_state`
   `"draft"` instead of the default `"active"`.

   For each proposal this prints one `task.create` params object for the
   aq-worker project (`project_id` `247ad3c0-d889-5a0c-9f00-7c5e72b157af`) with
   `title`, `body`, `acceptance_criteria`, `labels: ["harness-cli-bump:NAME:VERSION"]`,
   `task_state`, `expected_project_revision` and a stable `operation_id` derived
   from the label. Only fields of the `task.create` schema are emitted.
4. **Dedupe rule:** for each object run `task.list` in the aq-worker project
   filtered by its label. If any task carries that label, open **or closed**
   (finished or cancelled), do not file another: completing a bump does not
   permit a second task while the scheduled checkout still has the old pin. Only
   when no task has the label, run `task.create` with the printed params.
5. If `task.create` is refused or its outcome is uncertain, retry with the same
   `operation_id`; never with a new one. If it is refused for a stale
   project revision, re-read the revision (step 2), rerun the script (step 3) and
   repeat the dedupe check (step 4). Preserve the label when editing tasks.

The filing script exits 1 with an error on a report that is malformed or has a
proposal whose label disagrees with its harness/version.

## What a bump task requires

The ticket requires worker catalog/runtime/native CLI/protocol tests in both
feature modes, sandbox and companion helper verification, aq-server vendoring
and catalog/routing checks, and the operator rollout/rollback procedure, with the
revision-pinned
[`docs/operations/harness-cli-update.md`](https://github.com/aq-platform/aq-worker/blob/3f06b424743bb89838a676092e48511c69634862/docs/operations/harness-cli-update.md).
The monitor neither updates catalog pins nor deploys. As worker pins change,
advance the scheduled checkout revision so the baseline reflects qualified
releases.

Inspect failed scheduled runs and the summary when operating this monitor.

## Offline checks

```sh
python3 -B -m unittest discover -s scripts/tests -p test_harness_releases.py -v
```

The checker fixture is a byte-for-byte snapshot of the upstream checker at the
scheduled revision; the listing fixture is reduced from that revision's
`scripts/tests/fixtures/harness-releases.json`. Tests replace only download URLs
with temporary local tarballs, execute the real checker CLI, verify stable
selection and pin hashes/size/member, proposal contents, current versions, feed
failures, and the filing script's output. No test uses the network. When
advancing the worker revision, refresh these fixtures from that revision and
rerun the tests.
