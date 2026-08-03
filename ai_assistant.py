"""
AI Care Assistant -- the RAG (Retrieval-Augmented Generation) layer for PawPal+.

Pipeline:
    KnowledgeBase.retrieve(pet)          -> relevant care-guideline chunks
    PetCareAssistant.suggest_tasks(pet)  -> uses those chunks to prompt Gemini,
                                             validates the response against the
                                             Task schema, retries once on
                                             failure, and returns real Task
                                             objects the caller can add to the
                                             Scheduler.

This module is intentionally decoupled from Streamlit/CLI: it returns plain
pawpal_system.Task objects so the AI feature is a first-class part of the
application's data flow, not a side script that just prints text.

Guardrails:
  - every retrieval + generation attempt is logged to logs/ai_interactions.log
  - the model's raw output is never trusted directly: it's parsed as JSON and
    validated field-by-field against the Task schema before anything is
    returned to the caller
  - on invalid/unparsable output, the assistant retries once with the
    validation error fed back to the model (self-check, not just "fail once")
  - network/API errors never crash the caller -- they're caught, logged, and
    surfaced as an AIAssistantError with a human-readable message
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pawpal_system import Pet, Priority, Task

# ---------------------------------------------------------------------------
# Logging setup (guardrail: every AI call leaves a trace)
# ---------------------------------------------------------------------------
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logger = logging.getLogger("pawpal.ai_assistant")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(LOG_DIR / "ai_interactions.log", encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    )
    logger.addHandler(handler)

MAX_GENERATION_ATTEMPTS = 2  # 1 initial try + 1 self-correcting retry
VALID_PRIORITIES = {"low", "medium", "high"}
VALID_FREQUENCIES = {"", "daily", "weekly"}


class AIAssistantError(Exception):
    """Raised when the assistant can't produce a usable suggestion (API error,
    or the model still returns invalid output after a retry). Callers should
    catch this and show the message to the user instead of crashing."""


# ---------------------------------------------------------------------------
# Retrieval: lightweight, dependency-free bag-of-words retriever.
#
# This is a deliberate design choice for a course project: it's fully
# transparent (no embedding API call needed to explain what's happening),
# deterministic, and testable offline without hitting the network. Each
# markdown "##" section in knowledge/ becomes one retrievable chunk.
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[a-z]+")


def _tokenize(text: str) -> Counter:
    return Counter(_WORD_RE.findall(text.lower()))


@dataclass
class Chunk:
    source: str      # filename the chunk came from
    heading: str      # the "## Heading" this chunk falls under
    text: str         # the chunk's body text


class KnowledgeBase:
    """Loads two distinct data sources for retrieval:
      - knowledge/*.md  -- prose care guidelines, split into "## " sections,
        matched by cosine similarity over word-frequency vectors (species-level).
      - knowledge/breed_facts.json -- structured, per-breed facts (exercise
        minute ranges, grooming frequency, breed-specific health notes),
        matched by exact/substring breed-name lookup.

    Combining both is the RAG Enhancement stretch feature: the markdown gives
    general species-level guidance, while the JSON gives precise, breed-
    specific numbers the markdown alone can't (e.g. a Husky's 60-90 minute
    exercise range vs. a Bulldog's 15-30 minute range, even though both are
    "dogs"). See README.md "RAG Enhancement" for a before/after example."""

    def __init__(self, knowledge_dir: str | Path = "knowledge"):
        self.knowledge_dir = Path(knowledge_dir)
        self.chunks: list[Chunk] = []
        self.breed_facts: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        self.chunks = []
        self.breed_facts = {}
        if not self.knowledge_dir.exists():
            logger.warning("Knowledge directory %s does not exist", self.knowledge_dir)
            return
        for path in sorted(self.knowledge_dir.glob("*.md")):
            content = path.read_text(encoding="utf-8")
            sections = re.split(r"(?m)^## ", content)
            for section in sections[1:]:  # sections[0] is the title before the first "## "
                heading, _, body = section.partition("\n")
                body = body.strip()
                if body:
                    self.chunks.append(Chunk(source=path.name, heading=heading.strip(), text=body))

        facts_path = self.knowledge_dir / "breed_facts.json"
        if facts_path.exists():
            try:
                self.breed_facts = {k.lower(): v for k, v in json.loads(facts_path.read_text(encoding="utf-8")).items()}
            except (json.JSONDecodeError, AttributeError) as e:
                logger.warning("Could not load %s: %s", facts_path, e)
                self.breed_facts = {}

    @staticmethod
    def _cosine_similarity(a: Counter, b: Counter) -> float:
        if not a or not b:
            return 0.0
        common = set(a) & set(b)
        dot = sum(a[w] * b[w] for w in common)
        norm_a = math.sqrt(sum(v * v for v in a.values()))
        norm_b = math.sqrt(sum(v * v for v in b.values()))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def retrieve(self, query: str, top_k: int = 4) -> list[Chunk]:
        """Return the top_k chunks most relevant to the query, ranked by
        cosine similarity over word-frequency vectors."""
        query_vec = _tokenize(query)
        scored = [
            (self._cosine_similarity(query_vec, _tokenize(f"{c.heading} {c.text}")), c)
            for c in self.chunks
        ]
        scored = [(score, c) for score, c in scored if score > 0]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [c for _, c in scored[:top_k]]

    def retrieve_for_pet(self, pet: Pet, top_k: int = 4) -> list[Chunk]:
        """Build a retrieval query from the pet's species/breed/age and
        prefer that species' file, falling back to general_care.md."""
        query = f"{pet.species} {pet.breed} age {pet.age} exercise feeding grooming health enrichment"
        species_chunks = [c for c in self.chunks if pet.species.lower() in c.source.lower()]
        pool = species_chunks if species_chunks else self.chunks
        query_vec = _tokenize(query)
        scored = sorted(
            pool,
            key=lambda c: self._cosine_similarity(query_vec, _tokenize(f"{c.heading} {c.text}")),
            reverse=True,
        )
        results = scored[:top_k]
        if len(results) < top_k:
            # top up with general guidance so the model always has fallback context
            general = [c for c in self.chunks if c.source == "general_care.md" and c not in results]
            results += general[: top_k - len(results)]
        return results

    def retrieve_breed_facts(self, pet: Pet) -> dict | None:
        """Look up structured facts for this pet's breed: exact match first,
        then substring match (so "Golden Retriever Mix" still matches
        "golden retriever"). Returns None if the breed isn't in the JSON
        data source -- callers should fall back to the markdown guidelines
        alone in that case. This is the second data source in the RAG
        Enhancement: precise numbers a bag-of-words match over prose can't
        reliably surface."""
        breed = pet.breed.strip().lower()
        if not breed:
            return None
        if breed in self.breed_facts:
            return self.breed_facts[breed]
        for known_breed, facts in self.breed_facts.items():
            if known_breed in breed or breed in known_breed:
                return facts
        return None


# ---------------------------------------------------------------------------
# Generation: Gemini call + strict validation + one self-correcting retry
#
# Two prompt styles are defined below (Fine-Tuning/Specialization stretch):
#   BASELINE_INSTRUCTIONS   -- a plain, unconstrained instruction (what you'd
#                               write with no specialization effort)
#   SPECIALIZED_INSTRUCTIONS -- the same task, but with few-shot examples that
#                               constrain tone and format: every title starts
#                               with an action verb, every "reason" starts
#                               with "Because" and speaks directly to the
#                               owner. suggest_tasks() uses the specialized
#                               version by default. See specialization_demo.py
#                               and README.md "Fine-Tuning/Specialization" for
#                               a measured before/after comparison.
# ---------------------------------------------------------------------------

BASELINE_INSTRUCTIONS = """You are a pet care planning assistant embedded inside the PawPal+ app.
Given care guidelines (retrieved from a knowledge base) and information about one specific pet,
suggest 2 to 4 concrete care tasks for that pet.

Respond with ONLY a JSON array (no prose, no markdown fences). Each element must be an object
with exactly these keys:
  "title": short string, e.g. "Morning walk"
  "duration_minutes": integer between 1 and 240
  "priority": one of "low", "medium", "high"
  "frequency": one of "", "daily", "weekly"   (use "" for a one-off task)
  "reason": one short sentence grounding the suggestion in the guidelines you were given

Base every suggestion on the guidelines provided -- do not invent care advice that contradicts them.
Suggest routine care tasks only (exercise, feeding, grooming, enrichment, routine vet checkups) --
never diagnose a condition, recommend medication or dosages, or suggest a specific treatment for a
sick or injured animal. If the pet's info suggests a health concern, keep the suggestion generic
(e.g. "vet checkup") rather than prescriptive.
"""

SPECIALIZED_INSTRUCTIONS = (
    BASELINE_INSTRUCTIONS
    + """
STYLE (follow exactly -- this is what distinguishes PawPal+'s voice from a generic assistant):
  - "title" always starts with an action verb in imperative form (e.g. "Take", "Brush", "Practice",
    "Schedule", "Play", "Check") -- never a bare noun phrase like "Walk" or "Grooming session".
  - "reason" always starts with the word "Because" and speaks directly to the owner in a warm,
    encouraging tone -- never a detached clinical fragment.

Few-shot examples of the required style:
  BAD:  {"title": "Walk", "reason": "Exercise is important for dogs."}
  GOOD: {"title": "Take a brisk 30-minute walk", "reason": "Because high-energy breeds like this one
         settle in better for the rest of the day after a real chance to burn off energy."}

  BAD:  {"title": "Grooming", "reason": "Prevents mats."}
  GOOD: {"title": "Brush through the coat, focusing on the belly and behind the ears", "reason":
         "Because long-haired cats mat quickly in those spots, and catching it early means no
         painful de-matting later."}
"""
)


def _build_prompt(pet: Pet, chunks: list[Chunk], breed_facts: dict | None = None, style: str = "specialized") -> str:
    instructions = SPECIALIZED_INSTRUCTIONS if style == "specialized" else BASELINE_INSTRUCTIONS
    context = "\n\n".join(f"[{c.source} / {c.heading}]\n{c.text}" for c in chunks)
    facts_section = ""
    if breed_facts:
        facts_section = (
            f"\n\n--- Breed-specific facts for {pet.breed} ---\n"
            f"energy level: {breed_facts.get('energy_level', 'unknown')}\n"
            f"typical daily exercise: {breed_facts.get('typical_daily_exercise_minutes', 'unknown')} minutes\n"
            f"grooming frequency: {breed_facts.get('grooming_frequency', 'unknown')}\n"
            f"notes: {breed_facts.get('notes', '')}\n"
        )
    return (
        f"{instructions}\n\n"
        f"--- Retrieved guidelines ---\n{context}{facts_section}\n\n"
        f"--- Pet ---\n"
        f"name: {pet.name}\nspecies: {pet.species}\nbreed: {pet.breed}\nage: {pet.age}\n"
        f"existing tasks: {[t.title for t in pet.tasks] or 'none'}\n"
    )


def _validate_item(item: dict, index: int | str = 0) -> dict:
    """Validate one suggestion dict against the Task schema. Shared by
    _validate_suggestions (RAG layer) and the agentic revision step, so both
    layers enforce exactly the same rules."""
    if not isinstance(item, dict):
        raise ValueError(f"Item {index} is not a JSON object.")
    missing = {"title", "duration_minutes", "priority", "frequency"} - item.keys()
    if missing:
        raise ValueError(f"Item {index} is missing required keys: {sorted(missing)}")
    if not isinstance(item["title"], str) or not item["title"].strip():
        raise ValueError(f"Item {index}: 'title' must be a non-empty string.")
    if not isinstance(item["duration_minutes"], int) or not (1 <= item["duration_minutes"] <= 240):
        raise ValueError(f"Item {index}: 'duration_minutes' must be an integer between 1 and 240.")
    if item["priority"] not in VALID_PRIORITIES:
        raise ValueError(f"Item {index}: 'priority' must be one of {sorted(VALID_PRIORITIES)}.")
    if item["frequency"] not in VALID_FREQUENCIES:
        raise ValueError(f"Item {index}: 'frequency' must be one of {sorted(VALID_FREQUENCIES)!r}.")
    return item


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    return re.sub(r"^```(json)?|```$", "", cleaned, flags=re.MULTILINE).strip()


def _validate_suggestions(raw: str) -> list[dict]:
    """Parse + validate the model's raw text against the expected schema.
    Raises ValueError with a specific, model-readable message on any problem
    so it can be fed straight back into a retry prompt."""
    cleaned = _strip_json_fences(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ValueError(f"Output was not valid JSON: {e}")

    if not isinstance(data, list) or not data:
        raise ValueError("Output must be a non-empty JSON array of task objects.")

    return [_validate_item(item, i) for i, item in enumerate(data)]


def _task_from_item(item: dict, pet_name: str) -> Task:
    return Task(
        title=item["title"],
        duration_minutes=item["duration_minutes"],
        priority=Priority[item["priority"].upper()],
        pet_name=pet_name,
        is_recurring=bool(item["frequency"]),
        frequency=item["frequency"],
    )


class GeminiClient:
    """Thin wrapper around google-generativeai so the rest of the module
    (and the tests) don't depend on the SDK's exact call shape directly."""

    def __init__(self, model_name: str = "gemini-2.0-flash"):
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise AIAssistantError(
                "GEMINI_API_KEY is not set. Add it to a .env file or your environment "
                "(see README setup steps) to enable AI suggestions."
            )
        try:
            import google.generativeai as genai
        except ImportError as e:
            raise AIAssistantError(
                "google-generativeai is not installed. Run: pip install -r requirements.txt"
            ) from e
        genai.configure(api_key=api_key)
        self._model = genai.GenerativeModel(model_name)

    def generate(self, prompt: str) -> str:
        response = self._model.generate_content(prompt)
        return response.text


class PetCareAssistant:
    """Ties the KnowledgeBase (retrieval) and GeminiClient (generation)
    together, with validation + a self-correcting retry (guardrails)."""

    def __init__(self, knowledge_base: KnowledgeBase | None = None, client: GeminiClient | None = None):
        self.kb = knowledge_base or KnowledgeBase()
        self._client = client  # lazily created if None, so tests can inject a fake

    def _get_client(self) -> GeminiClient:
        if self._client is None:
            self._client = GeminiClient()
        return self._client

    def suggest_tasks(self, pet: Pet, top_k_chunks: int = 4, style: str = "specialized") -> list[Task]:
        """Retrieve guidelines for this pet, ask Gemini for suggestions
        grounded in them, validate, and return real Task objects (not yet
        added to the scheduler -- the caller decides what to keep).

        `style` selects the prompt variant: "specialized" (default) uses
        few-shot examples that constrain tone/format (see
        SPECIALIZED_INSTRUCTIONS); "baseline" uses the plain, unconstrained
        instructions. Exposed mainly for specialization_demo.py's before/
        after comparison -- normal callers should leave this as default."""
        chunks = self.kb.retrieve_for_pet(pet, top_k=top_k_chunks)
        breed_facts = self.kb.retrieve_breed_facts(pet)
        logger.info(
            "Retrieval for pet=%s species=%s -> %d chunk(s), breed_facts=%s: %s",
            pet.name, pet.species, len(chunks), bool(breed_facts), [c.heading for c in chunks],
        )
        if not chunks:
            logger.warning("No knowledge chunks found for pet=%s; proceeding with empty context", pet.name)

        client = self._get_client()
        prompt = _build_prompt(pet, chunks, breed_facts=breed_facts, style=style)
        error_feedback = ""

        for attempt in range(1, MAX_GENERATION_ATTEMPTS + 1):
            full_prompt = prompt + (f"\n\nYour previous response was invalid: {error_feedback}\nFix it and respond again with ONLY the JSON array." if error_feedback else "")
            try:
                raw = client.generate(full_prompt)
            except Exception as e:  # noqa: BLE001 -- guardrail: never let API errors crash the app
                logger.error("Gemini call failed on attempt %d for pet=%s: %s", attempt, pet.name, e)
                raise AIAssistantError(f"AI suggestion failed: {e}") from e

            try:
                validated = _validate_suggestions(raw)
                logger.info(
                    "Attempt %d for pet=%s produced %d valid suggestion(s)",
                    attempt, pet.name, len(validated),
                )
                return [_task_from_item(item, pet.name) for item in validated]
            except ValueError as e:
                logger.warning("Attempt %d for pet=%s failed validation: %s", attempt, pet.name, e)
                error_feedback = str(e)

        raise AIAssistantError(
            f"AI suggestions for {pet.name} failed validation after {MAX_GENERATION_ATTEMPTS} attempts: {error_feedback}"
        )
