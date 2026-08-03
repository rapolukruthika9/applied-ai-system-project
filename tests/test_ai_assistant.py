"""
Tests for ai_assistant.py.

These run fully offline: retrieval is pure local logic, and generation tests
inject a FakeGeminiClient instead of calling the real Gemini API. No
GEMINI_API_KEY or network access is required to run this file, which is what
makes the AI feature reproducibly testable in CI.
"""

import json

import pytest

from ai_assistant import (
    AIAssistantError,
    KnowledgeBase,
    PetCareAssistant,
    _validate_suggestions,
)
from pawpal_system import Pet, Priority


# ---------------------------------------------------------------------------
# Retrieval tests
# ---------------------------------------------------------------------------

def test_knowledge_base_loads_chunks_from_knowledge_dir():
    kb = KnowledgeBase("knowledge")
    assert len(kb.chunks) > 0
    sources = {c.source for c in kb.chunks}
    assert "dog_care.md" in sources
    assert "cat_care.md" in sources


def test_retrieve_for_pet_prefers_matching_species():
    kb = KnowledgeBase("knowledge")
    dog = Pet(name="Rex", species="dog", breed="Husky", age=2)
    results = kb.retrieve_for_pet(dog, top_k=3)
    assert len(results) > 0
    assert all(c.source == "dog_care.md" or c.source == "general_care.md" for c in results)


def test_retrieve_for_pet_falls_back_when_species_unknown():
    kb = KnowledgeBase("knowledge")
    iguana = Pet(name="Spike", species="iguana", breed="Green Iguana", age=4)
    results = kb.retrieve_for_pet(iguana, top_k=3)
    # no iguana-specific file exists, so it should fall back to the full pool
    assert len(results) > 0


def test_retrieve_returns_empty_list_for_empty_knowledge_base(tmp_path):
    kb = KnowledgeBase(tmp_path)  # empty directory, no .md files
    assert kb.retrieve("dog exercise") == []


# ---------------------------------------------------------------------------
# RAG Enhancement: breed_facts.json (second, structured data source)
# ---------------------------------------------------------------------------

def test_breed_facts_loads_from_json():
    kb = KnowledgeBase("knowledge")
    assert len(kb.breed_facts) > 0
    assert "husky" in kb.breed_facts


def test_retrieve_breed_facts_exact_match():
    kb = KnowledgeBase("knowledge")
    pet = Pet(name="Biscuit", species="dog", breed="Husky", age=2)
    facts = kb.retrieve_breed_facts(pet)
    assert facts is not None
    assert facts["typical_daily_exercise_minutes"] == [60, 90]


def test_retrieve_breed_facts_substring_match():
    kb = KnowledgeBase("knowledge")
    pet = Pet(name="Rex", species="dog", breed="Golden Retriever Mix", age=3)
    facts = kb.retrieve_breed_facts(pet)
    assert facts is not None
    assert facts["energy_level"] == "high"


def test_retrieve_breed_facts_returns_none_for_unknown_breed():
    kb = KnowledgeBase("knowledge")
    pet = Pet(name="Spot", species="dog", breed="Beagle", age=4)
    assert kb.retrieve_breed_facts(pet) is None


def test_prompt_includes_breed_facts_section_when_available():
    kb = KnowledgeBase("knowledge")
    pet = Pet(name="Biscuit", species="dog", breed="Husky", age=2)
    chunks = kb.retrieve_for_pet(pet, top_k=2)
    facts = kb.retrieve_breed_facts(pet)
    from ai_assistant import _build_prompt
    prompt = _build_prompt(pet, chunks, breed_facts=facts)
    assert "Breed-specific facts for Husky" in prompt
    assert "60, 90" in prompt or "[60, 90]" in prompt


def test_prompt_omits_breed_facts_section_when_unavailable():
    kb = KnowledgeBase("knowledge")
    pet = Pet(name="Spot", species="dog", breed="Beagle", age=4)
    chunks = kb.retrieve_for_pet(pet, top_k=2)
    from ai_assistant import _build_prompt
    prompt = _build_prompt(pet, chunks, breed_facts=None)
    assert "Breed-specific facts" not in prompt


def test_suggest_tasks_passes_breed_facts_into_the_prompt():
    good = json.dumps([{"title": "Take a run", "duration_minutes": 60, "priority": "high", "frequency": "daily"}])
    fake = FakeGeminiClient([good])
    assistant = PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=fake)
    pet = Pet(name="Biscuit", species="dog", breed="Husky", age=2)

    assistant.suggest_tasks(pet)

    assert "Breed-specific facts for Husky" in fake.calls[0]


# ---------------------------------------------------------------------------
# Fine-Tuning/Specialization: prompt style selection
# ---------------------------------------------------------------------------

def test_specialized_style_is_the_default_and_includes_few_shot_examples():
    good = json.dumps([{"title": "Take a run", "duration_minutes": 60, "priority": "high", "frequency": "daily"}])
    fake = FakeGeminiClient([good])
    assistant = PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=fake)
    pet = Pet(name="Biscuit", species="dog", breed="Husky", age=2)

    assistant.suggest_tasks(pet)  # no style arg -> should default to specialized

    assert "STYLE (follow exactly" in fake.calls[0]
    assert "Few-shot examples" in fake.calls[0]


def test_baseline_style_omits_the_few_shot_style_block():
    good = json.dumps([{"title": "Walk", "duration_minutes": 20, "priority": "high", "frequency": "daily"}])
    fake = FakeGeminiClient([good])
    assistant = PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=fake)
    pet = Pet(name="Biscuit", species="dog", breed="Husky", age=2)

    assistant.suggest_tasks(pet, style="baseline")

    assert "STYLE (follow exactly" not in fake.calls[0]


# ---------------------------------------------------------------------------
# Validation guardrail tests
# ---------------------------------------------------------------------------

def test_validate_suggestions_accepts_well_formed_json():
    raw = json.dumps([
        {"title": "Walk", "duration_minutes": 20, "priority": "high", "frequency": "daily", "reason": "x"}
    ])
    validated = _validate_suggestions(raw)
    assert len(validated) == 1
    assert validated[0]["title"] == "Walk"


def test_validate_suggestions_strips_markdown_fences():
    raw = "```json\n" + json.dumps([
        {"title": "Walk", "duration_minutes": 20, "priority": "high", "frequency": "daily"}
    ]) + "\n```"
    validated = _validate_suggestions(raw)
    assert len(validated) == 1


def test_validate_suggestions_rejects_invalid_json():
    with pytest.raises(ValueError, match="not valid JSON"):
        _validate_suggestions("not json at all")


def test_validate_suggestions_rejects_missing_fields():
    raw = json.dumps([{"title": "Walk", "duration_minutes": 20}])
    with pytest.raises(ValueError, match="missing required keys"):
        _validate_suggestions(raw)


def test_validate_suggestions_rejects_out_of_range_duration():
    raw = json.dumps([
        {"title": "Walk", "duration_minutes": 999, "priority": "high", "frequency": "daily"}
    ])
    with pytest.raises(ValueError, match="duration_minutes"):
        _validate_suggestions(raw)


def test_validate_suggestions_rejects_bad_priority():
    raw = json.dumps([
        {"title": "Walk", "duration_minutes": 20, "priority": "urgent", "frequency": "daily"}
    ])
    with pytest.raises(ValueError, match="priority"):
        _validate_suggestions(raw)


# ---------------------------------------------------------------------------
# End-to-end assistant tests with a fake Gemini client (no network/API key)
# ---------------------------------------------------------------------------

class FakeGeminiClient:
    """Stands in for GeminiClient. `responses` is a list of strings returned
    on successive calls to generate(), so tests can script bad-then-good
    responses to exercise the retry guardrail."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def generate(self, prompt: str) -> str:
        self.calls.append(prompt)
        return self._responses.pop(0)


def test_suggest_tasks_returns_task_objects_on_valid_response():
    good = json.dumps([
        {"title": "Morning walk", "duration_minutes": 30, "priority": "high", "frequency": "daily", "reason": "exercise"},
        {"title": "Brush coat", "duration_minutes": 10, "priority": "medium", "frequency": "weekly", "reason": "grooming"},
    ])
    fake = FakeGeminiClient([good])
    assistant = PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=fake)
    pet = Pet(name="Biscuit", species="dog", breed="Golden Retriever", age=3)

    tasks = assistant.suggest_tasks(pet)

    assert len(tasks) == 2
    assert tasks[0].title == "Morning walk"
    assert tasks[0].priority == Priority.HIGH
    assert tasks[0].pet_name == "Biscuit"
    assert tasks[0].is_recurring is True
    assert len(fake.calls) == 1  # no retry needed


def test_suggest_tasks_retries_once_on_invalid_output_then_succeeds():
    bad = "here are some tasks: walk the dog"  # not JSON at all
    good = json.dumps([
        {"title": "Litter box scoop", "duration_minutes": 5, "priority": "medium", "frequency": "daily"}
    ])
    fake = FakeGeminiClient([bad, good])
    assistant = PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=fake)
    pet = Pet(name="Whiskers", species="cat", breed="Tabby", age=5)

    tasks = assistant.suggest_tasks(pet)

    assert len(tasks) == 1
    assert len(fake.calls) == 2  # first attempt failed, second (retry) succeeded
    # the retry prompt should include feedback about what went wrong
    assert "invalid" in fake.calls[1].lower()


def test_suggest_tasks_raises_ai_assistant_error_after_max_retries():
    fake = FakeGeminiClient(["not json", "still not json"])
    assistant = PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=fake)
    pet = Pet(name="Biscuit", species="dog", breed="Mixed", age=1)

    with pytest.raises(AIAssistantError):
        assistant.suggest_tasks(pet)

    assert len(fake.calls) == 2  # exhausted MAX_GENERATION_ATTEMPTS, didn't loop forever
