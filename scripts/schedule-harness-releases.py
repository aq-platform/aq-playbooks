#!/usr/bin/env python3
"""Run the pinned worker checker and emit one ticket proposal per new stable release.

No network access besides the checker's public feeds and no credential: the
report is filed as AQ tasks by a supervisor (scripts/file-harness-release-tasks.py).
"""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

WORKER_REPOSITORY = "aq-platform/aq-worker"

ACCEPTANCE_CHECKS = [
    "Follow the linked `docs/operations/harness-cli-update.md` in full.",
    "Run `cargo test -p aq-harness-catalog --locked --lib`.",
    "Run `cargo test -p aq-worker --locked --no-default-features --test runtime_bundle --test native_cli` "
    "and repeat with `--features provider_records`.",
    "Run `cargo test -p aq-node-service --locked --features provider_records --lib harness_bundles` "
    "and `cargo test -p aq-protocol --locked --lib`.",
    "Run `python3 -B -m unittest discover -s scripts/tests -p test_harness_tools.py -v` "
    "and `python3 -B -m unittest discover -s scripts/tests -p test_package_sandbox.py -v`.",
    "Verify CLI `--version`/`--help`, mapper flags, sandbox packaging and matching "
    "companion helper hashes/sizes; regenerate recipe digests/publications as required.",
    "Vendor the matching harness catalog and sandbox admission into aq-server; "
    "refresh Definitions and run server catalog/routing checks.",
    "Require operator rollout of matching server/worker and immutable sandbox/helper "
    "bundles, fresh worker-launched session verification and retained rollback assets.",
]


# Transient upstream feed errors (HTTP 5xx, 429, 403 rate limit) are retried a
# bounded number of times; everything else fails on the first attempt.
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (10, 30)
MAX_TOTAL_WAIT_SECONDS = 120
HTTP_ERROR = re.compile(r"HTTP Error (\d{3}): ?(.*)")
RETRY_AFTER = re.compile(r"retry-after:\s*(\d+)", re.IGNORECASE)
RATE_LIMIT_RESET = re.compile(r"x-ratelimit-reset:\s*(\d+)", re.IGNORECASE)


def transient(stderr):
    """True when the checker's last reported HTTP error is a transient feed error."""
    matches = HTTP_ERROR.findall(stderr or "")
    if not matches:
        return False
    code, message = int(matches[-1][0]), matches[-1][1]
    return code >= 500 or code == 429 or (code == 403 and "rate limit" in message.lower())


def retry_delay(stderr, retry, remaining):
    """Backoff before retry number `retry`; a server hint is honored only within the bound."""
    delay = BACKOFF_SECONDS[min(retry, len(BACKOFF_SECONDS) - 1)]
    hint = None
    if match := RETRY_AFTER.search(stderr or ""):
        hint = int(match.group(1))
    elif match := RATE_LIMIT_RESET.search(stderr or ""):
        hint = max(0, int(match.group(1)) - int(time.time()))
    if hint is not None and hint <= remaining:
        delay = max(delay, hint)
    return min(delay, remaining)


def run_checker(command):
    """Run the checker, retrying transient feed errors; returns (result, attempts).

    A final CalledProcessError carries the attempt count as `attempts`.
    """
    waited = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return subprocess.run(command, capture_output=True, text=True, check=True), attempt
        except subprocess.CalledProcessError as error:
            error.attempts = attempt
            if attempt == MAX_ATTEMPTS or not transient(error.stderr):
                raise
            delay = retry_delay(error.stderr, attempt - 1, MAX_TOTAL_WAIT_SECONDS - waited)
            print(f"transient feed error (attempt {attempt}/{MAX_ATTEMPTS}); retrying in {delay}s",
                  file=sys.stderr, flush=True)
            time.sleep(delay)
            waited += delay
    raise AssertionError("unreachable")


def proposal(harness, update, revision):
    """Ticket proposal for one new release; the label is the dedupe key."""
    name = harness["name"]
    version = update["cli_version"]
    root = f"https://github.com/{WORKER_REPOSITORY}"
    runbook = f"{root}/blob/{revision}/docs/operations/harness-cli-update.md"
    label = f"harness-cli-bump:{name}:{version}"
    pins = dict(update, bundle=dict(update["bundle"], member=harness["bundle"]["member"]))
    checks = "\n".join(f"- {item}" for item in ACCEPTANCE_CHECKS)
    body = f"""Harness: `{name}`; pinned `{harness['cli_version']}` → stable `{version}`.
Release source: {harness['release_feed']['url']}
Release archive: {pins['bundle']['url']}
Worker revision: {root}/commit/{revision}
Runbook: {runbook}
Dedupe label: `{label}`

Paste these checker-computed fields into the existing harness catalog entry,
preserving platform, version-free IDs and other catalog metadata:

```json
{json.dumps(pins, indent=2)}
```

Required acceptance checks (retain evidence in the bump task):
{checks}

This ticket authorizes review of a proposed bump. Monitoring does not edit pins
or deploy. Keep build output under `/tmp`.
"""
    return {
        "harness": name,
        "version": version,
        "pinned_version": harness["cli_version"],
        "title": f"Bump {name} CLI {harness['cli_version']} to {version}",
        "body": body,
        "acceptance_checks": list(ACCEPTANCE_CHECKS),
        "dedupe_label": label,
        "worker_revision": revision,
    }


def check(worker, revision, report):
    catalog_path = worker / "crates/aq-harness-catalog/harness-catalog.json"
    catalog = json.loads(catalog_path.read_text())
    failed = False
    records = []
    proposals = []
    for harness in catalog["harnesses"]:
        name = harness["name"]
        record = {"harness": name, "pinned": harness["cli_version"], "attempts": 0}
        try:
            # Separate invocations keep a broken feed from hiding other results.
            # Only this temporary projection is passed to the upstream CLI.
            with tempfile.TemporaryDirectory(prefix="harness-release-") as scratch:
                projection = Path(scratch) / "catalog.json"
                projection.write_text(json.dumps(dict(catalog, harnesses=[harness])))
                result, record["attempts"] = run_checker(
                    [sys.executable, "-B", str(worker / "scripts/harness-release-check.py"),
                     "--catalog", str(projection)])
            print(result.stdout, end="", flush=True)
            if not harness.get("release_feed"):
                record.update(status="unavailable", reason="No qualified public stable feed")
            else:
                prefix, _, payload = result.stdout.partition("\n")
                latest = prefix.split(" latest=", 1)[1]
                record["latest"] = latest
                if latest == harness["cli_version"]:
                    record["status"] = "current"
                else:
                    update = json.loads(payload)
                    if update["cli_version"] != latest:
                        raise ValueError("checker version disagrees with pins")
                    for field in ("url", "archive_sha256", "binary_sha256", "installed_size_bytes"):
                        if field not in update["bundle"]:
                            raise ValueError(f"checker omitted {field}")
                    item = proposal(harness, update, revision)
                    proposals.append(item)
                    record.update(status="ticket_proposed", dedupe_label=item["dedupe_label"])
        except (ValueError, KeyError, IndexError, OSError, subprocess.CalledProcessError) as error:
            failed = True
            record.update(status="failed", reason=str(error))
            if isinstance(error, subprocess.CalledProcessError):
                record["checker_stderr"] = error.stderr
                record["attempts"] = getattr(error, "attempts", record["attempts"])
        records.append(record)
        print(json.dumps(record), flush=True)
    report.write_text(json.dumps(
        {"worker_revision": revision, "feeds": records, "proposals": proposals}, indent=2) + "\n")
    # New releases are not failures; only feed/checker failures are.
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    revision = subprocess.check_output(
        ["git", "-C", str(args.worker), "rev-parse", "HEAD"], text=True).strip()
    return check(args.worker.resolve(), revision, args.report)


if __name__ == "__main__":
    sys.exit(main())
