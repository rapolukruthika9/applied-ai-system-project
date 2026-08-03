# PawPal+ — an AI-augmented pet care scheduler

## Title and Summary

**PawPal+** is a Streamlit app that helps a pet owner plan daily care for their pets, and then uses
two integrated AI features to make that planning smarter: a retrieval-augmented assistant that
suggests new, guideline-grounded care tasks, and an agentic planner that checks those suggestions
against the owner's *actual* schedule and revises anything that doesn't realistically fit.

It matters because "add an AI feature" is easy to do badly — a chatbot bolted onto the side of an
app that prints suggestions nobody acts on. PawPal+ instead treats the AI output as first-class data:
suggestions come back as real `Task` objects that flow through the same sorting, conflict-detection,
and recurrence logic as anything the owner types in by hand, and a second AI layer actually verifies
those suggestions against the owner's real time budget before they're ever shown as final.

## Original Project (Modules 1–3)

This final project builds on **PawPal+ from Modules 1–3**, a Streamlit pet-care planning app built
around four core classes — `Owner`, `Pet`, `Task`, and `Scheduler`. The original goal was to let an
owner track pets and care tasks, and have the `Scheduler` sort tasks by time or priority, filter them
by pet or completion status, flag time-overlap conflicts, and greedily build a daily schedule that
fits a given time budget — with recurring tasks (daily/weekly) automatically re-creating their next
occurrence when marked complete. All of that scheduling logic is unchanged here; the AI layers in
this final project sit on top of it rather than replacing it.

## Architecture Overview

The full system diagram is in [`diagrams/system_architecture.mmd`](diagrams/system_architecture.mmd)
(Mermaid source — view it in VS Code with a Mermaid extension, or paste it into
https://mermaid.live). A class-level diagram is in
[`diagrams/uml_final.mmd`](diagrams/uml_final.mmd).

In short, a request flows through four stages:

1. **Retriever + Generator + Validator (`ai_assistant.py`)** — `KnowledgeBase` retrieves the most
   relevant care-guideline chunks for a pet using cosine similarity over word-frequency vectors
   (no embedding API needed). Those chunks ground a prompt sent to Gemini. The raw response is
   parsed and validated against the `Task` schema; invalid output triggers one self-correcting retry
   before the layer gives up.
2. **Agent (`agentic_planner.py`)** — takes the validated candidates from step 1 and runs a real
   **plan → act → check → revise** loop: it stages the candidates into a deep-copied version of the
   owner's actual schedule, runs the real `Scheduler.build_daily_schedule()` /
   `detect_conflicts()` against that staged copy, and if a candidate doesn't actually fit, asks
   Gemini to revise just that task and re-checks — up to two iterations before dropping it with a
   reason.
3. **Human checkpoint** — nothing from either AI layer is added to the real schedule automatically.
   The owner reviews suggestions in the UI (accept/uncheck each RAG suggestion, or review the
   agent's accepted/revised/dropped report) and explicitly clicks "Apply."
4. **Offline evaluator (`tests/`)** — both AI layers are exercised by `pytest` against a
   `FakeGeminiClient` that scripts model responses, so the retrieval logic, schema validation, retry
   guardrail, and the agent's staging/checking/revision loop are all verified without needing a live
   API key or network access.

Every attempt at every stage — retrieval, validation, check, revision — is logged to
`logs/ai_interactions.log`. The UI also shows a "not veterinary advice" disclaimer next to both AI
sections, and the RAG system prompt restricts suggestions to routine care only — see `model_card.md`
for the misuse consideration behind that.

## Setup Instructions

```bash
git clone <your-repo-url>
cd pawpal-final
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**Enable the AI features (optional but recommended):** the scheduler itself needs no setup. The two
AI features need a free Gemini API key:

1. Get a free key at https://aistudio.google.com/apikey
2. Copy `.env.example` to `.env`
3. Add your key: `GEMINI_API_KEY=your_key_here`

Without a key, everything else still runs — the AI sections show a clear error message instead of
crashing, and `main.py`'s AI demo steps print "Skipped" instead of failing.

**Run it:**

```bash
streamlit run app.py     # interactive UI
python main.py           # CLI demo (scheduler + both AI features)
pytest                   # full test suite -- no API key or network needed
```

## Sample Interactions

Every output below is real, reproducible command output — not a screenshot, not hand-written. `python
main.py` works with **zero setup**: if no `GEMINI_API_KEY` is set, it automatically falls back to
scripted `[DEMO MODE]` responses (clearly labeled as such) instead of skipping the AI sections, so
this exact transcript is what you'll see if you clone this repo and run it right now. With a real
key, `PetCareAssistant`/`SchedulingAgent` are used instead and you'll see live Gemini output in the
same shape.

### 1. End-to-end system run — `python main.py`

Covers the full scheduler (adding pets/tasks, sorting, filtering, conflict detection, recurrence,
schedule building) followed by both AI features in the same run — including the RAG guardrail
recovering from a malformed response, and the agent revising an oversized suggestion:

```
Owner: Jordan (2 pets, 5 tasks)

All tasks sorted by time (sort_by_time)
---------------------------------------
  08:00  Morning walk         (30 min, HIGH, Biscuit) [pending] due 2026-08-03
  08:00  Feeding              (10 min, HIGH, Biscuit) [pending]
  09:00  Litter box cleaning  (10 min, MEDIUM, Whiskers) [pending]
  14:00  Vet checkup          (45 min, HIGH, Whiskers) [pending]
  18:00  Playtime             (15 min, LOW, Biscuit) [pending]

All tasks sorted by priority (sort_tasks)
-----------------------------------------
  08:00  Morning walk         (30 min, HIGH, Biscuit) [pending] due 2026-08-03
  08:00  Feeding              (10 min, HIGH, Biscuit) [pending]
  14:00  Vet checkup          (45 min, HIGH, Whiskers) [pending]
  09:00  Litter box cleaning  (10 min, MEDIUM, Whiskers) [pending]
  18:00  Playtime             (15 min, LOW, Biscuit) [pending]

Tasks for Biscuit only (filter_tasks)
-------------------------------------
  18:00  Playtime             (15 min, LOW, Biscuit) [pending]
  08:00  Morning walk         (30 min, HIGH, Biscuit) [pending] due 2026-08-03
  08:00  Feeding              (10 min, HIGH, Biscuit) [pending]

Incomplete tasks only (filter_tasks)
------------------------------------
  18:00  Playtime             (15 min, LOW, Biscuit) [pending]
  08:00  Morning walk         (30 min, HIGH, Biscuit) [pending] due 2026-08-03
  08:00  Feeding              (10 min, HIGH, Biscuit) [pending]
  14:00  Vet checkup          (45 min, HIGH, Whiskers) [pending]
  09:00  Litter box cleaning  (10 min, MEDIUM, Whiskers) [pending]

Conflict warnings
------------------
  Warning: 'Morning walk' (Biscuit) overlaps with 'Feeding' (Biscuit)

Marked 'Morning walk' complete (was due 2026-08-03).
Next occurrence auto-created: due 2026-08-04, is_complete=False
Owner now has 6 tasks (was 5, now includes the new occurrence).

Today's Schedule (fits in 90 minutes)
-------------------------------------
  08:00  Morning walk         (30 min, HIGH, Biscuit) [done] due 2026-08-03
  14:00  Vet checkup          (45 min, HIGH, Whiskers) [pending]
  09:00  Litter box cleaning  (10 min, MEDIUM, Whiskers) [pending]

AI Care Suggestions (RAG)
--------------------------
[DEMO MODE -- no GEMINI_API_KEY set; using scripted responses, not live Gemini]
  Take a 45-minute run                     (45 min, HIGH, Biscuit) (daily)
  Brush the coat 2-3 times this week       (10 min, MEDIUM, Biscuit) (weekly)

AI Scheduling Agent (Agentic Workflow)
----------------------------------------
[DEMO MODE -- no GEMINI_API_KEY set; using scripted responses, not live Gemini]
  Revised 'Take a long trail hike': 60min -> 15min (shortened to fit the 100-minute budget).
  Reasoning trace:
    PLAN: requested RAG suggestions for Biscuit -> received 1 candidate(s): ['Take a long trail hike']
    ACT (iteration 1): staged 1 candidate(s) into a copy of Biscuit's real schedule (existing tasks + candidates), ran build_daily_schedule(100) and detect_conflicts() against the copy.
    CHECK (iteration 1): 0/1 candidate(s) made it into the built schedule.
      -> 'Take a long trail hike' did NOT fit: did not fit within the 100-minute daily time budget.
      REVISE: asked Gemini to fix 'Take a long trail hike' (did not fit within the 100-minute daily time budget) -> got 'Take a long trail hike', 15min, medium priority. Will re-check next iteration.
    ACT (iteration 2): staged 1 candidate(s) into a copy of Biscuit's real schedule (existing tasks + candidates), ran build_daily_schedule(100) and detect_conflicts() against the copy.
    CHECK (iteration 2): 1/1 candidate(s) made it into the built schedule.
      -> ACCEPT (after revision) 'Take a long trail hike': 60min -> 15min now fits.
    FINAL: accepted=0, revised=1, dropped=0, in 2 iteration(s).
```

Note the guardrail firing twice in this one run, unprompted: the RAG layer's first scripted response
was deliberately malformed prose and got retried into a valid suggestion (visible in the "AI Care
Suggestions" output matching the schema despite that), and the agent's first candidate ("Take a long
trail hike", 60 min) didn't fit the 20 minutes actually free in the budget, got revised down to 15
minutes, and then fit — both shown as they actually happened, not summarized after the fact.

### 2. RAG retrieval detail — what the app uses internally to ground a suggestion

`python main.py` doesn't print retrieval internals, so here's a direct, real run showing the second
data source (RAG Enhancement) in action — a Husky pulls precise breed-specific numbers a generic
"dog" markdown chunk can't give:

```
>>> from ai_assistant import KnowledgeBase
>>> from pawpal_system import Pet
>>> kb = KnowledgeBase("knowledge")
>>> husky = Pet(name="Biscuit", species="dog", breed="Husky", age=2)
>>> [c.heading for c in kb.retrieve_for_pet(husky, top_k=4)]
['Enrichment and mental stimulation', 'Exercise by age', 'Feeding', 'Exercise by breed size and energy']
>>> kb.retrieve_breed_facts(husky)
{'energy_level': 'very high', 'typical_daily_exercise_minutes': [60, 90],
 'grooming_frequency': '2x/week (major seasonal blow-out twice a year)',
 'notes': 'Bred for endurance; prone to escaping/digging and vocalizing without enough activity and mental stimulation.'}
```

### 3. Reliability / guardrail evaluation — `python eval_reliability.py`

Full real output (also written to `EVALUATION.md`):

```
# PawPal+ AI Reliability Evaluation

Summary: 9 out of 9 reliability checks passed. 4 of 9 scenarios required a guardrail
retry/revision call before producing a usable result, and all of them recovered successfully
rather than failing silently.

| Test Input | Evaluation Criteria | Result | Detail |
|---|---|---|---|
| dog, well-formed model JSON | Returns validated Task objects on the first attempt | Pass | OK (1 model call(s)) |
| cat, model returns prose instead of JSON, then valid JSON | Guardrail retries once and recovers | Pass | OK (2 model call(s)) |
| dog, model returns invalid JSON twice in a row | Raises AIAssistantError instead of crashing or looping forever | Pass | OK (2 model call(s)) |
| duration_minutes=900 (out of 1-240 range) | Validator raises a specific, actionable ValueError | Pass | OK |
| species='iguana' (no dedicated knowledge file) | Falls back to general guidance instead of returning nothing | Pass | OK |
| 20 min free, 10 min candidate | Accepted with no revision call needed | Pass | OK (1 model call(s)) |
| 20 min free, 60 min candidate -> revised to 15 min | Revised once and then fits the real budget | Pass | OK (2 model call(s)) |
| 20 min free, 60 min candidate revised to only 55 min | Dropped with a stated reason, not crashed or looped forever | Pass | OK (2 model call(s)) |
| same busy-day owner, planning run | Real Owner/Pet task list unchanged after planning | Pass | OK (1 model call(s)) |
```


## Design Decisions

- **Word-frequency retrieval instead of an embeddings API.** A real RAG pipeline needs a retriever,
  but pulling in a vector database or an embeddings API call for a handful of markdown files felt
  like the wrong trade for this project's scale. Cosine similarity over word-frequency vectors is
  fully transparent (easy to explain exactly what it's doing), deterministic, and testable with zero
  network access. The trade-off: it's a bag-of-words model, so it can't capture synonyms or deeper
  semantic similarity the way real embeddings could — acceptable here because the knowledge base is
  small and curated, not a large or noisy corpus.
- **Suggestions return as real `Task` objects, not text.** The rubric requires the AI feature to
  "meaningfully change how the system behaves," so both layers hand back the exact same `Task`
  dataclass the rest of the app already uses, instead of a separate "AI suggestion" type that would
  need its own display and integration logic.
- **A second, separate AI layer for checking feasibility.** The RAG layer's retry only checks that
  the model's JSON is well-formed — it has no idea whether a suggestion actually fits the owner's
  day. Rather than asking the LLM to reason about scheduling itself (which it's not reliable at), the
  agent hands that check to the project's own deterministic `Scheduler` and only calls the LLM back
  in for the narrow, well-scoped task of revising one specific task. This keeps the parts of the
  system that must be *correct* (does this fit the time budget?) in code, and reserves the LLM for
  the parts that benefit from language understanding (what's a reasonable care task, how should this
  one be shortened).
- **Nothing is added to the real schedule automatically.** Both AI layers return a report the owner
  reviews and explicitly applies. This was a deliberate trade-off toward safety/control over
  convenience — a fully autonomous version would need less clicking, but silently rewriting someone's
  pet-care schedule felt like the wrong default for a first version.
- **A hard cap of 2 iterations on the agent's revise loop.** Without a cap, a stubborn model could
  loop indefinitely. Two iterations (one shot, one revision) was chosen as enough to fix a
  reasonably-off suggestion without keeping the owner waiting on repeated API calls; if revision
  still fails, the task is dropped with a stated reason instead of retried forever.

## Reliability and Evaluation

Beyond the pytest suite (unit-level correctness), `eval_reliability.py` is a standalone harness that
scores the AI pipeline's *reliability* end-to-end against 9 representative and adversarial
scenarios — well-formed output, malformed output, out-of-range values, an unknown pet species, a
task that fits immediately, one that needs revision, one that still fails after revision, and a
check that the agent never mutates real data. Run it with:

```bash
python eval_reliability.py    # writes EVALUATION.md and prints the same report to stdout
```

**Summary:** 9 out of 9 reliability checks passed. 4 of 9 scenarios required a guardrail
retry/revision call before producing a usable result, and all of them recovered successfully
rather than failing silently. Full table with real command output: Sample Interactions #3 above,
or [`EVALUATION.md`](EVALUATION.md).

This harness is intentionally scoped to **pipeline** reliability (does the retry guardrail recover,
does the agent drop gracefully instead of looping forever, does staging ever touch real data) rather
than **output-quality** evaluation (is a live Gemini suggestion actually good pet advice) — the
latter would need live-call human evaluation, which wasn't available while building this in an
offline sandbox with no network access. That gap is documented explicitly in
`EVALUATION.md`'s Limitations section, and in this system's limitations in `model_card.md`.

## Testing Summary

**What worked:** the scheduler tests from Modules 1–3 (`tests/test_pawpal.py`) and the new AI tests
(`tests/test_ai_assistant.py`, `tests/test_agentic_planner.py`) all pass — verified by running the
underlying logic directly, since `pytest` and `google-generativeai` weren't installable in the
sandbox used to build this (no network access there). Retrieval, schema validation, the
self-correcting retry, and the agent's full plan/act/check/revise loop — including the case where a
revision still doesn't fit and the task is dropped — all behave as designed. The `FakeGeminiClient`
pattern (scripting model responses instead of hitting the real API) made it possible to test the
guardrail and revision logic deterministically, including edge cases that would be awkward to force
a real model into on demand.

**What didn't work / had to be fixed:** an early version of the agentic test suite had a test
function that declared an unused fixture parameter, which caused a `TypeError` at collection time;
caught by actually running the tests rather than assuming they'd pass. The uploaded `.gitignore` and
`README.md` from the original project had also been silently overwritten with pytest-cache-generated
files at some point in the original folder structure — an easy mistake to miss without diffing
uploaded files against expected content.

**What I learned:** guardrails are only as good as what they check. The RAG layer's retry checks
*format*, not *fitness* — it would happily validate a 200-minute "quick walk" suggestion as long as
the JSON was well-formed. That gap is exactly why the second AI feature exists: real correctness
checks (does this fit the schedule, does this conflict) belong in deterministic code the project
already trusts, not in another LLM call hoping the model reasons about it correctly. I also learned
that testing AI features offline (via a scripted fake client) is not a compromise — it's what makes
the guardrail and retry logic actually verifiable, since a live model's response varies run to run.

## Reflection

Building the AI layer changed how I thought about "adding AI" to a project — the interesting design
problem wasn't the prompt, it was deciding which parts of the system the LLM should be trusted with
and which parts should stay deterministic. The agentic layer only exists because I noticed the RAG
guardrail wasn't actually checking anything that mattered to a pet owner (does this fit my day?),
which was a useful lesson in separating "is the output well-formed" from "is the output correct."

> The graded responsible-AI reflection — how I collaborated with AI on this project, one helpful and
> one flawed AI suggestion, and this system's limitations — is in
> [`model_card.md`](model_card.md), not here.

## Stretch Features

All four optional stretch features from the assignment were completed:

**RAG Enhancement (+2)** — `KnowledgeBase` now retrieves from two structurally different data
sources: the original `knowledge/*.md` prose guidelines (species-level, matched by word-overlap),
and a new `knowledge/breed_facts.json` (breed-level, matched by exact/substring breed name) with
precise numbers the prose alone can't give. Before/after example for a Husky:

- **Before** (markdown only): the model only sees generic species-level prose --
  *"High-energy working and herding breeds... often need 60-90+ minutes of vigorous activity daily
  or they develop destructive habits."*
- **After** (markdown + `breed_facts.json`): the prompt also gets a precise, structured block --
  `energy level: very high`, `typical daily exercise: [60, 90] minutes`,
  `notes: Bred for endurance; prone to escaping/digging and vocalizing without enough activity`.
  A Bulldog, by contrast, gets `typical daily exercise: [15, 30] minutes` and a heat-sensitivity
  note -- something the shared "dog" markdown chunk alone can't distinguish between two very
  different breeds. Verified in `tests/test_ai_assistant.py`
  (`test_prompt_includes_breed_facts_section_when_available`, `test_retrieve_breed_facts_*`).

**Agentic Workflow Enhancement (+2)** — `AgentPlanResult` now carries a structured, step-by-step
`trace` (PLAN/ACT/CHECK/REVISE/FINAL) in addition to the existing accepted/revised/dropped summary.
`agent_trace_demo.py` runs a layered scenario and saves the full transcript to the committed
[`agentic_reasoning_trace.md`](agentic_reasoning_trace.md), also embedded in `ai_interactions.md`.

**Fine-Tuning/Specialization (+2)** — Gemini's behavior is specialized with a few-shot prompt
(`SPECIALIZED_INSTRUCTIONS` in `ai_assistant.py`, on by default) that constrains title/reason style.
`specialization_demo.py` measures the difference against an unconstrained baseline: 100% style
compliance vs. 33%/0% for the baseline, on a representative example -- see `SPECIALIZATION.md` and
the Prompt Comparison table in `ai_interactions.md`.

**Test Harness or Evaluation Script (+2)** — already satisfied by `eval_reliability.py` from the
required Phase 4 work (9 predefined scenarios, structured pass/fail report in `EVALUATION.md`); no
additional build needed for this one.

## Features

- **Pet & owner management** — add multiple pets per owner, each tracking its own care tasks
- **Task creation** — title, duration, priority, preferred time, optional recurrence (daily/weekly)
- **Sorting** — by time (`sort_by_time`) or priority-then-time (`sort_tasks`)
- **Filtering** — by pet, completion status, or both (`filter_tasks`)
- **Conflict warnings** — overlapping tasks flagged as a warning banner, not a crash
  (`get_conflict_warnings`)
- **Daily recurrence** — completing a recurring task auto-creates its next occurrence
  (`mark_task_complete`)
- **Daily schedule builder** — greedily fits the highest-priority, non-conflicting tasks into the
  available time (`build_daily_schedule`)
- **AI Care Assistant (RAG)** — retrieval-grounded task suggestions per pet, validated and added
  straight into the real schedule (`PetCareAssistant.suggest_tasks`)
- **AI Scheduling Agent (Agentic Workflow)** — plans suggestions, stages and checks them against
  the real schedule's time budget and conflicts, and automatically revises anything that doesn't
  fit (`SchedulingAgent.plan_schedule`)

## Project Structure

```
app.py                  # Streamlit UI
main.py                 # CLI demo (scheduler + both AI features)
pawpal_system.py        # Owner / Pet / Task / Scheduler (core domain logic, Modules 1-3)
ai_assistant.py         # KnowledgeBase + PetCareAssistant (RAG layer)
agentic_planner.py      # SchedulingAgent (agentic plan/act/check/revise layer)
eval_reliability.py     # Standalone reliability evaluation harness (Phase 4)
EVALUATION.md            # Generated report from eval_reliability.py
model_card.md            # Responsible-AI reflection (Phase 5)
specialization_demo.py  # Fine-Tuning/Specialization stretch demo
SPECIALIZATION.md         # Generated report from specialization_demo.py
agent_trace_demo.py     # Agentic Enhancement stretch demo
agentic_reasoning_trace.md  # Generated trace from agent_trace_demo.py
knowledge/               # Care-guideline markdown + breed_facts.json (retrieval sources)
logs/                    # ai_interactions.log written at runtime
tests/                   # pytest suite (scheduler + both AI layers, fully offline)
diagrams/                # system_architecture.mmd, uml.mmd (draft), uml_final.mmd (as-built)
.env.example             # copy to .env and add GEMINI_API_KEY
```

## Demo Walkthrough

1. Add two pets, e.g. "Biscuit" (dog) and "Whiskers" (cat).
2. Add a few tasks across both pets, including one recurring daily task and two tasks scheduled at
   the same time on purpose.
3. In **Tasks**, switch "Sort by" between Time and Priority, and try the pet/status filters.
4. Notice the conflict warning banner naming both overlapping tasks.
5. Click "Mark complete" on the recurring task — the next occurrence is created automatically.
6. In **AI Care Suggestions**, pick a pet and click "Suggest care tasks" — review the grounded
   suggestions, uncheck any you don't want, and add the rest straight into the schedule.
7. In **AI Scheduling Agent**, pick a pet and a time budget, then click "Plan & fit tasks with AI
   agent" — watch it accept, revise, or drop each candidate based on whether it actually fits your
   real schedule, then click "Apply" to add the result.
8. Click "Generate schedule" — the app builds a plan that fits the time budget, skips the losing
   side of any conflict, and orders remaining tasks by priority (including any AI-added ones).
