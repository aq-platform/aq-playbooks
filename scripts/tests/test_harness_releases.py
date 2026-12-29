import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import tarfile
import os
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SPEC = importlib.util.spec_from_file_location("monitor", SCRIPTS / "schedule-harness-releases.py")
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)
FILING = importlib.util.spec_from_file_location("filing", SCRIPTS / "file-harness-release-tasks.py")
filing = importlib.util.module_from_spec(FILING)
FILING.loader.exec_module(filing)
REVISION = "3f06b424743bb89838a676092e48511c69634862"


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.worker = Path(self.scratch.name)
        (self.worker / "scripts").mkdir()
        shutil.copyfile(FIXTURES / "harness-release-check.py",
                        self.worker / "scripts/harness-release-check.py")
        self.catalog_path = self.worker / "crates/aq-harness-catalog/harness-catalog.json"
        self.catalog_path.parent.mkdir(parents=True)
        self.report = self.worker / "report.json"
        listings = json.loads((FIXTURES / "harness-releases.json").read_text())
        self.harnesses = []
        self.expected = {}
        for name in ("codex", "claude", "opencode"):
            member = f"package/bin/{name}"
            archive = self.worker / f"{name}.tgz"
            binary = f"recorded test executable: {name}\n".encode()
            with tarfile.open(archive, "w:gz") as tar:
                info = tarfile.TarInfo(member)
                info.size = len(binary)
                tar.addfile(info, io.BytesIO(binary))
            self.expected[name] = dict(
                url=archive.as_uri(), member=member,
                archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                binary_sha256=hashlib.sha256(binary).hexdigest(),
                installed_size_bytes=len(binary),
            )
            listing = listings[name]
            feed = {"kind": "npm"}
            if name == "codex":
                feed = dict(kind="github", tag_prefix="rust-v", asset="codex-x86_64-unknown-linux-musl.tar.gz")
                # The snapshot includes a newer alpha; also reject numeric drafts
                # and releases without the platform asset, and sort numerically.
                listing += [dict(tag_name="rust-v0.99.9", assets=listing[0]["assets"]),
                            dict(tag_name="rust-v99.0.0", draft=True, assets=listing[0]["assets"]),
                            dict(tag_name="rust-v98.0.0", assets=[])]
                for release in listing:
                    for asset in release.get("assets", []):
                        asset["browser_download_url"] = archive.as_uri()
            else:
                version = listing["dist-tags"]["latest"]
                listing["versions"][version]["dist"]["tarball"] = archive.as_uri()
                listing["dist-tags"]["next"] = "99.0.0-beta.1"
                listing["versions"]["99.0.0-beta.1"] = {"dist": {"tarball": "file:///must-not-download"}}
            source = self.worker / f"{name}-listing.json"
            source.write_text(json.dumps(listing))
            feed["url"] = source.as_uri()
            self.harnesses.append(dict(name=name, cli_version="0.0.1", bundle={"member": member}, release_feed=feed))
        self.harnesses.append(dict(name="antigravity", cli_version="1.5.25", bundle={"member": "antigravity"}))
        self.save_catalog()

    def save_catalog(self):
        self.catalog_path.write_text(json.dumps({"harnesses": self.harnesses}))

    def run_check(self):
        with contextlib.redirect_stdout(io.StringIO()):
            result = monitor.check(self.worker, REVISION, self.report)
        self.proposals = json.loads(self.report.read_text())["proposals"]
        return result, json.loads(self.report.read_text())["feeds"]

    def test_recorded_stable_selection_complete_pins_and_repeat_deduplication(self):
        before = self.catalog_path.read_bytes()
        actual_run = monitor.subprocess.run
        with patch.object(monitor.subprocess, "run", wraps=actual_run) as invoked:
            result, feeds = self.run_check()
        self.assertEqual(result, 0)
        self.assertEqual(len(invoked.call_args_list), 4)
        for call in invoked.call_args_list:
            self.assertNotIn("--write", call.args[0])
            self.assertIn("--catalog", call.args[0])
        self.assertEqual([feed.get("latest") for feed in feeds], ["0.177.3", "2.1.346", "1.19.6", None])
        self.assertEqual(feeds[-1]["status"], "unavailable")
        self.assertEqual([feed["status"] for feed in feeds[:3]], ["ticket_proposed"] * 3)
        self.assertEqual(len(self.proposals), 3)
        for proposal, harness in zip(self.proposals, self.harnesses):
            title, body = proposal["title"], proposal["body"]
            self.assertEqual(proposal["dedupe_label"], f"harness-cli-bump:{harness['name']}:{proposal['version']}")
            self.assertEqual(proposal["worker_revision"], REVISION)
            self.assertTrue(proposal["acceptance_checks"])
            pins = json.loads(body.split("```json\n")[1].split("\n```")[0])
            self.assertEqual(pins["bundle"], self.expected[harness["name"]])
            self.assertIn("0.0.1", title)
            for required in (harness["release_feed"]["url"], REVISION,
                             "docs/operations/harness-cli-update.md", "runtime_bundle", "native_cli",
                             "provider_records", "harness_bundles", "test_harness_tools.py",
                             "test_package_sandbox.py", "companion helper", "aq-server", "operator rollout"):
                self.assertIn(required, body)
        result, feeds = self.run_check()
        self.assertEqual(result, 0)
        self.assertEqual(len(self.proposals), 3)
        self.assertEqual(self.catalog_path.read_bytes(), before)

    def test_feed_failure_does_not_hide_other_feeds(self):
        self.harnesses[0]["release_feed"]["url"] = "file:///missing-recorded-feed"
        self.save_catalog()
        result, feeds = self.run_check()
        self.assertEqual(result, 1)
        self.assertEqual([feed["status"] for feed in feeds], ["failed", "ticket_proposed", "ticket_proposed", "unavailable"])
        self.assertIn("checker_stderr", feeds[0])

    def run_with_codex_errors(self, errors):
        """Fail the codex checker invocation with `errors` (stderr texts) before delegating."""
        actual_run = monitor.subprocess.run
        remaining = list(errors)
        calls = []

        def stub(command, **kwargs):
            catalog = json.loads(Path(command[command.index("--catalog") + 1]).read_text())
            name = catalog["harnesses"][0]["name"]
            calls.append(name)
            if name == "codex" and remaining:
                raise monitor.subprocess.CalledProcessError(1, command, "", remaining.pop(0))
            return actual_run(command, **kwargs)

        with patch.object(monitor.subprocess, "run", side_effect=stub), \
                patch.object(monitor.time, "sleep") as sleep, \
                contextlib.redirect_stderr(io.StringIO()):
            result, feeds = self.run_check()
        return result, feeds, calls, [call.args[0] for call in sleep.call_args_list]

    def test_transient_feed_error_then_success_is_reported_normally(self):
        result, feeds, calls, sleeps = self.run_with_codex_errors([
            "urllib.error.HTTPError: HTTP Error 504: Gateway Timeout\n",
            "urllib.error.HTTPError: HTTP Error 403: rate limit exceeded\n",
        ])
        self.assertEqual(result, 0)
        self.assertEqual(calls.count("codex"), 3)
        self.assertEqual(feeds[0]["status"], "ticket_proposed")
        self.assertEqual(feeds[0]["attempts"], 3)
        self.assertEqual([feed["attempts"] for feed in feeds[1:]], [1, 1, 1])
        self.assertEqual(len(self.proposals), 3)
        self.assertEqual(len(sleeps), 2)
        self.assertLessEqual(sum(sleeps), monitor.MAX_TOTAL_WAIT_SECONDS)

    def test_transient_feed_error_on_every_attempt_still_fails(self):
        result, feeds, calls, sleeps = self.run_with_codex_errors(
            ["urllib.error.HTTPError: HTTP Error 502: Bad Gateway\n"] * 5)
        self.assertEqual(result, 1)
        self.assertEqual(calls.count("codex"), monitor.MAX_ATTEMPTS)
        self.assertEqual((feeds[0]["status"], feeds[0]["attempts"]), ("failed", 3))
        self.assertIn("HTTP Error 502", feeds[0]["checker_stderr"])
        self.assertIn("reason", feeds[0])
        self.assertEqual(len(sleeps), 2)
        self.assertLessEqual(sum(sleeps), monitor.MAX_TOTAL_WAIT_SECONDS)
        self.assertEqual([feed["status"] for feed in feeds[1:]], ["ticket_proposed", "ticket_proposed", "unavailable"])

    def test_non_transient_feed_error_is_not_retried(self):
        for stderr in ("urllib.error.HTTPError: HTTP Error 404: Not Found\n",
                       "urllib.error.HTTPError: HTTP Error 403: Forbidden\n",
                       "ValueError: release feed has no stable platform asset\n"):
            result, feeds, calls, sleeps = self.run_with_codex_errors([stderr])
            self.assertEqual(result, 1, stderr)
            self.assertEqual(calls.count("codex"), 1, stderr)
            self.assertEqual((feeds[0]["status"], feeds[0]["attempts"]), ("failed", 1))
            self.assertEqual(sleeps, [])

    def test_retry_hint_is_honored_only_within_bound(self):
        self.assertEqual(monitor.retry_delay("Retry-After: 50", 0, 120), 50)
        self.assertEqual(monitor.retry_delay("Retry-After: 3600", 0, 120), monitor.BACKOFF_SECONDS[0])
        self.assertEqual(monitor.retry_delay("", 1, 5), 5)
        self.assertTrue(monitor.transient("HTTP Error 429: Too Many Requests"))
        self.assertFalse(monitor.transient("HTTP Error 403: Forbidden"))

    def test_current_version_does_not_create_ticket(self):
        self.harnesses[0]["cli_version"] = "0.177.3"
        self.save_catalog()
        result, feeds = self.run_check()
        self.assertEqual(result, 0)
        self.assertEqual(feeds[0]["status"], "current")
        self.assertEqual(len(self.proposals), 2)

    def test_npm_prerelease_latest_is_failed_not_current(self):
        source = self.worker / "claude-listing.json"
        listing = json.loads(source.read_text())
        listing["dist-tags"]["latest"] = "99.0.0-beta.1"
        source.write_text(json.dumps(listing))
        result, feeds = self.run_check()
        self.assertEqual(result, 1)
        self.assertEqual(feeds[1]["status"], "failed")
        self.assertEqual(len(self.proposals), 2)

    def test_archive_failure_does_not_file_incomplete_pins(self):
        (self.worker / "codex.tgz").write_bytes(b"invalid archive")
        result, feeds = self.run_check()
        self.assertEqual(result, 1)
        self.assertEqual(feeds[0]["status"], "failed")
        self.assertEqual(len(self.proposals), 2)

    def test_schedule_pins_worker_and_publishes_status(self):
        workflow = (SCRIPTS.parent / ".github/workflows/harness-releases.yml").read_text()
        self.assertIn("cron: '17 8 * * *'", workflow)
        self.assertIn(f"ref: {REVISION}", workflow)
        self.assertIn("schedule-harness-releases.py --worker worker", workflow)
        self.assertIn("if: always()", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("name: harness-release-proposals", workflow)
        self.assertIn("contents: read", workflow)
        self.assertNotIn("HARNESS_RELEASE_ISSUES_TOKEN", workflow)
        self.assertNotIn("GH_TOKEN", workflow)
        self.assertNotIn("issues:", workflow)

    def test_scripts_have_no_github_issues_api_or_secret(self):
        for name in ("schedule-harness-releases.py", "file-harness-release-tasks.py"):
            text = (SCRIPTS / name).read_text()
            for forbidden in ("HARNESS_RELEASE_ISSUES_TOKEN", "api.github.com", "urllib", "GH_TOKEN", "Bearer"):
                self.assertNotIn(forbidden, text, name)

    def test_main_needs_no_credential_and_exits_zero_for_new_releases(self):
        argv = ["schedule-harness-releases.py", "--worker", str(self.worker), "--report", str(self.report)]
        with patch.object(monitor.sys, "argv", argv), \
                patch.object(monitor.subprocess, "check_output", return_value=REVISION + "\n"), \
                contextlib.redirect_stdout(io.StringIO()):
            result = monitor.main()
        self.assertEqual(result, 0)
        self.assertEqual(len(json.loads(self.report.read_text())["proposals"]), 3)


class FilingTests(unittest.TestCase):
    def proposal(self, name="codex", version="1.2.3"):
        return {"harness": name, "version": version, "title": f"Bump {name}", "body": "body text",
                "acceptance_checks": ["check one", "check two"], "worker_revision": REVISION,
                "dedupe_label": f"harness-cli-bump:{name}:{version}"}

    def write(self, data):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "report.json"
        path.write_text(json.dumps(data))
        return path

    def test_params_are_task_create_ready_with_dedupe_label(self):
        params = filing.task_params(self.proposal(), "7")
        self.assertEqual(params["project_id"], "247ad3c0-d889-5a0c-9f00-7c5e72b157af")
        self.assertEqual(params["labels"], ["harness-cli-bump:codex:1.2.3"])
        self.assertEqual(params["title"], "Bump codex")
        self.assertEqual(params["acceptance_criteria"], "- check one\n- check two")
        self.assertEqual(params["operation_id"], filing.task_params(self.proposal(), "7")["operation_id"])
        self.assertNotEqual(params["operation_id"], filing.task_params(self.proposal(version="1.2.4"), "7")["operation_id"])
        json.dumps(params)

    def test_schema_fields_state_and_revision(self):
        allowed = {"project_id", "operation_id", "title", "body", "acceptance_criteria", "labels",
                   "task_state", "expected_project_revision", "story_points", "intelligence_hint", "priority"}
        required = {"expected_project_revision", "title", "body", "acceptance_criteria", "labels", "task_state"}
        params = filing.task_params(self.proposal(), "123456789")
        self.assertEqual(params["task_state"], "active")
        self.assertEqual(params["expected_project_revision"], "123456789")
        self.assertTrue(required <= set(params) <= allowed)
        self.assertEqual(filing.task_params(self.proposal(), "7", "draft")["task_state"], "draft")

    def test_draft_flag_and_revision_argument(self):
        path = self.write({"proposals": [self.proposal()]})
        for extra, state in (([], "active"), (["--draft"], "draft")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(filing.main([str(path), "--project-revision", "42"] + extra), 0)
            obj = json.loads(out.getvalue())
            self.assertEqual((obj["task_state"], obj["expected_project_revision"]), (state, "42"))

    def test_missing_or_invalid_revision_exits_nonzero(self):
        path = str(self.write({"proposals": [self.proposal()]}))
        for argv in ([path], [path, "--project-revision", "0"], [path, "--project-revision", "07"],
                     [path, "--project-revision", "-1"], [path, "--project-revision", "abc"],
                     [path, "--project-revision", "1" * 20], [path, "--project-revision", ""]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                try:
                    code = filing.main(argv)
                except SystemExit as error:
                    code = error.code
            self.assertNotEqual(code, 0, argv)
            self.assertEqual(out.getvalue(), "")
        with self.assertRaises(ValueError):
            filing.task_params(self.proposal(), 7)

    def test_main_prints_one_object_per_proposal(self):
        path = self.write({"proposals": [self.proposal(), self.proposal("claude", "2.0.0")]})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(filing.main([str(path), "--project-revision", "7"]), 0)
        decoder, text, found = json.JSONDecoder(), out.getvalue(), []
        while text.strip():
            obj, end = decoder.raw_decode(text.lstrip())
            found.append(obj)
            text = text.lstrip()[end:]
        self.assertEqual([item["labels"][0] for item in found],
                         ["harness-cli-bump:codex:1.2.3", "harness-cli-bump:claude:2.0.0"])

    def test_no_proposals_prints_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(filing.main([str(self.write({"proposals": []})), "--project-revision", "7"]), 0)
        self.assertEqual(out.getvalue(), "")

    def test_invalid_reports_fail(self):
        bad = self.proposal()
        bad["dedupe_label"] = "harness-cli-bump:codex:9.9.9"
        for data in ({"feeds": []}, {"proposals": [bad]}, {"proposals": [dict(self.proposal(), acceptance_checks=[])]}):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(filing.main([str(self.write(data)), "--project-revision", "7"]), 1)

    def test_filing_script_roundtrips_real_proposal_without_credential(self):
        with patch.dict(os.environ, {}, clear=True):
            params = filing.task_params(monitor.proposal(
                {"name": "codex", "cli_version": "0.0.1", "bundle": {"member": "m"},
                 "release_feed": {"url": "https://example.invalid/feed"}},
                {"cli_version": "0.2.0", "bundle": {"url": "https://example.invalid/a.tgz"}}, REVISION), "7")
        self.assertEqual(params["labels"], ["harness-cli-bump:codex:0.2.0"])
        self.assertIn("harness-cli-bump:codex:0.2.0", params["body"])


if __name__ == "__main__":
    unittest.main()
