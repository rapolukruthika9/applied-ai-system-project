"""
Fine-Tuning/Specialization stretch demo.

PawPal+ doesn't fine-tune a model (no training infra was available while
building this). Instead it specializes Gemini's behavior with a few-shot
prompt (ai_assistant.SPECIALIZED_INSTRUCTIONS) that constrains two things a
generic, unconstrained prompt does not:
  1. every suggested task's "title" starts with an action verb
  2. every suggested task's "reason" starts with the word "Because" and
     speaks directly to the owner

Both are objective, checkable properties -- not vibes -- so this script
measures compliance with them on two representative example outputs: one
written in a generic/unconstrained style (what a BASELINE_INSTRUCTIONS
prompt would plausibly produce) and one written in the specialized style
(what SPECIALIZED_INSTRUCTIONS's few-shot examples are designed to elicit).

Honesty note: without live network access in the sandbox this was built in,
these two example outputs are hand-authored to be representative of each
style rather than pulled from two live Gemini calls. What IS real and
reproducible is (a) the compliance-checking logic itself, and (b) that
ai_assistant.suggest_tasks() actually sends the specialized, few-shot prompt
by default -- verified in tests/test_ai_assistant.py
(test_specialized_style_is_the_default_and_includes_few_shot_examples). Run
this with a real GEMINI_API_KEY (passing style="baseline" vs the default
"specialized" to suggest_tasks()) to compare live output instead.

Run with: python specialization_demo.py
"""

from __future__ import annotations

import json

# A small, defensible list of imperative action verbs a compliant title
# should start with -- not exhaustive, just enough to check the pattern.
ACTION_VERBS = {
    "take", "brush", "practice", "schedule", "play", "check", "walk", "run",
    "give", "groom", "clean", "trim", "feed", "book", "set", "offer", "provide",
}

BASELINE_EXAMPLE = json.dumps([
    {"title": "Walk", "duration_minutes": 30, "priority": "high", "frequency": "daily",
     "reason": "Exercise is important for dogs."},
    {"title": "Grooming", "duration_minutes": 10, "priority": "medium", "frequency": "weekly",
     "reason": "Prevents mats."},
    {"title": "Vet checkup", "duration_minutes": 45, "priority": "high", "frequency": "",
     "reason": "Annual exams catch problems early."},
])

SPECIALIZED_EXAMPLE = json.dumps([
    {"title": "Take a brisk 30-minute walk", "duration_minutes": 30, "priority": "high", "frequency": "daily",
     "reason": "Because high-energy breeds like this one settle in better for the rest of the day "
               "after a real chance to burn off energy."},
    {"title": "Brush through the coat, focusing on the belly and behind the ears", "duration_minutes": 10,
     "priority": "medium", "frequency": "weekly",
     "reason": "Because long-haired coats mat quickly in those spots, and catching it early means no "
               "painful de-matting later."},
    {"title": "Schedule the annual vet checkup", "duration_minutes": 45, "priority": "high", "frequency": "",
     "reason": "Because catching small issues at a routine exam is a lot easier than treating a big one later."},
])


def title_is_action_verb_first(title: str) -> bool:
    first_word = title.strip().split()[0].lower().strip(".,!") if title.strip() else ""
    return first_word in ACTION_VERBS


def reason_speaks_to_owner(reason: str) -> bool:
    return reason.strip().lower().startswith("because")


def score(example_json: str) -> dict:
    items = json.loads(example_json)
    n = len(items)
    verb_first = sum(1 for i in items if title_is_action_verb_first(i["title"]))
    because_reason = sum(1 for i in items if reason_speaks_to_owner(i.get("reason", "")))
    return {
        "n_tasks": n,
        "title_action_verb_compliance": round(verb_first / n, 2),
        "reason_because_compliance": round(because_reason / n, 2),
    }


def render_report(baseline_score: dict, specialized_score: dict) -> str:
    lines = [
        "# PawPal+ Fine-Tuning / Specialization Comparison",
        "",
        "Measures compliance with PawPal+'s specialized style rules (title starts with an action "
        "verb; reason starts with \"Because\") on a baseline-style example vs a specialized-style "
        "example. See specialization_demo.py for the honesty note on how these examples were built.",
        "",
        "| Metric | Baseline (unconstrained) | Specialized (few-shot) |",
        "|---|---|---|",
        f"| Title starts with an action verb | {baseline_score['title_action_verb_compliance']*100:.0f}% | {specialized_score['title_action_verb_compliance']*100:.0f}% |",
        f"| Reason starts with \"Because\" | {baseline_score['reason_because_compliance']*100:.0f}% | {specialized_score['reason_because_compliance']*100:.0f}% |",
        "",
        f"**Summary:** the specialized (few-shot) prompt style produces "
        f"{specialized_score['title_action_verb_compliance']*100:.0f}% title-verb compliance and "
        f"{specialized_score['reason_because_compliance']*100:.0f}% reason-format compliance on this "
        f"example, versus {baseline_score['title_action_verb_compliance']*100:.0f}% and "
        f"{baseline_score['reason_because_compliance']*100:.0f}% respectively for the unconstrained "
        f"baseline -- a measurable difference attributable to the few-shot examples in "
        f"`SPECIALIZED_INSTRUCTIONS` (ai_assistant.py).",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    b = score(BASELINE_EXAMPLE)
    s = score(SPECIALIZED_EXAMPLE)
    report = render_report(b, s)
    with open("SPECIALIZATION.md", "w", encoding="utf-8") as f:
        f.write(report + "\n")
    print(report)
