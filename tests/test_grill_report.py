"""The gap-grill report validator (`bin/grill_report.py`) and its gate guard in
`check_understanding` (`bin/node_gates.py`).

The product copy validates only: it has no `fill` (no transcript reader), so
every report is `agent_transcribed`.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin"
if str(BIN) not in sys.path:
    sys.path.insert(0, str(BIN))

import grill_report  # noqa: E402
import node_gates  # noqa: E402

RUN_ID = "d42d9ed1-9987-4fca-b20e-f407c8c97641"
EVIDENCE_FILES = ["docs/decisions.md", "README.md"]


def option(label, kind, gain, default=None):
    out = {"label": label, "kind": kind, "gain_vs_loss": gain}
    if default:
        out["default"] = default
    return out


def example() -> dict:
    return {
        "schema": "hyperspace.grill_report.v1",
        "run_id": RUN_ID,
        "written_at": "2026-12-05T18:20:00-05:00",
        "outcome": "completed",
        "cap": 2,
        "verbatim_source": "agent_transcribed",
        "sources_read": ["run_files", "project_instructions", "open_rows", "git_history"],
        "questions": [
            {
                "id": "G1",
                "gap_kind": "cross_system",
                "question": "Another run in this project also changes the export format. Should this run keep the current column order?",
                "why_asked": "Without an answer I would reorder the columns, and the other run's parser would break.",
                "evidence": ["docs/decisions.md#export", "hyperspace.list_work_items({state:['in-progress']})"],
                "options": [
                    option("Yes: keep the order", "recommended", "Gain: the other run keeps working. Lose: the new fields go at the end."),
                    option("No: reorder", "alternative", "Gain: a cleaner layout. Lose: the other run must change in step."),
                    option("I don't care", "dont_care", "Gain: no decision now. Lose: a rework if the other run lands first.", "Keep the current column order."),
                ],
                "answer_ref": None,
                "verbatim_response": "Yes: keep the order (Recommended)",
                "response_kind": "recommended",
                "explain_deeper_count": 0,
                "summary": "The column order stays; new fields are appended.",
                "landed_in": "01_understand/Problem.md#Constraints",
            },
            {
                "id": "G2",
                "gap_kind": "unseen_choice",
                "question": "The export can include archived rows. Should this run include them?",
                "why_asked": "Archived rows are 40 percent of the data; including them changes the file size a lot.",
                "evidence": ["README.md#export"],
                "options": [
                    option("No: active rows only", "recommended", "Gain: a small file. Lose: archived rows need a second export."),
                    option("Yes: include them", "alternative", "Gain: one complete file. Lose: a much larger file."),
                    option("I don't care", "dont_care", "Gain: no decision now. Lose: a possible second export later.", "Active rows only."),
                ],
                "answer_ref": None,
                "verbatim_response": "I don't care",
                "response_kind": "dont_care",
                "explain_deeper_count": 1,
                "summary": "Delegated. Active rows only.",
                "landed_in": "01_understand/Problem.md#Assumptions Register",
            },
        ],
        "self_resolved": [
            {
                "gap": "Is the export format documented?",
                "gap_kind": "assumed_basic",
                "resolution": "Yes, in docs/decisions.md under export.",
                "evidence": ["docs/decisions.md#export"],
                "landed_in": "01_understand/Problem.md#Assumptions Register",
            }
        ],
        "not_asked": [
            {
                "gap": "Should the export be compressed?",
                "gap_kind": "unseen_choice",
                "reason": "below_cap",
                "assumed": "Not compressed.",
                "landed_in": "01_understand/Problem.md#Assumptions Register",
            }
        ],
    }


def no_user_report() -> dict:
    return {
        "schema": "hyperspace.grill_report.v1", "run_id": RUN_ID, "written_at": "2026-12-21T12:00:00-05:00",
        "outcome": "no_user", "cap": None, "verbatim_source": "agent_transcribed",
        "sources_read": ["run_files"], "questions": [], "self_resolved": [], "not_asked": [],
    }


@pytest.fixture()
def world(tmp_path):
    """A project folder (evidence root) holding a run folder whose referenced files all exist."""
    project = tmp_path / "project"
    for rel in EVIDENCE_FILES:
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_text("record\n", encoding="utf-8")
    run = project / "hyperspace" / "runs" / "demo"
    (run / "01_understand").mkdir(parents=True)
    (run / "01_understand" / "Problem.md").write_text("# Problem\n", encoding="utf-8")
    (run / "loop.state.json").write_text(json.dumps({"run_id": RUN_ID, "status": "understanding"}), encoding="utf-8")
    return {"root": project, "run": run, "report": run / "01_understand" / "grill.report.json"}


def put(world, report: dict) -> Path:
    world["report"].write_text(json.dumps(report), encoding="utf-8")
    return world["report"]


def faults(world, report: dict) -> list[str]:
    return grill_report.validate_report(put(world, report), world["root"])


def test_a_full_report_passes(world):
    assert faults(world, example()) == []


def test_minimal_no_user_report_passes(world):
    assert faults(world, no_user_report()) == []


def test_the_project_root_is_found_without_a_root_flag(world):
    (world["root"] / ".git").mkdir()
    assert grill_report.validate_report(put(world, example())) == []


def _opt(report, n, **kw):
    report["questions"][0]["options"][n].update(kw)


REFUSALS = {
    "unknown gap_kind": (lambda r: r["questions"][0].update(gap_kind="vibes"), "questions.0.gap_kind"),
    "completed with 0 questions": (lambda r: r.update(questions=[], not_asked=[]), "needs 1 to cap"),
    "more questions than the cap": (lambda r: r.update(cap=1), "needs 1 to cap (1)"),
    "missing evidence path": (lambda r: r["questions"][0].update(evidence=["docs/nope.md#x"]), "does not exist"),
    "missing landed_in file": (lambda r: r["questions"][0].update(landed_in="01_understand/Nope.md#C5"), "not in the run folder"),
    "run_id mismatch": (lambda r: r.update(run_id="someone-else"), "run_id"),
    "transcript source is not available": (lambda r: r.update(verbatim_source="transcript"), "not available"),
    "why_asked over 240": (lambda r: r["questions"][0].update(why_asked="x" * 241), "why_asked"),
    "option without gain_vs_loss": (lambda r: r["questions"][0]["options"][0].pop("gain_vs_loss"), "gain_vs_loss: required"),
    "gain_vs_loss over 240": (lambda r: _opt(r, 1, gain_vs_loss="Gain: " + "x" * 240), "gain_vs_loss"),
    "gain_vs_loss over 2 sentences": (lambda r: _opt(r, 1, gain_vs_loss="Gain: a. Lose: b. Then more."), "more than 2 sentences"),
    "two recommended options": (lambda r: _opt(r, 1, kind="recommended"), "exactly one each"),
    "no dont_care option": (lambda r: r["questions"][0]["options"].pop(), "options"),
    "dont_care without default": (lambda r: r["questions"][0]["options"][2].pop("default"), "needs `default`"),
    "negative explain_deeper_count": (lambda r: r["questions"][0].update(explain_deeper_count=-1), "explain_deeper_count"),
    "response disagrees with response_kind": (lambda r: r["questions"][0].update(response_kind="alternative"), "response_kind is alternative"),
    "question ids out of order": (lambda r: r["questions"][1].update(id="G3"), "G1, G2"),
    "unknown source": (lambda r: r.update(sources_read=["rumours"]), "sources_read"),
    "timestamp without offset": (lambda r: r.update(written_at="2026-12-05T18:20:00"), "written_at"),
    "absolute evidence path": (lambda r: r["questions"][0].update(evidence=["/etc/passwd"]), "relative"),
    "not_asked reason fits no outcome": (lambda r: r["not_asked"][0].update(reason="skipped"), "does not fit outcome"),
}


@pytest.mark.parametrize("name", sorted(REFUSALS))
def test_refused(world, name):
    change, expected = REFUSALS[name]
    report = copy.deepcopy(example())
    change(report)
    found = faults(world, report)
    assert found, f"{name} was accepted"
    assert any(expected in f for f in found), found


def test_every_fault_names_a_fix(world):
    report = example()
    report["questions"][0]["gap_kind"] = "vibes"
    report["questions"][1]["why_asked"] = "x" * 300
    found = faults(world, report)
    assert len(found) >= 2 and all("Fix:" in f for f in found), found


def test_cli_validate_exit_codes(world, capsys):
    put(world, example())
    assert grill_report.main(["validate", str(world["report"]), "--root", str(world["root"])]) == 0
    report = example()
    report["questions"][0]["gap_kind"] = "vibes"
    report["questions"][1]["gap_kind"] = "vibes"
    put(world, report)
    assert grill_report.main(["validate", str(world["report"]), "--root", str(world["root"])]) == 1
    err = capsys.readouterr().err
    assert "questions.0.gap_kind" in err and "questions.1.gap_kind" in err


# ----- the gate guard: check_understanding -----


def _tests_json() -> dict:
    return {
        "project": "demo", "external_id": "demo:goal-acceptance", "name": "Demo goal acceptance", "type": "task",
        "idempotency_key": "k1",
        "specification": {
            "problem": "The demo goal has no acceptance criteria written down anywhere yet.",
            "why_it_matters": "Without criteria the node cannot pass its gate and design cannot start.",
            "context_pointer": "01_understand/Problem.md in the run folder",
        },
        "source_references": [{"uri": "original_input.md"}], "effort_level": "quick", "module": None,
        "acceptance_criteria": [{
            "statement": "WHOLE-PATH: running the demo end to end writes out/result.txt",
            "verification": {"kind": "file_state", "path": "out/result.txt", "assertion": "exists"},
        }],
        "proposer_identity": "engineer", "proposer_surface": "cli", "uncertainty_notes": [],
    }


@pytest.fixture()
def gate_run(world):
    tests = world["run"] / "01_understand" / "tests.json"
    tests.write_text(json.dumps(_tests_json()), encoding="utf-8")
    return tests


def test_gate_refuses_a_run_with_no_report_and_names_the_command(gate_run):
    result = node_gates.check_understanding(gate_run)
    assert not result.ok and not result.hold
    assert "gap-grill report missing" in result.messages[0] and "grill_report.py" in result.messages[0]


def test_gate_refuses_an_invalid_report_with_the_validators_faults(world, gate_run):
    report = no_user_report()
    report["outcome"] = "vibes"
    put(world, report)
    result = node_gates.check_understanding(gate_run)
    assert not result.ok
    assert any(m.startswith("gap-grill report invalid: outcome") for m in result.messages), result.messages


def test_gate_passes_with_a_valid_report(world, gate_run):
    put(world, no_user_report())
    result = node_gates.check_understanding(gate_run)
    assert result.ok, result.messages


def test_gate_ignores_a_bare_tests_path_outside_a_run_folder(tmp_path):
    tests = tmp_path / "tests.json"
    tests.write_text(json.dumps(_tests_json()), encoding="utf-8")
    assert node_gates.check_understanding(tests).ok
