#!/usr/bin/env python3
# Vendored from the Nova Caelum agent system's grill_report.py (the `validate` command only), 2026-12-21.
# Adapted for hyperspace-engine; see THIRD_PARTY_NOTICES.md.
"""The gap-grill report: the record of the optional step at the end of Understand.

One report per run at `<run-dir>/01_understand/grill.report.json`, format
`hyperspace.grill_report.v1`. This file is the one place that holds its allowed
values and limits.

  validate <report> [--root DIR]
      Exit 0 when valid. Exit 1 with every fault listed, each naming the field,
      the rule it broke and the fix. `check_understanding` in `node_gates.py`
      calls the same function, so a run cannot leave Understand without a valid
      report.

`--root` is the folder that `evidence` paths are relative to. It defaults to the
project root.

The source copy also has `fill` (copy each answer from the session transcript)
and `scan`. They are not ported: the product has no transcript reader, so
`verbatim_source` is always `agent_transcribed`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Annotated, Any, Literal, get_args

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator

SCHEMA = "hyperspace.grill_report.v1"
REPORT_RELPATH = "01_understand/grill.report.json"

Outcome = Literal["completed", "no_gaps", "skipped", "no_user"]
VerbatimSource = Literal["transcript", "agent_transcribed"]
GapKind = Literal["assumed_basic", "unseen_choice", "cross_system", "unclear_term"]
OptionKind = Literal["recommended", "alternative", "dont_care"]
ResponseKind = Literal["recommended", "alternative", "dont_care", "own_words"]
NotAskedReason = Literal["below_cap", "skipped", "no_user"]
SourceId = Literal[
    "run_files", "intent_cards", "project_context", "live_runs", "live_projects", "initiatives",
    "system_graph", "open_rows", "worklog", "decision_records", "incidents",
    "project_instructions", "git_history", "docs",
]
QuestionId = Literal["G1", "G2", "G3", "G4", "G5"]

OPTION_ORDER = get_args(OptionKind)
DONT_CARE_LABEL = "I don't care"
RECOMMENDED_SUFFIX = " (Recommended)"
EXPLAIN_LABEL = "Explain deeper"
#: The product has no transcript reader, so an answer is always copied by the agent.
ALLOWED_VERBATIM_SOURCES = ("agent_transcribed",)

_TOOL_REF = re.compile(r"^(ops|hyperspace)\.[A-Za-z_]+\(.*\)$")
_SENTENCE_END = re.compile(r"[.!?](?=\s+[A-Z])")
#: The only `not_asked.reason` that fits each outcome.
_NOT_ASKED_FOR = {"skipped": "skipped", "no_user": "no_user", "completed": "below_cap"}


def _sentences(text: str) -> int:
    return len(_SENTENCE_END.findall(text.strip())) + 1 if text.strip() else 0


def _ref_path(ref: str) -> str:
    """The path of a `path#anchor` ref; the anchor may hold spaces, so split on the first `#` only."""
    return ref.partition("#")[0]


def _relative_ref(ref: str) -> str:
    path = _ref_path(ref)
    if not path or path.startswith(("/", "~")) or ".." in Path(path).parts:
        raise ValueError(f"'{ref}' is not a relative 'path#anchor'. Fix: write it relative to its root (no leading / or ~, no '..').")
    return ref


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


Text240 = Annotated[str, Field(min_length=1, max_length=240)]
Text160 = Annotated[str, Field(min_length=1, max_length=160)]


def _evidence_ref(value: str) -> str:
    return value if _TOOL_REF.match(value) else _relative_ref(value)


Evidence = Annotated[list[Annotated[str, Field(min_length=1), AfterValidator(_evidence_ref)]], Field(min_length=1, max_length=3)]
RunRef = Annotated[str, Field(min_length=1), AfterValidator(_relative_ref)]


class Option(_Model):
    label: Annotated[str, Field(min_length=1, max_length=120)]
    kind: OptionKind
    gain_vs_loss: Annotated[str, Field(min_length=1, max_length=240)]
    default: Text160 | None = None

    @model_validator(mode="after")
    def _rules(self) -> Option:
        if _sentences(self.gain_vs_loss) > 2:
            raise ValueError(f"gain_vs_loss of the {self.kind} option has more than 2 sentences. Fix: cut it to at most 2 sentences.")
        if self.kind == "dont_care":
            if self.label != DONT_CARE_LABEL:
                raise ValueError(f"the dont_care option label must be exactly \"{DONT_CARE_LABEL}\". Fix: use that label.")
            if self.default is None:
                raise ValueError("the dont_care option needs `default`, what the agent does if it is picked. Fix: add it (at most 160 characters).")
        elif self.default is not None:
            raise ValueError(f"`default` belongs on the dont_care option only, not on {self.kind}. Fix: remove it.")
        return self


class Question(_Model):
    id: QuestionId
    gap_kind: GapKind
    question: Annotated[str, Field(min_length=1, max_length=300)]
    why_asked: Text240
    evidence: Evidence
    options: Annotated[list[Option], Field(min_length=3, max_length=3)]
    answer_ref: str | None
    verbatim_response: Annotated[str, Field(min_length=1, max_length=2000)]
    response_kind: ResponseKind
    explain_deeper_count: StrictInt = Field(ge=0)
    summary: Text240
    landed_in: RunRef

    @model_validator(mode="after")
    def _rules(self) -> Question:
        if [o.kind for o in self.options] != list(OPTION_ORDER):
            raise ValueError(
                f"{self.id} options must be exactly one each of {', '.join(OPTION_ORDER)}, in that order; "
                f"got {[o.kind for o in self.options]}. Fix: reorder or add the missing option."
            )
        recommended, alternative, _ = self.options
        if recommended.label == alternative.label:
            raise ValueError(f"{self.id}: the recommended and alternative options share one label. Fix: give them different labels.")
        offered = {
            "recommended": {recommended.label, recommended.label + RECOMMENDED_SUFFIX},
            "alternative": {alternative.label},
            "dont_care": {DONT_CARE_LABEL},
        }
        said = self.verbatim_response
        if self.response_kind == "own_words":
            if said == EXPLAIN_LABEL or any(said in labels for labels in offered.values()):
                raise ValueError(f"{self.id}: response_kind is own_words but the response is an offered option or '{EXPLAIN_LABEL}'. Fix: set response_kind to the option picked; 'Explain deeper' is not an answer.")
        elif said not in offered[self.response_kind]:
            raise ValueError(f"{self.id}: response_kind is {self.response_kind} but verbatim_response does not equal that option's label. Fix: run `fill` to copy the answer from the transcript, or correct response_kind.")
        return self


class SelfResolved(_Model):
    gap: Text240
    gap_kind: GapKind
    resolution: Text240
    evidence: Evidence
    landed_in: RunRef


class NotAsked(_Model):
    gap: Text240
    gap_kind: GapKind
    reason: NotAskedReason
    assumed: Text160
    landed_in: RunRef


class GrillReport(_Model):
    schema_: Literal["hyperspace.grill_report.v1"] = Field(alias="schema")
    run_id: str = Field(min_length=1)
    written_at: AwareDatetime
    outcome: Outcome
    cap: StrictInt | None = Field(ge=1, le=5)
    verbatim_source: VerbatimSource
    sources_read: Annotated[list[SourceId], Field(min_length=1)]
    questions: list[Question]
    self_resolved: list[SelfResolved]
    not_asked: list[NotAsked]

    @model_validator(mode="after")
    def _rules(self) -> GrillReport:
        if len(set(self.sources_read)) != len(self.sources_read):
            raise ValueError("sources_read lists a source twice. Fix: list each source once.")
        if self.verbatim_source not in ALLOWED_VERBATIM_SOURCES:
            raise ValueError(f"verbatim_source '{self.verbatim_source}' is not available here. Fix: use one of {list(ALLOWED_VERBATIM_SOURCES)}.")
        if [q.id for q in self.questions] != [f"G{n}" for n in range(1, len(self.questions) + 1)]:
            raise ValueError(f"question ids must run G1, G2, ... in order; got {[q.id for q in self.questions]}. Fix: renumber them.")
        if self.verbatim_source == "transcript":
            for q in self.questions:
                if not q.answer_ref:
                    raise ValueError(f"{q.id}: verbatim_source is transcript but answer_ref is empty. Fix: set the AskUserQuestion tool_use id, then run `fill`.")
        if self.outcome == "completed":
            if self.cap is None:
                raise ValueError("outcome completed needs `cap`, the limit the user chose. Fix: set it (1 to 5).")
            if not 1 <= len(self.questions) <= self.cap:
                raise ValueError(f"outcome completed needs 1 to cap ({self.cap}) questions; got {len(self.questions)}. Fix: record the questions asked, or change the outcome.")
        else:
            if self.questions:
                raise ValueError(f"outcome {self.outcome} must have no questions; got {len(self.questions)}. Fix: use outcome completed, or move the entries to not_asked.")
            if self.cap is not None:
                raise ValueError(f"outcome {self.outcome} must have cap null. Fix: set cap to null.")
        if self.outcome == "no_gaps" and self.not_asked:
            raise ValueError("outcome no_gaps must have no not_asked entries. Fix: remove them, or use another outcome.")
        for entry in self.not_asked:
            if entry.reason != _NOT_ASKED_FOR[self.outcome]:
                raise ValueError(f"not_asked reason '{entry.reason}' does not fit outcome {self.outcome} (expected '{_NOT_ASKED_FOR[self.outcome]}'). Fix: correct the reason.")
        return self


def _fault(err: dict[str, Any]) -> str:
    where = ".".join(str(part) for part in err["loc"]) or "report"
    kind, message = err["type"], err["msg"]
    if kind == "value_error":
        text = message.removeprefix("Value error, ")
    elif kind == "missing":
        text = "required field is missing. Fix: add it; the template lists every field, and an empty list or null is written out, never left absent."
    elif kind == "extra_forbidden":
        text = "unknown field. Fix: remove it; only the template's fields are allowed."
    elif kind in ("string_too_long", "too_long"):
        text = f"too long (limit {err.get('ctx', {}).get('max_length')}). Fix: rewrite it shorter; the validator never cuts text off."
    else:
        text = f"{message}. Fix: correct the value to match the template."
    return f"{where}: {text}"


def default_root(run_dir: Path) -> Path:
    """The project root, which `evidence` paths are relative to: the nearest folder
    above the run that holds `.hyperspace` or `.git`, else the run folder itself."""
    for folder in (run_dir, *run_dir.parents):
        if (folder / ".hyperspace").is_dir() or (folder / ".git").exists():
            return folder
    return run_dir


def _load_object(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"report unreadable or not JSON: {path} ({exc}). Fix: write it with the template's fields."
    if not isinstance(data, dict):
        return None, f"report is not a JSON object: {path}. Fix: write the template's top-level object."
    return data, None


def validate_report(report_path: Path, root: Path | None = None) -> list[str]:
    """Every fault in the report, or []. Checks the shape, the combination rules,
    and the files it points at: the run's `loop.state.json` (same `run_id`),
    every evidence path (under `root`) and every `landed_in` file (in the run)."""
    report_path = Path(report_path)
    data, problem = _load_object(report_path)
    if data is None:
        return [problem or "report unreadable"]
    try:
        report = GrillReport.model_validate(data)
    except ValidationError as exc:
        return [_fault(err) for err in exc.errors(include_url=False)]

    faults: list[str] = []
    run_dir = report_path.resolve().parent.parent
    root = Path(root) if root else default_root(run_dir)
    state, state_problem = _load_object(run_dir / "loop.state.json")
    if state is None:
        faults.append(f"run_id: no readable loop.state.json in {run_dir}. Fix: put the report at <run-dir>/{REPORT_RELPATH}.")
    elif str(state.get("run_id")) != report.run_id:
        faults.append(f"run_id: '{report.run_id}' is not the run's run_id '{state.get('run_id')}' in loop.state.json. Fix: copy it from there.")

    def check_landed(where: str, ref: str) -> None:
        if not (run_dir / _ref_path(ref)).is_file():
            faults.append(f"{where}.landed_in: file '{_ref_path(ref)}' is not in the run folder. Fix: write the answer into that file first, or correct the path.")

    def check_evidence(where: str, refs: list[str]) -> None:
        for ref in refs:
            if not _TOOL_REF.match(ref) and not (root / _ref_path(ref)).is_file():
                faults.append(f"{where}.evidence: file '{_ref_path(ref)}' does not exist under {root}. Fix: cite a record that exists, or an ops./hyperspace. call.")

    for n, q in enumerate(report.questions):
        check_evidence(f"questions[{n}]", q.evidence)
        check_landed(f"questions[{n}]", q.landed_in)
    for n, item in enumerate(report.self_resolved):
        check_evidence(f"self_resolved[{n}]", item.evidence)
        check_landed(f"self_resolved[{n}]", item.landed_in)
    for n, item in enumerate(report.not_asked):
        check_landed(f"not_asked[{n}]", item.landed_in)
    return faults


# ----- command line -----


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a gap-grill report.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("validate")
    p.add_argument("report")
    p.add_argument("--root", default=None)
    args = parser.parse_args(argv)
    report = Path(args.report)
    faults = validate_report(report, Path(args.root) if args.root else None)
    if faults:
        print(f"REFUSED: {len(faults)} fault(s)", file=sys.stderr)
        for fault in faults:
            print(f"- {fault}", file=sys.stderr)
        return 1
    print(f"valid: {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
