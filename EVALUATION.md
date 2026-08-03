# PawPal+ AI Reliability Evaluation

**Summary:** 9 out of 9 reliability checks passed. 4 of 9 scenarios required a guardrail retry/revision call before producing a usable result, and all of them recovered successfully rather than failing silently.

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

## What this measures

Every case above scripts the model's response (via `ScriptedClient`, the same technique `tests/test_ai_assistant.py` and `tests/test_agentic_planner.py` use) so this harness deterministically re-tests the **pipeline's** reliability: does retrieval fall back sensibly, does the validator catch bad output, does the retry/revision guardrail actually recover, does the agent ever mutate real data it shouldn't. Re-running this script always produces the same result.

## Limitations of this evaluation

- This does **not** measure whether a *live* Gemini call's actual suggestions are good pet care advice -- only whether the code around it behaves correctly given a range of responses (well-formed, malformed, oversized, prose-instead-of-JSON). Judging real model output quality would need either live-call human evaluation or a held-out set of real Gemini responses, neither of which was available while building this in an offline sandbox with no network access.
- The agent's revise loop is capped at 2 iterations; this harness doesn't test scenarios with 3+ layered failures.
- All cases here are deterministic and offline. See `logs/ai_interactions.log` after running the real app for a record of live retrieval/generation/check/revise attempts.
