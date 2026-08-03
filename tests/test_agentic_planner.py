"""
Tests for agentic_planner.py.

Like test_ai_assistant.py, these run fully offline: no GEMINI_API_KEY or
network access needed. A FakeGeminiClient scripts the RAG suggestion
response and (where relevant) the revision response, so we can exercise the
agent's ACT/CHECK/REVISE loop deterministically against the real Scheduler.
"""

import json

import pytest

from agentic_planner import AgentPlanResult, SchedulingAgent
from ai_assistant import KnowledgeBase, PetCareAssistant
from pawpal_system import Owner, Pet, Priority, Scheduler, Task


class FakeGeminiClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def generate(self, prompt: str) -> str:
        self.calls.append(prompt)
        return self._responses.pop(0)


@pytest.fixture
def owner_with_busy_day():
    """An owner whose dog already has an 80-minute high-priority task, so a
    100-minute budget leaves only 20 minutes of room -- enough to force the
    agent's revision path for anything bigger than that."""
    owner = Owner(name="Jordan", email="jordan@example.com")
    biscuit = Pet(name="Biscuit", species="dog", breed="Husky", age=2)
    owner.add_pet(biscuit)
    scheduler = Scheduler(owner=owner)
    scheduler.add_task(Task(title="Vet checkup", duration_minutes=80, priority=Priority.HIGH, pet_name="Biscuit"))
    return owner, biscuit


def _assistant_with(responses):
    fake = FakeGeminiClient(responses)
    return PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=fake), fake


def test_candidate_that_fits_is_accepted_without_revision(owner_with_busy_day):
    owner, biscuit = owner_with_busy_day
    rag_response = json.dumps([{"title": "Quick play", "duration_minutes": 10, "priority": "low", "frequency": ""}])
    assistant, fake = _assistant_with([rag_response])
    agent = SchedulingAgent(assistant=assistant, client=fake)

    result = agent.plan_schedule(owner, biscuit, available_minutes=100)

    assert [t.title for t in result.accepted] == ["Quick play"]
    assert result.revised == []
    assert result.dropped == []
    assert len(fake.calls) == 1  # only the RAG call, no revision needed


def test_oversized_candidate_gets_revised_and_then_fits(owner_with_busy_day):
    owner, biscuit = owner_with_busy_day
    rag_response = json.dumps([{"title": "Long hike", "duration_minutes": 60, "priority": "medium", "frequency": ""}])
    revise_response = json.dumps({"title": "Long hike", "duration_minutes": 15, "priority": "medium", "frequency": ""})
    assistant, fake = _assistant_with([rag_response, revise_response])
    agent = SchedulingAgent(assistant=assistant, client=fake)

    result = agent.plan_schedule(owner, biscuit, available_minutes=100)

    assert result.accepted == []
    assert len(result.revised) == 1
    assert result.revised[0].original.duration_minutes == 60
    assert result.revised[0].task.duration_minutes == 15
    assert result.dropped == []
    assert len(fake.calls) == 2  # RAG call + one revision call


def test_candidate_still_too_big_after_revision_is_dropped(owner_with_busy_day):
    owner, biscuit = owner_with_busy_day
    rag_response = json.dumps([{"title": "Marathon walk", "duration_minutes": 60, "priority": "low", "frequency": ""}])
    revise_response = json.dumps({"title": "Marathon walk", "duration_minutes": 55, "priority": "low", "frequency": ""})
    assistant, fake = _assistant_with([rag_response, revise_response])
    agent = SchedulingAgent(assistant=assistant, client=fake)

    result = agent.plan_schedule(owner, biscuit, available_minutes=100)

    assert result.accepted == []
    assert result.revised == []
    assert len(result.dropped) == 1
    assert result.dropped[0].task.title == "Marathon walk"
    assert "budget" in result.dropped[0].reason


def test_agent_never_mutates_the_real_owner(owner_with_busy_day):
    owner, biscuit = owner_with_busy_day
    tasks_before = biscuit.task_count()
    rag_response = json.dumps([{"title": "Quick play", "duration_minutes": 10, "priority": "low", "frequency": ""}])
    assistant, fake = _assistant_with([rag_response])
    agent = SchedulingAgent(assistant=assistant, client=fake)

    agent.plan_schedule(owner, biscuit, available_minutes=100)

    assert biscuit.task_count() == tasks_before  # staging never touches the real owner


def test_summary_mentions_every_accepted_revised_and_dropped_task(owner_with_busy_day):
    owner, biscuit = owner_with_busy_day
    rag_response = json.dumps([{"title": "Long hike", "duration_minutes": 60, "priority": "medium", "frequency": ""}])
    revise_response = json.dumps({"title": "Long hike", "duration_minutes": 15, "priority": "medium", "frequency": ""})
    assistant, fake = _assistant_with([rag_response, revise_response])
    agent = SchedulingAgent(assistant=assistant, client=fake)

    result = agent.plan_schedule(owner, biscuit, available_minutes=100)

    assert "Long hike" in result.summary()
    assert "60min" in result.summary() and "15min" in result.summary()


def test_empty_summary_when_no_candidates():
    result = AgentPlanResult()
    assert result.summary() == "No candidate tasks to plan."


# ---------------------------------------------------------------------------
# Agentic Enhancement: structured multi-step reasoning trace
# ---------------------------------------------------------------------------

def test_trace_records_plan_act_check_and_final_steps(owner_with_busy_day):
    owner, biscuit = owner_with_busy_day
    good = json.dumps([{"title": "Quick play", "duration_minutes": 10, "priority": "low", "frequency": ""}])
    assistant, fake = _assistant_with([good])
    agent = SchedulingAgent(assistant=assistant, client=fake)

    result = agent.plan_schedule(owner, biscuit, available_minutes=100)
    transcript = result.trace_transcript()

    assert "PLAN:" in transcript
    assert "ACT (iteration 1)" in transcript
    assert "CHECK (iteration 1)" in transcript
    assert "FINAL:" in transcript
    assert "ACCEPT" in transcript


def test_trace_records_revise_step_when_a_candidate_does_not_fit(owner_with_busy_day):
    owner, biscuit = owner_with_busy_day
    rag_response = json.dumps([{"title": "Long hike", "duration_minutes": 60, "priority": "medium", "frequency": ""}])
    revise_response = json.dumps({"title": "Long hike", "duration_minutes": 15, "priority": "medium", "frequency": ""})
    assistant, fake = _assistant_with([rag_response, revise_response])
    agent = SchedulingAgent(assistant=assistant, client=fake)

    result = agent.plan_schedule(owner, biscuit, available_minutes=100)
    transcript = result.trace_transcript()

    assert "did NOT fit" in transcript
    assert "REVISE:" in transcript
    assert "ACT (iteration 2)" in transcript
    assert "now fits" in transcript
