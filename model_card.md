# PawPal+ — Model Card & Responsible AI Reflection

This document is the graded responsible-AI reflection for PawPal+'s two AI features: the RAG-based
`PetCareAssistant` (`ai_assistant.py`) and the agentic `SchedulingAgent` (`agentic_planner.py`).

## What are the limitations or biases in your system?

**Knowledge base coverage and authorship.** `knowledge/*.md` covers dogs, cats, and a general
fallback, written by me (with AI assistance) as reasonable, generic guidelines — not sourced from or
reviewed by a licensed veterinarian. Species outside dog/cat (birds, reptiles, small mammals) fall
back to the thin `general_care.md` file, so suggestions for those pets are far less grounded than for
a dog or cat, even though the system presents them with the same confidence. The guidelines
themselves also default to common breed/age generalizations ("adult dogs typically need 30-60 minutes
of exercise") that may not fit an individual animal's actual health, injuries, or vet-specific
restrictions.

**Retrieval is bag-of-words, not semantic.** `KnowledgeBase` scores relevance by word overlap. It
works well for this small, curated knowledge base, but it can miss content that's relevant in meaning
but doesn't share vocabulary (e.g., a query about "obesity" wouldn't strongly match a chunk about
"weight-related issues" phrased differently) — a real embedding-based retriever wouldn't have this
gap, and would be worth revisiting if the knowledge base grows or gets less curated.

**The RAG guardrail checks format, not real-world correctness.** `_validate_suggestions` guarantees
the model's output *parses* as a valid `Task` (right keys, duration in range, valid priority) — it
has no way to catch a suggestion that's technically well-formed but not actually appropriate for the
pet ("60-minute high-intensity run" for a 12-year-old cat would pass validation). The agentic layer
closes part of this gap by checking real scheduling constraints, but neither layer verifies that a
suggestion is *medically* sound.

**Evaluation scope.** `eval_reliability.py` and the pytest suite verify pipeline behavior (does the
retry recover, does the agent drop gracefully) against **scripted** model responses, not live Gemini
output — see `EVALUATION.md`'s Limitations section. I don't have evidence about how a real Gemini
call's suggestions perform in practice, including how often they'd actually be good pet-care advice.

**General LLM bias.** Whatever biases exist in Gemini's training data carry into this system's
output — e.g. likely skew toward common Western pet-ownership norms and English-language sources,
and no guarantee of consistency between runs given the same pet.

## Could your AI be misused, and how would you prevent that?

The most realistic misuse risk isn't malicious — it's an owner treating AI-suggested "care
guidelines" as authoritative for a pet with a real health problem (e.g., following a suggested
exercise duration for an injured or sick animal instead of consulting a vet). To reduce that risk, I:

- Added a disclaimer directly in the Streamlit UI, next to both AI sections: *"General guidance
  only, not veterinary advice. For a sick, injured, or high-risk pet, talk to a vet before changing
  their care routine."*
- Added an explicit instruction in the RAG system prompt telling the model to suggest only routine
  care tasks (exercise, feeding, grooming, enrichment, routine checkups) and never diagnose a
  condition, recommend medication/dosages, or prescribe treatment for a sick animal — and to fall
  back to something generic ("vet checkup") rather than get specific if the pet's info hints at a
  health concern.

A second, lower-likelihood misuse path: someone could use the suggestion/revision loop to generate
plausible-sounding filler tasks to pad a schedule or bury a real task (like a vet visit) behind
lower-priority AI-generated ones. The mitigation already in place for this is structural rather than
policy-based: nothing from either AI layer is added to the real schedule automatically — the owner
sees every suggested/revised/dropped task and its reasoning, and has to explicitly click "Apply" —
so there's always a human decision point before anything takes effect.

I did **not** implement rate limiting or per-user usage caps on the Gemini calls, since this is a
single-owner local app rather than a shared multi-tenant service; a hosted version of this would need
that before wider release.

## What surprised you while testing your AI's reliability?

The most useful surprise was realizing, while building the reliability evaluation, that the RAG
layer's guardrail and the agentic layer's guardrail check *completely different things* — the RAG
retry only verifies the model's JSON is well-formed, while the agent verifies the suggestion actually
fits the owner's real schedule. I hadn't planned it that way from the start; it became clear only
once I tried to write a single evaluation harness and found I needed genuinely different pass/fail
criteria for each layer. That's part of why the agentic layer exists as a second feature rather than
just a bigger retry budget on the RAG layer.

A second, more mundane surprise: while writing `tests/test_agentic_planner.py`, one test function
(`test_empty_summary_when_no_candidates`) had an unused fixture parameter that caused a `TypeError`
the moment it actually ran — a bug that was invisible just from reading the code, and only surfaced
by executing the test suite. It's a reminder that "the code looks right" and "the code runs
correctly" are different claims, especially for AI-generated code, and only the second one is worth
trusting.

Third: once the guardrails were in place, all 9 of the reliability harness's scenarios passed on the
first run, including the deliberately adversarial ones (prose instead of JSON, an out-of-range
duration, a suggestion that still doesn't fit after one revision). I'd expected at least one to
expose a real dead end. That's a reasonable sign the guardrail design is doing its job for the cases
I thought to test — but exactly because I designed all these cases myself, I'd treat "9/9 passed" as
evidence the pipeline handles the failure modes *I anticipated*, not proof it's robust to whatever a
live model would actually produce.

## Collaboration with AI during this project

This entire final-project layer (RAG assistant, agentic planner, tests, evaluation harness,
documentation) was built collaboratively with Claude across this conversation, starting from the
existing PawPal+ scheduler from Modules 1–3.

**A helpful suggestion:** when asked to pick a core AI feature, Claude recommended RAG specifically
*because* of how the existing codebase was already structured — PawPal+ already had a clean
`Task`/`Scheduler` data layer, so grounding suggestions in retrieved guidelines and returning them as
real `Task` objects was a natural fit rather than a bolt-on. That framing shaped the whole
architecture: both AI layers hand back the same `Task` type the rest of the app already uses, instead
of a separate "AI suggestion" object needing its own display/integration logic. In hindsight this was
the right call — it's why accepted suggestions flow through the existing sorting/conflict/recurrence
logic for free.

**A flawed suggestion:** in the first version of `tests/test_agentic_planner.py`, Claude wrote
`test_empty_summary_when_no_candidates(owner_with_busy_day)` — declaring the `owner_with_busy_day`
fixture as a parameter even though the test body never used it and doesn't need an owner at all. When
I actually ran the tests (via a manual harness, since `pytest` wasn't installable in the sandbox used
to build this), it failed immediately with `TypeError: test_empty_summary_when_no_candidates()
missing 1 required positional argument`. It was a small, easy fix (just drop the parameter), but it's
a concrete example of AI-generated code that looked plausible on read-through and was still wrong —
the kind of mistake that only running the code, not just reading it, would catch.
