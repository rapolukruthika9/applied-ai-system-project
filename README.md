# PawPal+ (Final Project)

**PawPal+** is a Streamlit app that helps a pet owner plan care tasks for their pets. The final
project adds two integrated AI features: a retrieval-augmented assistant that suggests new care
tasks, and an agentic planner that stages, checks, and revises those suggestions against the
owner's real schedule before anything is added.

## Scenario

A busy pet owner needs help staying consistent with pet care. PawPal+ helps them:

- Track pet care tasks (walks, feeding, meds, enrichment, grooming, etc.)
- Consider constraints (time available, priority, owner preferences)
- Produce a daily plan and explain why it chose that plan
- Get AI-suggested care tasks for a specific pet, grounded in real care guidelines rather than
  generic chatbot knowledge
- Have an AI agent automatically check whether those suggestions actually fit today's schedule, and
  revise the ones that don't

## Setup

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Enabling the AI Care Assistant (optional but recommended)

The scheduler itself works with no setup. The AI suggestions feature needs a free Gemini API key:

1. Get a free key at https://aistudio.google.com/apikey
2. Copy `.env.example` to `.env`
3. Put your key in `.env`:
   ```
   GEMINI_API_KEY=your_key_here
   ```

If `GEMINI_API_KEY` isn't set, the rest of the app still runs normally — the AI section just shows a
clear error message instead of crashing (see **Guardrails** below), and `main.py`'s AI demo step
prints "Skipped" instead of failing.

### Running it

```bash
streamlit run app.py     # interactive UI
python main.py           # CLI demo (including an AI suggestion step)
pytest                   # full test suite, incl. AI logic -- no API key needed
```

## AI Care Assistant (Retrieval-Augmented Generation)

This is the project's core AI feature. It's implemented in `ai_assistant.py` and is wired directly
into the main application: suggestions come back as real `Task` objects the owner can add straight
into their actual schedule, not text printed off to the side.

**How it works:**

1. **Retrieve** -- `KnowledgeBase` loads `knowledge/*.md` (curated care guidelines by species: dog,
   cat, and a general fallback), splits each file into `##`-headed sections, and scores them against
   the selected pet (species/breed/age) using cosine similarity over word-frequency vectors. This is
   a deliberately transparent, dependency-free retriever -- no embedding API call needed to explain
   what it's doing, and it's fully testable offline.
2. **Augment + Generate** -- the retrieved chunks are inserted into a prompt along with the pet's
   info, and sent to Gemini (`gemini-2.0-flash`) asking for 2-4 concrete task suggestions **grounded
   in the retrieved guidelines**.
3. **Validate (guardrail)** -- the model's raw output is never trusted directly. It's parsed as JSON
   and checked field-by-field against the `Task` schema (title, duration 1-240 min, valid priority,
   valid frequency). If it fails, the assistant retries **once**, feeding the specific validation
   error back into the prompt so the model can self-correct -- a lightweight "check its own work" loop.
   If it still fails, a clear `AIAssistantError` is raised instead of returning garbage.
4. **Integrate** -- in the Streamlit app, the owner picks which suggestions to keep and adds them
   directly to the real `Scheduler`, so accepted suggestions flow through the same sorting, conflict
   detection, and recurrence logic as any manually-entered task.

**Guardrails and logging:**
- Every retrieval + generation attempt (chunks retrieved, attempt number, validation result, errors)
  is logged to `logs/ai_interactions.log` with timestamps.
- API/network failures are caught and surfaced as a readable `AIAssistantError`, never a crash.
- Missing API key or missing `google-generativeai` package produce a specific, actionable error
  message rather than a stack trace.
- `tests/test_ai_assistant.py` tests retrieval and the validation/retry guardrail against a
  `FakeGeminiClient` -- no network access or API key required to run the test suite.

## AI Scheduling Agent (Agentic Workflow)

This is the second AI feature, in `agentic_planner.py`. It's a genuine **plan -> act -> check ->
revise** loop, distinct from the RAG layer's schema-validation retry (which only checks that the
model's JSON is well-formed -- not whether the suggestion actually makes sense in the owner's real
day).

**How it works:**

1. **Plan** -- calls `PetCareAssistant.suggest_tasks()` (the RAG layer) to get candidate tasks for
   a pet.
2. **Act** -- stages a *deep copy* of the owner's real data (never touches the real schedule), adds
   the candidates to it, and runs the actual `Scheduler.build_daily_schedule()` and
   `detect_conflicts()` against that staged copy.
3. **Check** -- for each candidate, did it actually make it into the built schedule? If not, is
   that because it didn't fit the time budget, or because it conflicts with another task?
4. **Revise** -- for anything that failed, asks Gemini to fix just that one task (shorter duration
   or different priority) given the specific reason it failed, then loops back to Act/Check. Runs
   for up to 2 iterations total.
5. Returns an `AgentPlanResult`: which tasks were **accepted** as-is, which were **revised** (with
   before/after and why), and which were **dropped** (with why) -- plus a plain-language summary.
   Nothing is added to the real schedule until the owner clicks "Apply" in the UI (or the caller
   explicitly adds `result.accepted` / the revised tasks in `result.revised`).

**Guardrails and logging:** every Plan/Act/Check/Revise step is logged to the same
`logs/ai_interactions.log`, revision failures (bad JSON, still-invalid output) are caught and the
task is dropped with a reason instead of crashing, and the agent never mutates the real
`Owner`/`Scheduler` -- everything happens on a `copy.deepcopy()`'d staging copy until the caller
applies the result.

`tests/test_agentic_planner.py` covers: a candidate that fits immediately (no revision needed), one
that's revised once and then fits, one that's still too big after revision and gets dropped, and a
check that the real owner's data is never mutated during planning -- all against a
`FakeGeminiClient`, no network or API key required.

## Testing PawPal+

```bash
pytest              # full suite
pytest --cov        # with coverage
```

**`tests/test_pawpal.py`** -- the original scheduler behaviors:
- Basic behaviors (marking a task complete, task counts)
- Sorting correctness (`sort_by_time`, unscheduled tasks last, empty list)
- Conflict detection (overlaps flagged, back-to-back tasks not flagged, zero-task case)
- Recurrence (daily -> +1 day, weekly -> +7 days, one-off -> no follow-up)
- Filtering (by pet, by completion status)
- Validation (`ValueError` for an unknown pet)

**`tests/test_ai_assistant.py`** -- the RAG layer, fully offline:
- Retrieval loads chunks and prefers a pet's own species file, with a general fallback for
  unrecognized species
- Validation accepts well-formed output and rejects invalid JSON, missing fields, out-of-range
  durations, and bad priority/frequency values
- End-to-end suggestion flow against a `FakeGeminiClient`: succeeds on a good response, retries once
  and recovers from a bad response, and raises `AIAssistantError` after exhausting retries

**`tests/test_agentic_planner.py`** -- the agentic layer, also fully offline:
- A candidate that fits the schedule immediately is accepted with no revision call
- An oversized candidate gets revised once and then fits (checks both the revision and that only
  one extra API call was made)
- A candidate that's still too big after revision is dropped with a stated reason
- The real `Owner`/`Pet` data is never mutated during planning (staging only)
- The plan's `summary()` mentions every accepted/revised/dropped task

**Confidence Level:** 4/5 -- core scheduling and both AI layers' guardrail/retry logic are covered,
including edge cases. Not yet covered: `build_daily_schedule`'s behavior when a single task exceeds
the whole time budget, three-or-more-way conflicts, agent behavior across more than 2 iterations,
and a live (non-mocked) integration test against the real Gemini API.

## Features

- **Pet & owner management** -- add multiple pets per owner, each tracking its own care tasks
- **Task creation** -- title, duration, priority, preferred time, optional recurrence (daily/weekly)
- **Sorting** -- by time (`sort_by_time`) or priority-then-time (`sort_tasks`)
- **Filtering** -- by pet, completion status, or both (`filter_tasks`)
- **Conflict warnings** -- overlapping tasks flagged as a warning banner, not a crash
  (`get_conflict_warnings`)
- **Daily recurrence** -- completing a recurring task auto-creates its next occurrence
  (`mark_task_complete`)
- **Daily schedule builder** -- greedily fits the highest-priority, non-conflicting tasks into the
  available time (`build_daily_schedule`)
- **AI Care Assistant (RAG)** -- retrieval-grounded task suggestions per pet, validated and added
  straight into the real schedule (`PetCareAssistant.suggest_tasks`)
- **AI Scheduling Agent (Agentic Workflow)** -- plans suggestions, stages and checks them against
  the real schedule's time budget and conflicts, and automatically revises anything that doesn't
  fit (`SchedulingAgent.plan_schedule`)

## Diagrams

- `diagrams/system_architecture.mmd` -- system-level view: components (retriever, generator/
  validator, agent, human checkpoint, offline evaluator/tester), data flow (input -> RAG -> agentic
  layer -> human review -> real schedule), and where testing/logging sit in the loop.
- `diagrams/uml_final.mmd` -- class-level view of every class and its relationships (as-built).
- `diagrams/uml.mmd` -- earlier design draft, kept for reference.

## Architecture

| Feature | Method(s) | Notes |
|---------|-----------|-------|
| Task sorting | `Scheduler.sort_by_time()`, `Scheduler.sort_tasks()` | Time-only vs. priority-then-time. Unscheduled tasks sort last. |
| Filtering | `Scheduler.filter_tasks(pet_name=..., is_complete=...)` | Either filter is optional. |
| Conflict handling | `Scheduler.detect_conflicts()`, `Scheduler.get_conflict_warnings()` | Raw pairs vs. human-readable strings for the UI/CLI. |
| Recurring tasks | `Task.next_occurrence_date()`, `Scheduler.mark_task_complete()` | `+1 day` (daily) / `+7 days` (weekly). |
| AI suggestions (RAG) | `KnowledgeBase.retrieve_for_pet()`, `PetCareAssistant.suggest_tasks()` | Retrieval -> grounded generation -> schema validation -> one self-correcting retry -> real `Task` objects. |
| AI scheduling agent | `SchedulingAgent.plan_schedule()` | Plan (RAG) -> Act (stage into real `Scheduler`) -> Check (`build_daily_schedule`/`detect_conflicts`) -> Revise (Gemini, up to 2 iterations) -> `AgentPlanResult`. |

## Project Structure

```
app.py                  # Streamlit UI
main.py                 # CLI demo (scheduler + both AI features)
pawpal_system.py        # Owner / Pet / Task / Scheduler (core domain logic)
ai_assistant.py         # KnowledgeBase + PetCareAssistant (RAG layer)
agentic_planner.py      # SchedulingAgent (agentic plan/act/check/revise layer)
knowledge/               # Care-guideline markdown files (retrieval source)
logs/                    # ai_interactions.log written at runtime
tests/                   # pytest suite (scheduler + both AI layers, fully offline)
diagrams/                # uml.mmd (early draft), uml_final.mmd (as-built)
.env.example             # copy to .env and add GEMINI_API_KEY
```

## Demo Walkthrough

1. Add two pets, e.g. "Biscuit" (dog) and "Whiskers" (cat).
2. Add a few tasks across both pets, including one recurring daily task and two tasks scheduled at
   the same time on purpose.
3. In **Tasks**, switch "Sort by" between Time and Priority, and try the pet/status filters.
4. Notice the conflict warning banner naming both overlapping tasks.
5. Click "Mark complete" on the recurring task -- the next occurrence is created automatically.
6. In **AI Care Suggestions**, pick a pet and click "Suggest care tasks" -- review the grounded
   suggestions, uncheck any you don't want, and add the rest straight into the schedule.
7. In **AI Scheduling Agent**, pick a pet and a time budget, then click "Plan & fit tasks with AI
   agent" -- watch it accept, revise, or drop each candidate based on whether it actually fits your
   real schedule, then click "Apply" to add the result.
8. Click "Generate schedule" -- the app builds a plan that fits the time budget, skips the losing
   side of any conflict, and orders remaining tasks by priority (including any AI-added ones).

**Sample CLI output** (`python main.py`, scheduler portion unchanged from prior phase; AI Care
Suggestions section runs if `GEMINI_API_KEY` is set, otherwise prints "Skipped: ..."):

```
Owner: Jordan (2 pets, 5 tasks)

All tasks sorted by time (sort_by_time)
---------------------------------------
  08:00  Morning walk         (30 min, HIGH, Biscuit) [pending] due 2026-07-06
  08:00  Feeding              (10 min, HIGH, Biscuit) [pending]
  09:00  Litter box cleaning  (10 min, MEDIUM, Whiskers) [pending]
  14:00  Vet checkup          (45 min, HIGH, Whiskers) [pending]
  18:00  Playtime             (15 min, LOW, Biscuit) [pending]

Conflict warnings
------------------
  Warning: 'Morning walk' (Biscuit) overlaps with 'Feeding' (Biscuit)

Marked 'Morning walk' complete (was due 2026-07-06).
Next occurrence auto-created: due 2026-07-07, is_complete=False
Owner now has 6 tasks (was 5, now includes the new occurrence).

Today's Schedule (fits in 90 minutes)
-------------------------------------
  08:00  Morning walk         (30 min, HIGH, Biscuit) [done] due 2026-07-06
  14:00  Vet checkup          (45 min, HIGH, Whiskers) [pending]
  09:00  Litter box cleaning  (10 min, MEDIUM, Whiskers) [pending]

AI Care Suggestions (RAG)
--------------------------
  Morning walk         (30 min, HIGH, Biscuit) (daily)
  Brush coat            (10 min, MEDIUM, Biscuit) (weekly)

AI Scheduling Agent (Agentic Workflow)
----------------------------------------
  Revised 'Evening play': 45min -> 20min (shortened to fit the 100-minute budget).
  revised:  Evening play 45min -> 20min
```
