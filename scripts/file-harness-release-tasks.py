#!/usr/bin/env python3
"""Turn a harness-release report into AQ task.create params for the aq-worker project.

Holds and needs no credential and sends nothing: it only prints JSON. An AQ
supervisor checks `task.list` for each dedupe label (open or closed) and runs
`task.create` itself for labels with no existing task.
"""

import argparse
import json
from pathlib import Path
import sys
import uuid

PROJECT_ID = "247ad3c0-d889-5a0c-9f00-7c5e72b157af"  # aq-worker
LABEL_PREFIX = "harness-cli-bump:"
# Stable namespace so a retried task.create reuses its operation_id.
OPERATION_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "aq-platform/aq-platform harness-release-tasks")


def task_params(proposal):
    label = proposal["dedupe_label"]
    expected = f"{LABEL_PREFIX}{proposal['harness']}:{proposal['version']}"
    if label != expected:
        raise ValueError(f"dedupe label {label!r} does not match harness/version ({expected!r})")
    for field in ("title", "body", "worker_revision"):
        if not proposal.get(field):
            raise ValueError(f"proposal {label} lacks {field}")
    checks = proposal.get("acceptance_checks") or []
    if not checks:
        raise ValueError(f"proposal {label} lacks acceptance_checks")
    return {
        "project_id": PROJECT_ID,
        "operation_id": str(uuid.uuid5(OPERATION_NAMESPACE, label)),
        "title": proposal["title"],
        "body": proposal["body"],
        "acceptance_criteria": "\n".join(f"- {item}" for item in checks),
        "labels": [label],
    }


def load(report):
    data = json.loads(Path(report).read_text())
    proposals = data.get("proposals")
    if not isinstance(proposals, list):
        raise ValueError("report has no proposals list (was it produced by schedule-harness-releases.py?)")
    return [task_params(item) for item in proposals]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="harness-releases.json from the workflow artifact")
    args = parser.parse_args(argv)
    try:
        tasks = load(args.report)
    except (OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for params in tasks:
        print(json.dumps(params, indent=2))
    print(f"{len(tasks)} proposal(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
