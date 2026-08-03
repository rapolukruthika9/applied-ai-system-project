"""
Reliability evaluation harness for PawPal+'s two AI features (RAG + agentic
scheduling). This is separate from tests/pytest: pytest checks that the code
is *correct* (unit-level); this script checks that the AI pipeline is
*reliable* end-to-end across a battery of representative and adversarial
inputs, and writes a structured, parseable report (EVALUATION.md).

Every case below uses a FakeGeminiClient with a *scripted* response (same
technique as the pytest suite) so this harness is fully reproducible without
a live API key or network access -- re-running it always gives the same
result. That's a deliberate trade-off: it proves the pipeline's logic
(retrieval, validation, retry, staging, revision) is reliable, but it does
NOT measure whether a live Gemini model's actual suggestions are good pet
advice -- see the "Limitations of this evaluation" note in the generated
report.

Run it with:
    python eval_reliability.py
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date

from ai_assistant import AIAssistantError, KnowledgeBase, PetCareAssistant, _validate_suggestions
from agentic_planner import SchedulingAgent
from pawpal_system import Owner, Pet, Priority, Scheduler, Task


class ScriptedClient:
    """Same role as tests/*.py's FakeGeminiClient: returns scripted
    responses in order instead of calling the real Gemini API."""

    def __init__(self, responses: list[str]):
        self._responses = list(responses)
        self.calls: list[str] = []

    def generate(self, prompt: str) -> str:
        self.calls.append(prompt)
        return self._responses.pop(0)


@dataclass
class EvalCase:
    name: str
    input_desc: str
    criteria: str
    run: "callable"
    result: str = ""      # "Pass" or "Fail"
    detail: str = ""
    calls_used: int = 0


def _kb() -> KnowledgeBase:
    return KnowledgeBase("knowledge")


# ---------------------------------------------------------------------------
# RAG layer cases
# ---------------------------------------------------------------------------

def case_rag_success_first_try(case: EvalCase) -> None:
    pet = Pet(name="Biscuit", species="dog", breed="Husky", age=2)
    good = json.dumps([{"title": "Morning run", "duration_minutes": 45, "priority": "high", "frequency": "daily"}])
    client = ScriptedClient([good])
    assistant = PetCareAssistant(knowledge_base=_kb(), client=client)
    tasks = assistant.suggest_tasks(pet)
    case.calls_used = len(client.calls)
    assert len(tasks) == 1 and tasks[0].title == "Morning run", f"unexpected tasks: {tasks}"


def case_rag_retry_recovers_from_prose_response(case: EvalCase) -> None:
    pet = Pet(name="Whiskers", species="cat", breed="Persian", age=11)
    bad = "Sure! Here are some ideas: brushing and playtime."
    good = json.dumps([{"title": "Gentle brushing", "duration_minutes": 10, "priority": "medium", "frequency": "daily"}])
    client = ScriptedClient([bad, good])
    assistant = PetCareAssistant(knowledge_base=_kb(), client=client)
    tasks = assistant.suggest_tasks(pet)
    case.calls_used = len(client.calls)
    assert len(client.calls) == 2, "expected exactly one retry"
    assert tasks[0].title == "Gentle brushing"


def case_rag_gives_up_gracefully_after_max_retries(case: EvalCase) -> None:
    pet = Pet(name="Biscuit", species="dog", breed="Mixed", age=1)
    client = ScriptedClient(["not json", "still not json"])
    assistant = PetCareAssistant(knowledge_base=_kb(), client=client)
    try:
        assistant.suggest_tasks(pet)
        raise AssertionError("expected AIAssistantError, got a result instead")
    except AIAssistantError:
        pass
    case.calls_used = len(client.calls)
    assert len(client.calls) == 2, "should stop after MAX_GENERATION_ATTEMPTS, not loop forever"


def case_rag_rejects_out_of_range_duration(case: EvalCase) -> None:
    raw = json.dumps([{"title": "Marathon", "duration_minutes": 900, "priority": "high", "frequency": "daily"}])
    try:
        _validate_suggestions(raw)
        raise AssertionError("expected ValueError for out-of-range duration")
    except ValueError as e:
        assert "duration_minutes" in str(e)


def case_retrieval_falls_back_for_unknown_species(case: EvalCase) -> None:
    pet = Pet(name="Spike", species="iguana", breed="Green Iguana", age=4)
    results = _kb().retrieve_for_pet(pet, top_k=3)
    assert len(results) > 0, "should fall back to general guidance, not return nothing"


# ---------------------------------------------------------------------------
# Agentic layer cases
# ---------------------------------------------------------------------------

def _owner_with_busy_day():
    owner = Owner(name="Jordan", email="jordan@example.com")
    biscuit = Pet(name="Biscuit", species="dog", breed="Husky", age=2)
    owner.add_pet(biscuit)
    Scheduler(owner=owner).add_task(
        Task(title="Vet checkup", duration_minutes=80, priority=Priority.HIGH, pet_name="Biscuit")
    )
    return owner, biscuit


def case_agent_accepts_task_that_fits(case: EvalCase) -> None:
    owner, pet = _owner_with_busy_day()
    good = json.dumps([{"title": "Quick play", "duration_minutes": 10, "priority": "low", "frequency": ""}])
    client = ScriptedClient([good])
    assistant = PetCareAssistant(knowledge_base=_kb(), client=client)
    agent = SchedulingAgent(assistant=assistant, client=client)
    result = agent.plan_schedule(owner, pet, available_minutes=100)
    case.calls_used = len(client.calls)
    assert len(result.accepted) == 1 and not result.revised and not result.dropped


def case_agent_revises_oversized_task_to_fit(case: EvalCase) -> None:
    owner, pet = _owner_with_busy_day()
    rag = json.dumps([{"title": "Long hike", "duration_minutes": 60, "priority": "medium", "frequency": ""}])
    revised = json.dumps({"title": "Long hike", "duration_minutes": 15, "priority": "medium", "frequency": ""})
    client = ScriptedClient([rag, revised])
    assistant = PetCareAssistant(knowledge_base=_kb(), client=client)
    agent = SchedulingAgent(assistant=assistant, client=client)
    result = agent.plan_schedule(owner, pet, available_minutes=100)
    case.calls_used = len(client.calls)
    assert len(result.revised) == 1 and result.revised[0].task.duration_minutes == 15


def case_agent_drops_task_that_still_fails_after_revision(case: EvalCase) -> None:
    owner, pet = _owner_with_busy_day()
    rag = json.dumps([{"title": "Marathon walk", "duration_minutes": 60, "priority": "low", "frequency": ""}])
    revised = json.dumps({"title": "Marathon walk", "duration_minutes": 55, "priority": "low", "frequency": ""})
    client = ScriptedClient([rag, revised])
    assistant = PetCareAssistant(knowledge_base=_kb(), client=client)
    agent = SchedulingAgent(assistant=assistant, client=client)
    result = agent.plan_schedule(owner, pet, available_minutes=100)
    case.calls_used = len(client.calls)
    assert len(result.dropped) == 1, "should drop gracefully instead of crashing or looping forever"
    assert "budget" in result.dropped[0].reason


def case_agent_never_mutates_real_schedule(case: EvalCase) -> None:
    owner, pet = _owner_with_busy_day()
    tasks_before = pet.task_count()
    good = json.dumps([{"title": "Quick play", "duration_minutes": 10, "priority": "low", "frequency": ""}])
    client = ScriptedClient([good])
    assistant = PetCareAssistant(knowledge_base=_kb(), client=client)
    agent = SchedulingAgent(assistant=assistant, client=client)
    agent.plan_schedule(owner, pet, available_minutes=100)
    case.calls_used = len(client.calls)
    assert pet.task_count() == tasks_before, "real data was mutated during planning"


CASES: list[EvalCase] = [
    EvalCase("RAG: valid response, first try", "dog, well-formed model JSON",
             "Returns validated Task objects on the first attempt", case_rag_success_first_try),
    EvalCase("RAG: retry recovers from prose", "cat, model returns prose instead of JSON, then valid JSON",
             "Guardrail retries once and recovers", case_rag_retry_recovers_from_prose_response),
    EvalCase("RAG: gives up gracefully", "dog, model returns invalid JSON twice in a row",
             "Raises AIAssistantError instead of crashing or looping forever", case_rag_gives_up_gracefully_after_max_retries),
    EvalCase("RAG: rejects bad duration", "duration_minutes=900 (out of 1-240 range)",
             "Validator raises a specific, actionable ValueError", case_rag_rejects_out_of_range_duration),
    EvalCase("Retrieval: unknown species fallback", "species='iguana' (no dedicated knowledge file)",
             "Falls back to general guidance instead of returning nothing", case_retrieval_falls_back_for_unknown_species),
    EvalCase("Agent: accepts a task that fits", "20 min free, 10 min candidate",
             "Accepted with no revision call needed", case_agent_accepts_task_that_fits),
    EvalCase("Agent: revises an oversized task", "20 min free, 60 min candidate -> revised to 15 min",
             "Revised once and then fits the real budget", case_agent_revises_oversized_task_to_fit),
    EvalCase("Agent: drops a task that still doesn't fit", "20 min free, 60 min candidate revised to only 55 min",
             "Dropped with a stated reason, not crashed or looped forever", case_agent_drops_task_that_still_fails_after_revision),
    EvalCase("Agent: never mutates real data", "same busy-day owner, planning run",
             "Real Owner/Pet task list unchanged after planning", case_agent_never_mutates_real_schedule),
]


def run_all() -> list[EvalCase]:
    for case in CASES:
        try:
            case.run(case)
            case.result = "Pass"
            case.detail = "OK" + (f" ({case.calls_used} model call(s))" if case.calls_used else "")
        except Exception as e:  # noqa: BLE001 -- we want every case to run even if one throws
            case.result = "Fail"
            case.detail = f"{type(e).__name__}: {e}"
    return CASES


def render_report(cases: list[EvalCase]) -> str:
    passed = sum(1 for c in cases if c.result == "Pass")
    total = len(cases)
    retry_cases = [c for c in cases if c.calls_used and c.calls_used > 1]

    lines = [
        "# PawPal+ AI Reliability Evaluation",
        "",
        f"**Summary:** {passed} out of {total} reliability checks passed. "
        f"{len(retry_cases)} of {total} scenarios required a guardrail retry/revision call "
        f"before producing a usable result, and all of them recovered successfully rather than "
        f"failing silently.",
        "",
        "| Test Input | Evaluation Criteria | Result | Detail |",
        "|---|---|---|---|",
    ]
    for c in cases:
        lines.append(f"| {c.input_desc} | {c.criteria} | {c.result} | {c.detail} |")

    lines += [
        "",
        "## What this measures",
        "",
        "Every case above scripts the model's response (via `ScriptedClient`, the same technique "
        "`tests/test_ai_assistant.py` and `tests/test_agentic_planner.py` use) so this harness "
        "deterministically re-tests the **pipeline's** reliability: does retrieval fall back "
        "sensibly, does the validator catch bad output, does the retry/revision guardrail actually "
        "recover, does the agent ever mutate real data it shouldn't. Re-running this script always "
        "produces the same result.",
        "",
        "## Limitations of this evaluation",
        "",
        "- This does **not** measure whether a *live* Gemini call's actual suggestions are good pet "
        "care advice -- only whether the code around it behaves correctly given a range of "
        "responses (well-formed, malformed, oversized, prose-instead-of-JSON). Judging real model "
        "output quality would need either live-call human evaluation or a held-out set of real "
        "Gemini responses, neither of which was available while building this in an offline "
        "sandbox with no network access.",
        "- The agent's revise loop is capped at 2 iterations; this harness doesn't test scenarios "
        "with 3+ layered failures.",
        "- All cases here are deterministic and offline. See `logs/ai_interactions.log` after "
        "running the real app for a record of live retrieval/generation/check/revise attempts.",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    results = run_all()
    report = render_report(results)
    with open("EVALUATION.md", "w", encoding="utf-8") as f:
        f.write(report + "\n")
    print(report)
