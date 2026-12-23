#!/usr/bin/env python3
"""Turn a harness-release report into AQ task.create params for the aq-worker project.

Holds and needs no credential and sends nothing: it only prints JSON. An AQ
supervisor checks `task.list` for each dedupe label (open or closed) and runs
`task.create` itself for labels with no existing task.
"""

import argparse
import json
from pathlib import Path
import re
import sys
import uuid

PROJECT_ID = "247ad3c0-d889-5a0c-9f00-7c5e72b157af"  # aq-worker
LABEL_PREFIX = "harness-cli-bump:"
# Stable namespace so a retried task.create reuses its operation_id.
OPERATION_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "aq-platform/aq-platform harness-release-tasks")


REVISION_PATTERN = re.compile(r"^[1-9][0-9]{0,18}$")
TASK_STATES = ("active", "draft")


def revision_arg(value):
    if not REVISION_PATTERN.fullmatch(value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a decimal revision string (^[1-9][0-9]{{0,18}}$)")
    return value


def task_params(proposal, project_revision, task_state="active"):
    if not isinstance(project_revision, str) or not REVISION_PATTERN.fullmatch(project_revision):
        raise ValueError(f"invalid project revision {project_revision!r}")
    if task_state not in TASK_STATES:
        raise ValueError(f"invalid task_state {task_state!r}")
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
        "task_state": task_state,
        "expected_project_revision": project_revision,
    }


def load(report, project_revision, task_state="active"):
    data = json.loads(Path(report).read_text())
    proposals = data.get("proposals")
    if not isinstance(proposals, list):
        raise ValueError("report has no proposals list (was it produced by schedule-harness-releases.py?)")
    return [task_params(item, project_revision, task_state) for item in proposals]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="harness-releases.json from the workflow artifact")
    parser.add_argument("--project-revision", required=True, type=revision_arg,
                        help="current aq-worker project revision (decimal string), sent as expected_project_revision")
    parser.add_argument("--draft", action="store_true", help='emit task_state "draft" instead of "active"')
    args = parser.parse_args(argv)
    try:
        tasks = load(args.report, args.project_revision, "draft" if args.draft else "active")
    except (OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for params in tasks:
        print(json.dumps(params, indent=2))
    print(f"{len(tasks)} proposal(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
