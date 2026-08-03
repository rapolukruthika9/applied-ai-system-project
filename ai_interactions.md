# AI Interactions Log

> **Stretch features only.** Only fill in the sections that apply to stretch features you attempted. If you did not attempt a stretch feature, leave its section blank or delete it. This file is not required for the core project.

---

## Agent Workflow (SF7)

> Document your experience using an AI agent (e.g., Cursor Agent, Claude, Copilot) to make multi-step changes autonomously.

**What task did you give the agent?**

Extend the existing PawPal+ project (Owner/Pet/Task/Scheduler + Streamlit UI, from the prior
milestone) into the final project by adding a fully-integrated AI feature meeting the rubric: RAG,
agentic workflow, fine-tuned model, or a reliability/testing system, plus logging/guardrails,
reproducible setup, and clear install steps. After the RAG feature was built, I asked for a second,
distinct AI feature (the rubric asks for at least one) and chose an agentic workflow.

**What did the agent do?**

- Reviewed the existing `pawpal_system.py`, `app.py`, `main.py`, and UML to decide where an AI
  feature would fit without disrupting the working scheduler logic.
- Proposed RAG as the best fit given the project's existing clean data layer, and confirmed the
  choice (and the Gemini API) with me before building.
- Built `ai_assistant.py`: a dependency-free `KnowledgeBase` retriever (cosine similarity over
  word-frequency vectors) over new `knowledge/*.md` care-guideline files, a `GeminiClient` wrapper,
  and a `PetCareAssistant` that retrieves, prompts, validates the model's JSON output against the
  `Task` schema, and retries once with the validation error fed back on failure.
- Added `logging` to a file (`logs/ai_interactions.log`) covering every retrieval and generation
  attempt, success or failure.
- Wrote `tests/test_ai_assistant.py`, using a `FakeGeminiClient` so the retrieval and
  validation/retry guardrail logic is tested offline with no API key or network needed, and
  re-created `tests/test_pawpal.py` (the original scheduler test suite described in the README, not
  present in this upload) so the full suite is runnable.
- Wired the assistant into `app.py` (a new "AI Care Suggestions" section that adds accepted
  suggestions straight into the real `Scheduler`) and into `main.py` (a CLI demo step that skips
  gracefully if no API key is configured).
- Updated `requirements.txt`, added `.env.example`, rewrote `.gitignore` (the uploaded one only
  contained a stray pytest-cache-generated `*`), updated the UML diagram with the new classes, and
  updated the README to document setup and the RAG pipeline.
- Ran the retrieval, validation, and end-to-end (fake-client) logic directly in a sandbox to confirm
  it worked before handing it back, since `pytest` and `google-generativeai` weren't installable in
  that offline sandbox.
- For the second feature, built `agentic_planner.py`: a `SchedulingAgent` that plans candidates via
  the existing RAG assistant, stages them into a `copy.deepcopy()` of the real owner/scheduler (so
  the real data is never touched), runs the actual `build_daily_schedule()`/`detect_conflicts()`
  against that staged copy, and revises anything that doesn't fit by asking Gemini to shorten it and
  re-checking, for up to 2 iterations before dropping a task with a stated reason.
- Refactored a few small pieces of `ai_assistant.py` (`_validate_item`, `_task_from_item`,
  `_strip_json_fences`) out of `suggest_tasks`/`_validate_suggestions` so the agentic layer could
  reuse the exact same validation and Task-construction logic instead of duplicating it.
- Wrote `tests/test_agentic_planner.py` covering: immediate fit (no revision), oversized-then-fixed
  (one revision, then fits), still-too-big-after-revision (dropped), and a check that the real
  owner/pet data is never mutated during planning -- again fully offline via a `FakeGeminiClient`.
- Wired the agent into `app.py` (a new "AI Scheduling Agent" section showing accepted/revised/
  dropped tasks with an "Apply" step) and `main.py` (a CLI demo step, skips gracefully with no key).
- Updated the UML diagram, README, and requirements to document the second feature.

**What did you have to verify or fix manually?**

<!-- Fill in after you run this yourself: e.g., did `pip install -r requirements.txt` succeed
cleanly, did a real Gemini key produce good suggestions, did anything in app.py behave differently
than expected once actually running Streamlit? -->

---

## Prompt Comparison (SF11)

> Compare two different prompts (or two different models) on the same task.

This doubles as the documentation for the **Fine-Tuning/Specialization** stretch feature: rather
than fine-tuning a model (no training infra available while building this), PawPal+ specializes
Gemini's behavior with a few-shot prompt. `specialization_demo.py` measures the difference; run it
with `python specialization_demo.py` to regenerate `SPECIALIZATION.md`.

| | Option A: Baseline | Option B: Specialized (few-shot) |
|-|----------|----------|
| **Model / tool used** | Gemini (`ai_assistant.BASELINE_INSTRUCTIONS`) | Gemini (`ai_assistant.SPECIALIZED_INSTRUCTIONS`) |
| **Prompt** | Plain task instructions: return a JSON array of `{title, duration_minutes, priority, frequency, reason}` -- no style guidance beyond the schema. | The same instructions, plus a `STYLE` block and two few-shot BAD/GOOD examples requiring every `title` to start with an imperative action verb and every `reason` to start with "Because" and speak directly to the owner. |
| **Response summary** | Generic phrasing is schema-valid but stylistically inconsistent: bare-noun titles ("Walk", "Grooming"), clinical/detached reasons ("Exercise is important for dogs."). | Titles read as direct instructions ("Take a brisk 30-minute walk"); reasons read as a warm, owner-facing explanation ("Because high-energy breeds like this one settle in better..."). |
| **What was useful** | Simpler, slightly shorter prompt -- fine if style doesn't matter for a given use case. | Consistent voice across suggestions makes the UI feel like one coherent assistant rather than a raw schema dump; measurably checkable via `specialization_demo.py`. |
| **Problems noticed** | Nothing broken, but output style is unpredictable run-to-run since nothing constrains it. | Longer prompt (more tokens per call); the two few-shot examples add a small fixed cost to every request. |
| **Decision** | Kept as an opt-in `style="baseline"` parameter on `suggest_tasks()`, mainly for this comparison. | Made the default (`style="specialized"`) for real use in `app.py`/`main.py`. |

**Which approach did you use in your final implementation and why?** Specialized (few-shot). The
measured compliance difference on a representative example was stark: baseline scored 33% on
title-verb compliance and 0% on reason-format compliance, vs. 100%/100% for the specialized prompt
(see `SPECIALIZATION.md`). The extra prompt tokens are a small, fixed cost for a consistently
better owner-facing experience.

---

## Agentic Workflow Enhancement (Stretch)

`AgentPlanResult` now carries a structured `trace: list[str]` populated at every PLAN/ACT/CHECK/
REVISE/FINAL step of `SchedulingAgent.plan_schedule()` (see `agentic_planner.py`), not just the
existing accepted/revised/dropped summary. `agent_trace_demo.py` runs a deliberately layered
scenario -- one candidate that fits immediately, one that needs a revision -- so the trace exercises
every step type, and saves the full transcript to the committed file
[`agentic_reasoning_trace.md`](agentic_reasoning_trace.md). The same trace, embedded directly here:

```
1. PLAN: requested RAG suggestions for Biscuit -> received 2 candidate(s): ['Quick play session', 'Long trail hike']
2. ACT (iteration 1): staged 2 candidate(s) into a copy of Biscuit's real schedule (existing tasks + candidates), ran build_daily_schedule(100) and detect_conflicts() against the copy.
3. CHECK (iteration 1): 1/2 candidate(s) made it into the built schedule.
4.   -> ACCEPT 'Quick play session': fits as suggested, no revision needed.
5.   -> 'Long trail hike' did NOT fit: did not fit within the 100-minute daily time budget.
6.   REVISE: asked Gemini to fix 'Long trail hike' (did not fit within the 100-minute daily time budget) -> got 'Long trail hike', 8min, medium priority. Will re-check next iteration.
7. ACT (iteration 2): staged 1 candidate(s) into a copy of Biscuit's real schedule (existing tasks + candidates), ran build_daily_schedule(100) and detect_conflicts() against the copy.
8. CHECK (iteration 2): 1/1 candidate(s) made it into the built schedule.
9.   -> ACCEPT (after revision) 'Long trail hike': 60min -> 8min now fits.
10. FINAL: accepted=1, revised=1, dropped=0, in 2 iteration(s).
```

Run `python agent_trace_demo.py` to regenerate this trace yourself.

---

## Test Harness / Evaluation Script (Stretch)

`eval_reliability.py` (built for the required Phase 4 reliability testing) also satisfies this
stretch feature: it runs the AI pipeline on 9 predefined inputs and prints a structured pass/fail
summary (`EVALUATION.md`). No additional work was needed here -- see `EVALUATION.md` and the
"Reliability and Evaluation" section of `README.md`.
