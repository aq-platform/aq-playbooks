//! Host catalog 2.13.0 conformance and generator: the delivery lineage of
//! 2.9.0 with the AQ server's `branch.renumber_migrations` (its delivery
//! catalog 2.10.0) and `work.read` milestone fact (its `work.read` 2.12.0),
//! and the facts and reasons that let a delivery playbook treat "blocked" as
//! an answer: `work.read` 2.13.0 adds `stated_outcome`, `agent_turns`,
//! `input_revision`, `attempt_input_revision` and `pending_question`;
//! `work.return` 2.13.0 adds the reason `new_input`; `work.hold` 2.13.0
//! takes any reason code.
use aq_playbooks_cli::catalog;
use aq_playbooks_compiler::docs;
use aq_playbooks_model::{Registry, Schema, digest, hash_bytes};
use serde::Serialize;
use serde_json::{Value, json};
use std::{collections::BTreeSet, path::PathBuf};

const READ: &str = "work.read";
const RETURN: &str = "work.return";
const HOLD: &str = "work.hold";
const RENUMBER: &str = "branch.renumber_migrations";
const CHANGED: [&str; 3] = [HOLD, READ, RETURN];
const REGISTRY_2_9_JSON: &str = include_str!("../../../contracts/aq-host-2.9.0/registry.json");
const MANIFEST_2_9_JSON: &str = include_str!("../../../contracts/aq-host-2.9.0/manifest.json");
const NOTES_2_9_JSON: &str = include_str!("../../../contracts/aq-host-2.9.0/notes.json");
const RENUMBER_JSON: &str = include_str!("catalog_v2_13/renumber_migrations.json");
const FIXTURES: &str = include_str!("../../../contracts/aq-host-2.13.0/fixtures.json");
/// The AQ server's delivery catalog 2.10.0, which 2.13.0 supersedes.
const SERVER_2_10: (&str, &str) = (
    "2.10.0",
    "sha256:219dcb01fe2f92fcef96209b1e9a5b6e70f10be88381bfdde6b705267091ddc6",
);
/// `branch.renumber_migrations` as the server's 2.10.0 pins it.
const RENUMBER_FINGERPRINT: &str =
    "sha256:95707b911f2aeafe5b209835b2488564ec9aad34d4fc326f19dbcb302ec5e51a";
const REVISION_BYTES: usize = 128;
const TURNS_MAX: i64 = 1_000_000;

fn v2_9() -> Registry {
    serde_json::from_str(REGISTRY_2_9_JSON).unwrap()
}

fn facts(registry: &mut Registry) -> &mut std::collections::BTreeMap<String, Schema> {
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
    for name in [
        "milestone_handin_complete",
        "stated_outcome",
        "agent_turns",
        "input_revision",
        "attempt_input_revision",
        "pending_question",
    ] {
        required.insert(name.into());
    }
    facts
}

fn reason<'a>(registry: &'a mut Registry, command: &str) -> &'a mut BTreeSet<String> {
    let Schema::Object { properties, .. } = &mut registry.commands.get_mut(command).unwrap().input
    else {
        unreachable!("input is an object")
    };
    let Some(Schema::String { values, .. }) = properties.get_mut("reason") else {
        unreachable!("reason is a string")
    };
    values
}

fn build_catalog() -> Registry {
    let mut registry = v2_9();
    let renumber: Value = serde_json::from_str(RENUMBER_JSON).unwrap();
    registry.commands.insert(
        RENUMBER.into(),
        serde_json::from_value(renumber["contract"].clone()).unwrap(),
    );
    let enumeration = |values: &[&str]| Schema::String {
        max_length: 16,
        values: values.iter().map(|v| v.to_string()).collect(),
    };
    let facts = facts(&mut registry);
    facts.insert("milestone_handin_complete".into(), Schema::Boolean);
    facts.insert(
        "stated_outcome".into(),
        enumeration(&["blocked", "done", "none"]),
    );
    facts.insert(
        "agent_turns".into(),
        Schema::Integer {
            minimum: -1,
            maximum: TURNS_MAX,
        },
    );
    facts.insert("input_revision".into(), Schema::string(REVISION_BYTES));
    facts.insert(
        "attempt_input_revision".into(),
        Schema::string(REVISION_BYTES),
    );
    facts.insert("pending_question".into(), Schema::Boolean);
    reason(&mut registry, RETURN).insert("new_input".into());
    reason(&mut registry, HOLD).clear();
    for name in CHANGED {
        registry.commands.get_mut(name).unwrap().version = catalog::VERSION_2_13.into();
    }
    registry
}

fn notes() -> Value {
    let mut notes: Value = serde_json::from_str(NOTES_2_9_JSON).unwrap();
    let renumber: Value = serde_json::from_str(RENUMBER_JSON).unwrap();
    notes["about"] = json!(
        "What the host says about each contract of catalog 2.13.0, for an authoring agent. Rendered into CATALOG.md for the commands and events a source may use (aq_playbooks_compiler::docs::catalog). An empty string means the catalog does not say. Kept beside registry.json so that the registry, and every fingerprint, stays unchanged. 2.13.0 is catalog 2.9.0 with `branch.renumber_migrations`, `work.read` 2.13.0 (the milestone fact and the facts of a stated outcome, agent turns and the task's input), `work.return` 2.13.0 (reason `new_input`) and `work.hold` 2.13.0 (any reason code); every other note is the one of 2.9.0."
    );
    notes["commands"][RENUMBER] = renumber["notes"].clone();
    let read = notes["commands"][READ]["notes"].as_array_mut().unwrap();
    read.push(json!(
        "`milestone_handin_complete` (always present, boolean): the result is a milestone hand-in that carries its executive text and meets its capture policy. `false` for every other result."
    ));
    read.push(json!(
        "`stated_outcome` (always present): what the agent itself said in the last `Outcome:` line of its conclusion. `blocked` when that line's first word is `blocked` (the agent says it cannot go on without something it names), `done` for any other value, `none` when the conclusion has no `Outcome:` line or the task has no result. It is the agent's claim, read next to `outcome`, which is what the run reported (`success` or `failed`): a run can fail and say `blocked`."
    ));
    read.push(json!(
        "`agent_turns` (always present, integer -1..1000000): how many turns the agent took in the attempt that made the result, or -1 when the worker did not count them. A failed result with 0 turns never started work."
    ));
    read.push(json!(
        "`input_revision` and `attempt_input_revision` (always present, at most 128 bytes each): `input_revision` is a digest of everything the task gives its agent now: its title, description and acceptance criteria, the tasks it depends on and their states, its workspace grants, the comments owners and supervisors wrote on it and the owner questions answered for it. `attempt_input_revision` is the same digest when the attempt that made the result was offered, or `\"\"` when the host did not record one. Compare the two with `eq` and nothing else: when they differ, the task has new input since its agent started (a comment, an answer, an edit, a dependency done, a grant). The values mean nothing on their own."
    ));
    read.push(json!(
        "`pending_question` (always present, boolean): an owner question an attempt of this task asked is still waiting for its answer. The answer changes `input_revision`."
    ));
    read.push(json!(
        "A held result is announced again (`aq.work.result_ready`) whenever the facts it was held under change: its pull request, its checks, `input_revision` or `pending_question`. A run of a held result reads the facts as they are now and decides again."
    ));
    let ret = &mut notes["commands"][RETURN];
    ret["input"]["reason"] = json!(
        "Why, one of `checks_failed`, `checks_timed_out`, `merge_conflict`, `new_input`, `not_mergeable`, `policy`, `publish_conflict`, `pull_request_closed` or `returns_exhausted`. `new_input` sends a result back because the task has input its agent did not have (`input_revision` differs from `attempt_input_revision`). A code, never a sentence: a playbook cannot build text."
    );
    let hold = &mut notes["commands"][HOLD];
    hold["input"]["reason"] = json!(
        "Why, a code of at most 64 bytes that the document names, such as `returns_exhausted` or `needs_input`. Any code is accepted; it is shown with the hold. A code, never a sentence."
    );
    hold["notes"]
        .as_array_mut()
        .unwrap()
        .push(json!(
            "A hold is not final. The host announces the result again when the facts it was held under change, and the next run decides again. Holding an already held result again records the facts it is held under now; it changes nothing else."
        ));
    notes
}

fn manifest(registry: &Registry) -> Value {
    let base: Value = serde_json::from_str(MANIFEST_2_9_JSON).unwrap();
    json!({
        "version": catalog::VERSION_2_13,
        "fingerprint": digest(&(catalog::VERSION_2_13, registry)).unwrap(),
        "base": {"version": base["version"], "fingerprint": base["fingerprint"]},
        "supersedes": {"version": SERVER_2_10.0, "fingerprint": SERVER_2_10.1},
        "commands_added": [RENUMBER],
        "commands_changed": CHANGED,
        "context_views": base["context_views"],
        "work_kinds": base["work_kinds"],
        "work_change_variants": base["work_change_variants"]
    })
}

/// A `work.read` answer of 2.13.0: a failed result whose agent says it is
/// blocked, that changed nothing and has no head, and whose task has had a
/// comment since the attempt started.
fn observed() -> Value {
    json!({
        "reference": "task-1@3", "subject": {"id": "task-1", "revision": 3},
        "facts": {"kind": "", "title": "Enable LFS on the mirror", "description": "Turn on Git LFS for the mirror.",
            "origin": "owner", "level_hint": "", "charged_failures": 0, "ended_attempts": 1, "route": "router",
            "acceptance_criteria": "LFS objects round-trip through the mirror.",
            "outcome": "failed", "changed": false, "branch": "aq/task-1", "head": "", "base": "",
            "main_head": "a1", "returns": 0, "pull_request": null, "failed_checks_head": "",
            "conclusion": "Outcome: blocked; Changes: none; the mirror needs an LFS storage grant.",
            "milestone_handin_complete": false, "stated_outcome": "blocked", "agent_turns": 12,
            "input_revision": "sha256:2", "attempt_input_revision": "sha256:1", "pending_question": false}
    })
}

fn fixtures(registry: &Registry) -> Value {
    let base = v2_9();
    let base_manifest: Value = serde_json::from_str(MANIFEST_2_9_JSON).unwrap();
    let unchanged_commands: serde_json::Map<_, _> = (registry.commands.iter())
        .filter(|(name, _)| !CHANGED.contains(&name.as_str()) && name.as_str() != RENUMBER)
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
    let renumber = &registry.commands[RENUMBER];
    let output = |contract: &str, outcome: &str, value: Value, valid: bool| json!({"contract": contract, "kind": "output", "outcome": outcome, "valid": valid, "value": value});
    let input = |contract: &str, value: Value, valid: bool| json!({"contract": contract, "kind": "input", "valid": valid, "value": value});
    let read = |change: &dyn Fn(&mut Value)| {
        let mut value = observed();
        change(&mut value["facts"]);
        value
    };
    let returned = |reason: &str| json!({"task": "task-1", "result_id": "result-1", "reason": reason, "update_from_main": false});
    let held = |reason: &str| json!({"task": "task-1", "result_id": "result-1", "reason": reason});
    json!({
        "compatibility": {
            "base": {
                "version": base_manifest["version"], "fingerprint": base_manifest["fingerprint"],
                "registry_sha256": hash_bytes(REGISTRY_2_9_JSON.as_bytes())
            },
            "supersedes": {"version": SERVER_2_10.0, "fingerprint": SERVER_2_10.1},
            "unchanged_commands": unchanged_commands,
            "unchanged_events": unchanged_events,
            "added_commands": {RENUMBER: {
                "capabilities": renumber.capabilities,
                "version": renumber.version,
                "fingerprint": renumber.fingerprint().unwrap()
            }},
            "changed_commands": changed
        },
        "cases": [
            output(READ, "observed", observed(), true),
            output(READ, "observed", read(&|f| { f["stated_outcome"] = json!("done"); f["outcome"] = json!("success"); }), true),
            output(READ, "observed", read(&|f| { f["stated_outcome"] = json!("none"); f["agent_turns"] = json!(-1); }), true),
            output(READ, "observed", read(&|f| { f["attempt_input_revision"] = json!(""); f["pending_question"] = json!(true); }), true),
            output(READ, "observed", read(&|f| f["agent_turns"] = json!(0)), true),
            output(READ, "observed", read(&|f| f["stated_outcome"] = json!("stuck")), false),
            output(READ, "observed", read(&|f| f["agent_turns"] = json!(-2)), false),
            output(READ, "observed", read(&|f| f["agent_turns"] = Value::Null), false),
            output(READ, "observed", read(&|f| f["input_revision"] = json!("x".repeat(REVISION_BYTES + 1))), false),
            output(READ, "observed", read(&|f| { f.as_object_mut().unwrap().remove("pending_question"); }), false),
            input(RETURN, returned("new_input"), true),
            input(RETURN, returned("needs_input"), false),
            input(HOLD, held("needs_input"), true),
            input(HOLD, held("returns_exhausted"), true),
            input(HOLD, held(&"x".repeat(65)), false),
            output(RENUMBER, "published", json!({"head": "5a1c000000000000000000000000000000000000"}), true),
            output(RENUMBER, "refused", json!({"reason": "renumber_failed"}), false)
        ]
    })
}

fn pretty(value: &impl Serialize) -> String {
    let value = serde_json::to_value(value).unwrap();
    serde_json::to_string_pretty(&value).unwrap() + "\n"
}

#[test]
#[ignore = "writes contracts/aq-host-2.13.0; run after changing the generator"]
fn write_catalog_v2_13() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../contracts/aq-host-2.13.0");
    let registry = build_catalog();
    std::fs::write(dir.join("registry.json"), pretty(&registry)).unwrap();
    std::fs::write(dir.join("manifest.json"), pretty(&manifest(&registry))).unwrap();
    std::fs::write(dir.join("fixtures.json"), pretty(&fixtures(&registry))).unwrap();
    std::fs::write(dir.join("notes.json"), pretty(&notes())).unwrap();
}

#[test]
fn generated_catalog_files_are_pinned() {
    let registry = catalog::catalog_v2_13();
    assert_eq!(registry, build_catalog());
    assert_eq!(catalog::REGISTRY_2_13_JSON, pretty(&registry));
    assert_eq!(catalog::MANIFEST_2_13_JSON, pretty(&manifest(&registry)));
    assert_eq!(FIXTURES, pretty(&fixtures(&registry)));
    assert_eq!(docs::CATALOG_2_13_NOTES, pretty(&notes()));
    assert_eq!(docs::CATALOG_2_13_REGISTRY, catalog::REGISTRY_2_13_JSON);

    // Every 2.9.0 contract but the three changed ones is byte-identical, and
    // the one added is the server's 2.10.0 renumbering, unchanged.
    let base = v2_9();
    for (name, old) in &base.commands {
        let same = old == &registry.commands[name];
        assert_eq!(same, !CHANGED.contains(&name.as_str()), "{name}");
        assert_eq!(old.capabilities, registry.commands[name].capabilities);
    }
    assert_eq!(base.commands.len() + 1, registry.commands.len());
    assert_eq!(
        registry.commands[RENUMBER].fingerprint().unwrap(),
        RENUMBER_FINGERPRINT
    );
    assert_eq!(base.events, registry.events);

    let commands: BTreeSet<String> = [READ, RETURN, HOLD, RENUMBER].map(String::from).into();
    let rendered = docs::catalog_with_extensions(
        &registry,
        docs::CATALOG_2_13_NOTES,
        &commands,
        &BTreeSet::new(),
        &[],
    )
    .unwrap();
    for fact in [
        "stated_outcome",
        "agent_turns",
        "input_revision",
        "pending_question",
        "new_input",
    ] {
        assert!(rendered.contains(fact), "{fact}");
    }
    for name in CHANGED {
        let contract = serde_json::to_value(&registry.commands[name]).unwrap();
        assert!(
            docs::published_notes("commands", name, &contract).is_some(),
            "{name}"
        );
    }
}

#[test]
fn fixture_values_validate_and_2_13_answers_do_not_fit_2_9_0() {
    let registry = catalog::catalog_v2_13();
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
    // A 2.13.0 answer carries facts 2.9.0 does not declare, and a 2.9.0
    // command does not take the new reasons: an artifact sealed on 2.9.0 keeps
    // its own contracts.
    let base = v2_9();
    let old_read = &base.commands[READ].outcomes["observed"];
    assert!(old_read.validate(&observed()).is_err());
    let new_input =
        json!({"task": "t", "result_id": "r", "reason": "new_input", "update_from_main": false});
    assert!(base.commands[RETURN].input.validate(&new_input).is_err());
    let needs_input = json!({"task": "t", "result_id": "r", "reason": "needs_input"});
    assert!(base.commands[HOLD].input.validate(&needs_input).is_err());
}
