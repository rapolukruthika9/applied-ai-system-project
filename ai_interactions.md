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

| | Option A | Option B |
|-|----------|----------|
| **Model / tool used** | | |
| **Prompt** | | |
| **Response summary** | | |
| **What was useful** | | |
| **Problems noticed** | | |
| **Decision** | | |

**Which approach did you use in your final implementation and why?**

<!-- Your conclusion -->
