---
name: demi-understand-gap-grill
description: Demi-skill of gear2-understand. The optional gap grill at the end of Understand. Scans the run and the project's records, closes every gap it can alone, asks the user up to a cap they choose (one card per question), lands each answer in Problem.md or tests.json, and writes grill.report.json.
disable-model-invocation: true
derives_from: grilling
license: MIT
author: Nova Caelum
version: 1.0
---

# Understand — Gap Grill

**Parent node:** `gear2-understand`
**Invocable:** No. Reached only by its parent node (step 5b), inline or with the scan dispatched.
**Emits:** `<run-dir>/01_understand/grill.report.json`, and the answers written into `Problem.md` and `tests.json` before they freeze.

## Overview

`Problem.md` and `tests.json` are drafted. This step finds what the run does not know that a search of the project's records can settle, settles it, and asks the user only the gaps that are decisions with a costly wrong guess. Nothing is guessed silently: every open gap ends in `questions`, `self_resolved` or `not_asked`. The step is optional for the user (Skip is one choice, `no_gaps` asks nothing), never for the agent: `check_understanding` refuses a run with no valid report.

**Base:** Matt Pocock's `grilling` skill, MIT (mattpocock/skills, commit `1fffdf0c54d934d4cde43044cdf7477ec5284dfd`). Kept: a recommended answer on every question; facts are found by the agent, never asked; a decision tree, so a dependent question waits for the answer it depends on. Replaced: "ask until the frontier is empty" is a cap and a ranking. Added: gain vs loss on every option, "I don't care", "Explain deeper", the records scan and the report.

## Precondition

The run is on the bounded or architectural path, `Problem.md` and `tests.json` are drafted, and the folder is filed (step 5). A spike never runs the grill.

## The flow

1. **Seed from the run itself.** Unverified rows of `## Assumptions Register`, `uncertainty_notes` in `tests.json`, the edges of `## Out of scope`, and what was said in this session. No extra reads.
2. **Scan** the sources below. Budget about 12k tokens read and a gap list of at most 600 words. Record every source you actually read in `sources_read`. A source that fails or does not exist is left out of `sources_read` and named in chat; never list a source you did not read.
3. **Sort the gaps.** A gap becomes a question only if all four hold: (a) it is a decision, not a fact; a fact is looked up and the gap goes to `self_resolved` with its source; (b) it is not already answered in the run, the session or the records; (c) its answer changes a constraint, a test, or which option Decide can take; (d) a wrong guess costs more than the question: over about an hour of rework, or it touches another run or another part of the project. Rank gaps that touch other runs or work first (`cross_system`), then by the cost of a wrong guess.
4. **Nothing to ask:** outcome `no_gaps`. Ask nothing, post one chat line, write the report.
5. **The opener: one `AskUserQuestion`, one question.** "Given <one-line restatement>, the records leave N questions open. Top one: <one line>. How many?" Options `Up to 4 (Recommended)` / `Up to 2` / `Skip`; recommend `Up to 2` when N is 2 or fewer. A number from 1 to 5 typed under Other is also accepted. Skip: outcome `skipped`.
6. **The cards: one `AskUserQuestion` call per question, in ranked order, up to the cap.** One card at a time, so a later question can depend on an earlier answer. Header at most 12 characters. Four options, in this order:
   - `<recommended label> (Recommended)`; description `Gain: … Lose: …`.
   - The alternative; description `Gain: … Lose: …`.
   - `I don't care`; description `I'll <default>. Gain: … Lose: …`.
   - `Explain deeper`. Not an answer: explain the gap in more depth in chat, then show the same card again. It does not count toward the cap; record each use in `explain_deeper_count`.
   The tool adds "Other" itself (typed words become `own_words`). Every `Gain: … Lose: …` is at most 2 sentences and 240 characters. The card's `question` text is the report's `question`, word for word.
7. **Land each answer.** Write it into `Problem.md` (`## Constraints`, `## Assumptions Register` or `## Out of scope`) or a `tests.json` criterion, and record the anchor in `landed_in`. `I don't care` applies the default and records it in the Assumptions Register as an assumption the user delegated. A changed `tests.json` is re-validated by the parent's validate step (6).
8. **Gaps not asked** (below the cap, skipped, or no user) each get their default written into `## Assumptions Register` and are listed in `not_asked`. Nothing is dropped.
9. **Write the report** `<run-dir>/01_understand/grill.report.json` (fields below) and check it: `.hyperspace/env/bin/python "${CLAUDE_PLUGIN_ROOT}/bin/grill_report.py" validate <report>`. The product has no transcript reader: copy each answer into `verbatim_response` exactly as the card returned it, and set `verbatim_source` to `agent_transcribed` and `answer_ref` to `null`. Exit 0 is the evidence. A refusal names every fault and its fix; fix the report, never loosen the check.
10. **No user present** (`claude -p`, a scheduled or relayed run: no question tool can show): outcome `no_user`, every gap's default applied, report written.
11. Add the report to the gate's `--artifact` list so it freezes with `Problem.md`.

## The scan, ranked by value per token

1. `run_files` — the seeds above.
2. `project_instructions` — the first screen of the project's `CLAUDE.md`, `AGENTS.md` and `README.md`, when they exist.
3. `live_runs` — other runs in this project: each `loop.state.json` under the project's `hyperspace/runs/` whose `status` is not `done`, `descoped` or `killed`; goal, node.
4. `initiatives` — the `hyperspace` server's `list_initiatives` (state `planned`, `in-progress` or `paused`).
5. `open_rows` — the `hyperspace` server's `list_work_items` with `state: ["ready", "in-progress", "blocked"]`; names only.
6. `worklog` — the `hyperspace` server's `search_worklog` with `from_date` 14 days ago; summaries. Read at most 1 entry in full.
7. `git_history` — `git log --oneline -20`.
8. `docs` — file names under `docs/`; open only files that match the goal's key terms.

Skip any source the project does not have and leave it out of `sources_read`.

## The report

`grill.report.json`, format `hyperspace.grill_report.v1`; `bin/grill_report.py` is the one place that holds the allowed values and limits. Every key is written, an empty list or `null` included. The smallest valid report (nobody to ask):

```json
{
  "schema": "hyperspace.grill_report.v1",
  "run_id": "<run_id from loop.state.json>",
  "written_at": "<ISO-8601 with offset>",
  "outcome": "no_user",
  "cap": null,
  "verbatim_source": "agent_transcribed",
  "sources_read": ["run_files"],
  "questions": [],
  "self_resolved": [],
  "not_asked": []
}
```

- `outcome`: `completed` (questions asked; `cap` set; 1 to `cap` entries) · `no_gaps` · `skipped` (every `not_asked.reason` is `skipped`) · `no_user` (every reason is `no_user`). A gap below the cap is `below_cap`.
- `sources_read` values: `run_files`, `project_instructions`, `live_runs`, `initiatives`, `open_rows`, `worklog`, `git_history`, `docs`.
- `questions[]`: `id` G1 to G5 in order, `gap_kind` (`assumed_basic`, `unseen_choice`, `cross_system`, `unclear_term`), `question` (at most 300 characters, the card text), `why_asked` (at most 240: what you would guess and what breaks), `evidence` (1 to 3 of `project/relative/path#anchor` or `hyperspace.<tool>(<args>)`), `options` (exactly recommended, alternative, dont_care, in that order, each with `gain_vs_loss`; `default` on `dont_care` only), `answer_ref` (`null`), `verbatim_response`, `response_kind`, `explain_deeper_count`, `summary`, `landed_in` (`run-relative/path#anchor`).
- `self_resolved[]`: `gap`, `gap_kind`, `resolution`, `evidence`, `landed_in`. `not_asked[]`: `gap`, `gap_kind`, `reason`, `assumed` (at most 160), `landed_in`.

## Gap-grill rules

- A question you could answer from the records is a defect, not caution: find it, put it in `self_resolved`.
- No filler. A question without evidence a stranger can open is dropped.
- An over-long entry is rewritten, never cut off.

## Verify

`grill_report.py validate <report>` exits 0; each answer sits at its `landed_in`; the `Problem.md` and `tests.json` edits it caused still validate (`validate_candidate.py`).
