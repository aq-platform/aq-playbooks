//! Host catalog 2.14.0 conformance and generator: 2.13.0 with
//! `pull_request.rerun_checks` (rerun the failed jobs of the pull request's
//! head, answered at once) and `work.read` 2.14.0 (`check_runs`, the check
//! waits of runs the task's agent started, and `checks_log`, an excerpt of the
//! failed jobs' logs), plus notes on runs started by a task agent.
use aq_playbooks_cli::catalog;
use aq_playbooks_compiler::docs;
use aq_playbooks_model::{CommandContract, Registry, Schema, digest, hash_bytes};
use serde::Serialize;
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::PathBuf,
};

const READ: &str = "work.read";
const AWAIT: &str = "pull_request.await_checks";
const RERUN: &str = "pull_request.rerun_checks";
const PUBLISH: &str = "branch.publish";
const OPEN: &str = "pull_request.open";
const CHANGED: [&str; 1] = [READ];
const FIXTURES: &str = include_str!("../../../contracts/aq-host-2.14.0/fixtures.json");
const LOG_BYTES: usize = 32_768;
const CHECK_RUNS_MAX: i64 = 1_000_000;

fn bare() -> Schema {
    Schema::object(BTreeMap::new())
}

/// `pull_request.rerun_checks`: synchronous, with `pull_request.close`'s
/// limits, scopes and recovery.
fn rerun_checks(base: &Registry) -> CommandContract {
    let mut rerun = base.commands["pull_request.close"].clone();
    rerun.name = RERUN.into();
    rerun.capabilities = BTreeSet::from([RERUN.into()]);
    rerun.asynchronous = None;
    let refused = Schema::object(BTreeMap::from([(
        "reason".into(),
        Schema::String {
            max_length: 128,
            values: ["no_pull_request", "unknown_task", "unreachable"]
                .map(String::from)
                .into(),
        },
    )]));
    rerun.outcomes = BTreeMap::from([
        ("requested".into(), bare()),
        ("nothing_to_rerun".into(), bare()),
        ("refused".into(), refused),
    ]);
    rerun
}

fn build_catalog() -> Registry {
    let mut registry = catalog::catalog_v2_13();
    let rerun = rerun_checks(&registry);
    registry.commands.insert(RERUN.into(), rerun);

    let read = registry.commands.get_mut(READ).unwrap();
    let Some(Schema::Object { properties, .. }) = read.outcomes.get_mut("observed") else {
        unreachable!("observed is an object")
    };
    let Some(Schema::Object {
        properties: facts,
        required,
    }) = properties.get_mut("facts")
    else {
        unreachable!("facts is an object")
    };
    facts.insert(
        "check_runs".into(),
        Schema::Integer {
            minimum: 0,
            maximum: CHECK_RUNS_MAX,
        },
    );
    facts.insert("checks_log".into(), Schema::string(LOG_BYTES));
    required.extend(["check_runs".into(), "checks_log".into()]);

    for name in CHANGED {
        registry.commands.get_mut(name).unwrap().version = catalog::VERSION_2_14.into();
    }
    registry
}

fn notes() -> Value {
    let mut notes: Value = serde_json::from_str(docs::CATALOG_2_13_NOTES).unwrap();
    notes["about"] = json!(
        "What the host says about each contract of catalog 2.14.0, for an authoring agent. Rendered into CATALOG.md for the commands and events a source may use (aq_playbooks_compiler::docs::catalog). An empty string means the catalog does not say. Kept beside registry.json so that the registry, and every fingerprint, stays unchanged. 2.14.0 is catalog 2.13.0 with `pull_request.rerun_checks`, `work.read` 2.14.0 (`check_runs` and `checks_log`) and notes on runs started by a task agent for `branch.publish`, `pull_request.open` and `pull_request.await_checks`; every other note is the one of 2.13.0."
    );
    notes["commands"][RERUN] = json!({
        "purpose": "Asks GitHub to rerun the failed workflow runs of the head the task's pull request has now, and answers at once.",
        "input": {"task": "The task's id: the event's `task_id`."},
        "outcomes": {
            "requested": "The host asked GitHub to rerun the failed workflow runs of the pull request's head. Wait for the new run with `pull_request.await_checks`.",
            "nothing_to_rerun": "No failed run of that head can be rerun: nothing failed, the failed checks are not GitHub Actions runs, or they ran for a merge group. Nothing was started. Go on as the document says.",
            "refused": "Nothing was rerun. `no_pull_request`: the task has no open pull request; `unknown_task`: no such task; `unreachable`: the forge did not answer."
        },
        "notes": [
            "It reruns only the failed workflow runs of the head the task's pull request has now, once per call, and does not wait for them: a later `pull_request.await_checks` waits for the new run.",
            "`requested` and `nothing_to_rerun` are both answers a playbook goes on from.",
            "The checks of a merge group cannot be rerun: the merge queue builds a new group when the pull request is merged again. After the queue removes a pull request, merge it again with `pull_request.merge` instead of rerunning its checks."
        ]
    });
    notes["commands"][AWAIT]["notes"].as_array_mut().unwrap().push(json!(
        "In a run started by a task agent (`playbook.run.start` from a task), the wait reads the checks of the task's draft pull request. The excerpt of the failed jobs' logs is read with `work.read` (`facts.checks_log`)."
    ));
    notes["commands"][READ]["notes"]
        .as_array_mut()
        .unwrap()
        .push(json!(
            "`check_runs` (always present, integer 0..1000000): how many check waits runs started by the task's agent (`playbook.run.start` from a task) have made for this task; each accepted `pull_request.await_checks` of such a run counts one. Compare it with the project's `max_check_runs` (a project fact the host adds; 0 means no limit) to stop before spending another CI run."
        ));
    notes["commands"][READ]["notes"]
        .as_array_mut()
        .unwrap()
        .push(json!(
            "`checks_log` (always present, at most 32768 bytes): the excerpt of the failed jobs' logs the host read for the task's pull request, for the head `failed_checks_head` names: each failed check's name and page, then the failing tests, panics, compiler errors or error lines, else the failed step's last lines. `\"\"` when the checks of the pull request's head did not fail or the forge gave no log."
        ));
    let refused_elsewhere =
        "Naming another task, or a task of another project, is refused `unknown_task`.";
    notes["commands"][PUBLISH]["notes"].as_array_mut().unwrap().push(json!(format!(
        "In a run started by a task agent (`playbook.run.start` from a task), `task` may name only that task, and the command publishes the task branch's current head in the central git (the task has no result yet). {refused_elsewhere}"
    )));
    notes["commands"][OPEN]["notes"].as_array_mut().unwrap().push(json!(format!(
        "In a run started by a task agent (`playbook.run.start` from a task), `task` may name only that task, and the pull request is opened as a draft; delivery marks it ready when it publishes a result. {refused_elsewhere}"
    )));
    notes
}

fn manifest(registry: &Registry) -> Value {
    let base: Value = serde_json::from_str(catalog::MANIFEST_2_13_JSON).unwrap();
    json!({
        "version": catalog::VERSION_2_14,
        "fingerprint": digest(&(catalog::VERSION_2_14, registry)).unwrap(),
        "base": {"version": base["version"], "fingerprint": base["fingerprint"]},
        "commands_added": [RERUN],
        "commands_changed": CHANGED,
        "context_views": base["context_views"],
        "work_kinds": base["work_kinds"],
        "work_change_variants": base["work_change_variants"]
    })
}

/// A `work.read` answer of 2.14.0: a result whose pull request's head failed
/// its checks after the task's agent waited for them twice.
fn observed() -> Value {
    json!({
        "reference": "task-1@3", "subject": {"id": "task-1", "revision": 3},
        "facts": {"kind": "", "title": "Enable LFS on the mirror", "description": "Turn on Git LFS for the mirror.",
            "origin": "owner", "level_hint": "", "charged_failures": 0, "ended_attempts": 1, "route": "router",
            "acceptance_criteria": "LFS objects round-trip through the mirror.",
            "outcome": "success", "changed": true, "branch": "aq/task-1", "head": "b2", "base": "a1",
            "main_head": "a1", "returns": 0, "pull_request": null, "failed_checks_head": "b2",
            "conclusion": "Outcome: done; Changes: enabled LFS on the mirror.",
            "milestone_handin_complete": false, "stated_outcome": "done", "agent_turns": 12,
            "input_revision": "sha256:1", "attempt_input_revision": "sha256:1", "pending_question": false,
            "check_runs": 2, "checks_log": LOG}
    })
}

const LOG: &str = "Playbook tests https://github.com/o/r/actions/runs/1/job/2\n---- catalog_v2_14 stdout ----\nthread 'main' panicked at tests/catalog.rs:10:5";

fn fixtures(registry: &Registry) -> Value {
    let base = catalog::catalog_v2_13();
    let base_manifest: Value = serde_json::from_str(catalog::MANIFEST_2_13_JSON).unwrap();
    let unchanged_commands: serde_json::Map<_, _> = (registry.commands.iter())
        .filter(|(name, _)| !CHANGED.contains(&name.as_str()) && name.as_str() != RERUN)
        .map(|(name, command)| (name.clone(), json!(command.fingerprint().unwrap())))
        .collect();
    let unchanged_events: serde_json::Map<_, _> = (registry.events.iter())
        .map(|(name, event)| (name.clone(), json!(event.fingerprint().unwrap())))
        .collect();
    let changed: serde_json::Map<_, _> = CHANGED
        .iter()
        .map(|name| {
            let command = &registry.commands[*name];
            let change = json!({
                "capabilities": command.capabilities,
                "from": base.commands[*name].version,
                "to": command.version,
                "fingerprint": command.fingerprint().unwrap()
            });
            (name.to_string(), change)
        })
        .collect();
    let rerun = &registry.commands[RERUN];
    let output = |contract: &str, outcome: &str, value: Value, valid: bool| json!({"contract": contract, "kind": "output", "outcome": outcome, "valid": valid, "value": value});
    let input = |contract: &str, value: Value, valid: bool| json!({"contract": contract, "kind": "input", "valid": valid, "value": value});
    let read = |change: &dyn Fn(&mut Value)| {
        let mut value = observed();
        change(&mut value["facts"]);
        value
    };
    json!({
        "compatibility": {
            "base": {
                "version": base_manifest["version"], "fingerprint": base_manifest["fingerprint"],
                "registry_sha256": hash_bytes(catalog::REGISTRY_2_13_JSON.as_bytes())
            },
            "unchanged_commands": unchanged_commands,
            "unchanged_events": unchanged_events,
            "added_commands": {RERUN: {
                "capabilities": rerun.capabilities,
                "version": rerun.version,
                "fingerprint": rerun.fingerprint().unwrap()
            }},
            "changed_commands": changed
        },
        "cases": [
            input(RERUN, json!({"task": "task-1"}), true),
            input(RERUN, json!({}), false),
            output(RERUN, "requested", json!({}), true),
            output(RERUN, "nothing_to_rerun", json!({}), true),
            output(RERUN, "refused", json!({"reason": "no_pull_request"}), true),
            output(RERUN, "refused", json!({"reason": "merge_group"}), false),
            output(READ, "observed", observed(), true),
            output(READ, "observed", read(&|f| f["check_runs"] = json!(0)), true),
            output(READ, "observed", read(&|f| { f.as_object_mut().unwrap().remove("check_runs"); }), false),
            output(READ, "observed", read(&|f| f["check_runs"] = json!(-1)), false),
            output(READ, "observed", read(&|f| { f["checks_log"] = json!(""); f["failed_checks_head"] = json!(""); }), true),
            output(READ, "observed", read(&|f| { f.as_object_mut().unwrap().remove("checks_log"); }), false),
            output(READ, "observed", read(&|f| f["checks_log"] = json!("x".repeat(LOG_BYTES + 1))), false)
        ]
    })
}

fn pretty(value: &impl Serialize) -> String {
    let value = serde_json::to_value(value).unwrap();
    serde_json::to_string_pretty(&value).unwrap() + "\n"
}

#[test]
#[ignore = "writes contracts/aq-host-2.14.0; run after changing the generator"]
fn write_catalog_v2_14() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../contracts/aq-host-2.14.0");
    let registry = build_catalog();
    std::fs::write(dir.join("registry.json"), pretty(&registry)).unwrap();
    std::fs::write(dir.join("manifest.json"), pretty(&manifest(&registry))).unwrap();
    std::fs::write(dir.join("fixtures.json"), pretty(&fixtures(&registry))).unwrap();
    std::fs::write(dir.join("notes.json"), pretty(&notes())).unwrap();
}

#[test]
fn generated_catalog_files_are_pinned() {
    let registry = catalog::catalog_v2_14();
    assert_eq!(registry, build_catalog());
    assert_eq!(catalog::REGISTRY_2_14_JSON, pretty(&registry));
    assert_eq!(catalog::MANIFEST_2_14_JSON, pretty(&manifest(&registry)));
    assert_eq!(FIXTURES, pretty(&fixtures(&registry)));
    assert_eq!(docs::CATALOG_2_14_NOTES, pretty(&notes()));
    assert_eq!(docs::CATALOG_2_14_REGISTRY, catalog::REGISTRY_2_14_JSON);

    // Every 2.13.0 contract but `work.read` is byte-identical, and
    // so is every event.
    let base = catalog::catalog_v2_13();
    for (name, old) in &base.commands {
        let same = old == &registry.commands[name];
        assert_eq!(same, !CHANGED.contains(&name.as_str()), "{name}");
        assert_eq!(old.capabilities, registry.commands[name].capabilities);
    }
    assert_eq!(base.commands.len() + 1, registry.commands.len());
    assert_eq!(base.events, registry.events);

    let commands: BTreeSet<String> = [READ, AWAIT, RERUN, PUBLISH, OPEN].map(String::from).into();
    let rendered = docs::catalog_with_extensions(
        &registry,
        docs::CATALOG_2_14_NOTES,
        &commands,
        &BTreeSet::new(),
        &[],
    )
    .unwrap();
    for text in [
        "check_runs",
        "max_check_runs",
        "nothing_to_rerun",
        "checks_log",
        "32768 bytes",
        "draft pull request",
        "started by a task agent",
    ] {
        assert!(rendered.contains(text), "{text}");
    }
    for name in [READ, RERUN] {
        let contract = serde_json::to_value(&registry.commands[name]).unwrap();
        assert!(
            docs::published_notes("commands", name, &contract).is_some(),
            "{name}"
        );
    }
}

#[test]
fn fixture_values_validate_and_2_14_answers_do_not_fit_2_13_0() {
    let registry = catalog::catalog_v2_14();
    let fixtures: Value = serde_json::from_str(FIXTURES).unwrap();
    for fixture in fixtures["cases"].as_array().unwrap() {
        let contract = &registry.commands[fixture["contract"].as_str().unwrap()];
        let schema = match fixture["kind"].as_str().unwrap() {
            "input" => &contract.input,
            _ => &contract.outcomes[fixture["outcome"].as_str().unwrap()],
        };
        assert_eq!(
            schema.validate(&fixture["value"]).is_ok(),
            fixture["valid"].as_bool().unwrap(),
            "{fixture}"
        );
    }
    // Answered at once: no `accepted`, no completion.
    let rerun = &registry.commands[RERUN];
    assert!(rerun.asynchronous.is_none() && !rerun.outcomes.contains_key("accepted"));

    // A 2.14.0 answer carries fields 2.13.0 does not declare, and 2.13.0 has
    // no rerun: an artifact sealed on 2.13.0 keeps its own contracts.
    let base = catalog::catalog_v2_13();
    assert!(!base.commands.contains_key(RERUN));
    let old_read = &base.commands[READ].outcomes["observed"];
    assert!(old_read.validate(&observed()).is_err());
    let mut without_check_runs = observed();
    without_check_runs["facts"]
        .as_object_mut()
        .unwrap()
        .remove("check_runs");
    assert!(old_read.validate(&without_check_runs).is_err());
}
