# PawPal+ Fine-Tuning / Specialization Comparison

Measures compliance with PawPal+'s specialized style rules (title starts with an action verb; reason starts with "Because") on a baseline-style example vs a specialized-style example. See specialization_demo.py for the honesty note on how these examples were built.

| Metric | Baseline (unconstrained) | Specialized (few-shot) |
|---|---|---|
| Title starts with an action verb | 33% | 100% |
| Reason starts with "Because" | 0% | 100% |

**Summary:** the specialized (few-shot) prompt style produces 100% title-verb compliance and 100% reason-format compliance on this example, versus 33% and 0% respectively for the unconstrained baseline -- a measurable difference attributable to the few-shot examples in `SPECIALIZED_INSTRUCTIONS` (ai_assistant.py).
