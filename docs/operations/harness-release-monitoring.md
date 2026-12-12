# Harness release monitoring

`.github/workflows/harness-releases.yml` runs daily at 08:17 UTC and on manual
dispatch. It checks out aq-worker at `3f06b424743bb89838a676092e48511c69634862`,
which includes `scripts/harness-release-check.py` and the qualified release feeds.
Updating this revision is an explicit reviewed change; no moving worker branch is
executed. The catalog in that checkout defines the baseline and public feeds:
Codex GitHub releases, Claude Code and OpenCode platform npm packages. Antigravity
has no qualified public feed and always appears as unavailable until one is
qualified in the worker catalog and the checkout pin is updated.

Configure the repository Actions secret `HARNESS_RELEASE_ISSUES_TOKEN` with a
fine-grained GitHub token scoped to **aq-platform/aq-worker**, Issues read/write
and metadata read. The default Actions token cannot create issues across
repositories. The workflow itself has only Contents read permission. No secret
is needed for offline tests. Missing authorization fails the job; it must never
be interpreted as evidence that pins are current.

The wrapper invokes the worker checker once per catalog harness with a temporary
single-entry catalog and **without `--write`**. Downloads and scratch files stay
in temporary storage. Upstream stdout supplies the version and computed archive
and executable pins; the archive member comes from the same catalog entry.
The checker rejects GitHub prereleases/drafts and selects the npm `latest`
stable tag. Failures are isolated per feed. The job summary retains each feed's
status (`current`, `ticket_created`, `ticket_exists`, `unavailable`, `failed`),
worker revision and ticket URLs. A failed feed or issue operation makes the job
fail. Unavailable means no stable feed qualified, never up to date. Inspect failed
scheduled runs and the summary when operating this monitor.

Bump tasks are GitHub issue tickets in aq-worker. Their body carries a stable
`harness-cli-bump:<harness>:<version>` marker, complete pasteable pins, release
source, worker revision and revision-pinned
[`docs/operations/harness-cli-update.md`](https://github.com/aq-platform/aq-worker/blob/3f06b424743bb89838a676092e48511c69634862/docs/operations/harness-cli-update.md).
All issue pages and states (including closed tickets) are checked before
creation. Actions concurrency serializes scheduled and manual invocations.
Run this workflow as the single ticket producer; preserve markers when editing
issues. A request with an uncertain creation outcome fails; the next run reads
issues again before creating anything. There is no automatic create retry.

The ticket requires worker catalog/runtime/native CLI/protocol tests in both
feature modes, sandbox and companion helper verification, aq-server vendoring
and catalog/routing checks, and the operator rollout/rollback procedure. The
monitor neither updates catalog pins nor deploys. As worker pins change, advance
the scheduled checkout revision so the baseline reflects qualified releases.

Run focused offline checks:

```sh
python3 -B -m unittest discover -s scripts/tests -p test_harness_releases.py -v
```

The checker fixture is a byte-for-byte snapshot of the upstream checker at the
scheduled revision; the listing fixture is reduced from that revision's
`scripts/tests/fixtures/harness-releases.json`. Tests replace only download URLs
with temporary local tarballs, execute the real checker CLI, verify stable
selection and pin hashes/size/member, repeated-run deduplication, pagination,
current versions, and visible feed/ticket failures. When advancing the worker
revision, refresh these fixtures from that revision and rerun the tests.
