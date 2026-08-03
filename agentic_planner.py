"""
Scheduling Agent -- the Agentic Workflow layer for PawPal+.

This is a second, distinct AI feature from the RAG layer in ai_assistant.py.
The RAG layer's self-correcting retry only checks whether the model's output
is *well-formed JSON matching the Task schema*. This agent goes further: it
plans, then actually **acts** on the plan by staging it into a real
Scheduler, **checks** the outcome against real domain constraints (does it
fit the owner's time budget? does it conflict with an existing task?), and
**revises** any suggestion that fails those checks -- a genuine plan -> act
-> check -> revise loop, not just schema validation.

Pipeline (per call to SchedulingAgent.plan_schedule):
    1. PLAN   -- ask PetCareAssistant (RAG) for candidate task suggestions
    2. ACT    -- stage a *copy* of the owner's data, add the candidates, and
                 run the real Scheduler.build_daily_schedule() /
                 detect_conflicts() against it (never touches the real data)
    3. CHECK  -- for each candidate: did it make it into the built schedule?
                 if not, is it a time-budget problem or a conflict?
    4. REVISE -- for anything that failed, ask Gemini to fix just that task
                 (shorter duration / lower priority), re-validate, and loop
                 back to ACT/CHECK, up to MAX_AGENT_ITERATIONS times
    5. Return an AgentPlanResult: accepted / revised / dropped tasks plus a
       plain-language summary, so the caller can see exactly what the agent
       did and why -- nothing is added to the real schedule silently.
"""

from __future__ import annotations

import copy
import json
import logging
from dataclasses import dataclass, field

from ai_assistant import (
    AIAssistantError,
    GeminiClient,
    PetCareAssistant,
    _strip_json_fences,
    _task_from_item,
    _validate_item,
    logger as ai_logger,
)
from pawpal_system import Owner, Pet, Scheduler, Task

logger = logging.getLogger("pawpal.agentic_planner")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    for h in ai_logger.handlers:  # reuse the same log file/handler as the RAG layer
        logger.addHandler(h)

MAX_AGENT_ITERATIONS = 2  # 1 initial attempt + 1 revision pass per failing task


@dataclass
class AgentOutcome:
    """What the agent decided about one candidate task."""

    task: Task
    status: str  # "accepted" | "revised" | "dropped"
    reason: str
    original: Task | None = None  # set when status == "revised"


@dataclass
class AgentPlanResult:
    accepted: list[Task] = field(default_factory=list)
    revised: list[AgentOutcome] = field(default_factory=list)
    dropped: list[AgentOutcome] = field(default_factory=list)
    iterations_used: int = 0
    trace: list[str] = field(default_factory=list)  # step-by-step reasoning trace (Agentic Enhancement)

    def summary(self) -> str:
        lines = []
        if self.accepted:
            lines.append(f"Accepted {len(self.accepted)} task(s) as suggested.")
        if self.revised:
            for o in self.revised:
                lines.append(
                    f"Revised '{o.original.title}': {o.original.duration_minutes}min -> "
                    f"{o.task.duration_minutes}min ({o.reason})."
                )
        if self.dropped:
            for o in self.dropped:
                lines.append(f"Dropped '{o.task.title}': {o.reason}.")
        return " ".join(lines) if lines else "No candidate tasks to plan."

    def trace_transcript(self) -> str:
        """Render the step-by-step reasoning trace as a numbered, readable
        transcript -- see agent_trace_demo.py for a saved, committed example."""
        return "\n".join(f"{i}. {line}" for i, line in enumerate(self.trace, start=1))


_REVISE_INSTRUCTIONS = """You are revising ONE pet-care task that didn't fit into the owner's
daily schedule. Respond with ONLY a single JSON object (no array, no prose, no markdown fences)
with exactly these keys: "title", "duration_minutes" (integer 1-240), "priority" ("low"|"medium"|"high"),
"frequency" (""|"daily"|"weekly"). Keep the same title and frequency unless there's a good reason to
change them. Adjust duration_minutes and/or priority so the task is more likely to fit.
"""


def _revise_task(client: GeminiClient, task: Task, reason: str, available_minutes: int) -> Task:
    prompt = (
        f"{_REVISE_INSTRUCTIONS}\n\n"
        f"Task that didn't fit: title={task.title!r}, duration_minutes={task.duration_minutes}, "
        f"priority={task.priority.name.lower()!r}, frequency={task.frequency!r}\n"
        f"Why it didn't fit: {reason}\n"
        f"Owner's total daily time budget: {available_minutes} minutes.\n"
    )
    raw = client.generate(prompt)
    item = json.loads(_strip_json_fences(raw))
    item = _validate_item(item)
    return _task_from_item(item, task.pet_name)


class SchedulingAgent:
    """Plans, stages, checks, and revises pet-care task suggestions against
    the owner's *real* scheduling constraints, without ever mutating the
    real owner/scheduler until the caller chooses to apply the result."""

    def __init__(self, assistant: PetCareAssistant | None = None, client: GeminiClient | None = None):
        self.assistant = assistant or PetCareAssistant()
        self._client = client

    def _get_client(self) -> GeminiClient:
        if self._client is None:
            self._client = GeminiClient()
        return self._client

    def plan_schedule(self, owner: Owner, pet: Pet, available_minutes: int) -> AgentPlanResult:
        """PLAN candidate tasks via RAG, then ACT/CHECK/REVISE them against a
        staged copy of the owner's real schedule. Returns the final plan;
        nothing is written to `owner` -- the caller adds `result.accepted`
        (and any `result.revised[i].task`) to the real Scheduler itself."""
        candidates = self.assistant.suggest_tasks(pet)
        logger.info("Agent PLAN for pet=%s: %d candidate(s) from RAG", pet.name, len(candidates))

        result = AgentPlanResult()
        result.trace.append(
            f"PLAN: requested RAG suggestions for {pet.name} -> received {len(candidates)} "
            f"candidate(s): {[c.title for c in candidates]}"
        )
        pending: list[tuple[Task, Task | None]] = [(c, None) for c in candidates]  # (current, original)

        for iteration in range(1, MAX_AGENT_ITERATIONS + 1):
            result.iterations_used = iteration
            if not pending:
                break

            # ACT: stage a deep copy of the real owner so we never touch real data,
            # add the current candidates to it, then run the real scheduling logic.
            staged_owner = copy.deepcopy(owner)
            staged_pet = staged_owner.get_pet_by_name(pet.name)
            for current, _ in pending:
                staged_pet.add_task(current)
            staged_scheduler = Scheduler(owner=staged_owner)
            built_schedule = staged_scheduler.build_daily_schedule(available_minutes)
            conflicts = staged_scheduler.detect_conflicts()
            conflicted_ids = {id(a) for a, b in conflicts} | {id(b) for a, b in conflicts}
            scheduled_ids = {id(t) for t in built_schedule}

            n_fit = sum(1 for c, _ in pending if id(c) in scheduled_ids)
            logger.info(
                "Agent ACT/CHECK iteration %d for pet=%s: %d/%d candidate(s) fit the schedule",
                iteration, pet.name, n_fit, len(pending),
            )
            result.trace.append(
                f"ACT (iteration {iteration}): staged {len(pending)} candidate(s) into a copy of "
                f"{pet.name}'s real schedule (existing tasks + candidates), ran "
                f"build_daily_schedule({available_minutes}) and detect_conflicts() against the copy."
            )
            result.trace.append(
                f"CHECK (iteration {iteration}): {n_fit}/{len(pending)} candidate(s) made it into "
                f"the built schedule."
            )

            still_pending: list[tuple[Task, Task | None]] = []
            for current, original in pending:
                if id(current) in scheduled_ids:
                    if original is None:
                        result.accepted.append(current)
                        result.trace.append(f"  -> ACCEPT '{current.title}': fits as suggested, no revision needed.")
                    else:
                        result.revised.append(AgentOutcome(
                            task=current, status="revised",
                            reason=f"shortened to fit the {available_minutes}-minute budget",
                            original=original,
                        ))
                        result.trace.append(
                            f"  -> ACCEPT (after revision) '{current.title}': "
                            f"{original.duration_minutes}min -> {current.duration_minutes}min now fits."
                        )
                    continue

                # CHECK: figure out *why* it didn't make it into the schedule.
                if id(current) in conflicted_ids:
                    reason = "conflicts with another task at the same preferred time"
                else:
                    reason = f"did not fit within the {available_minutes}-minute daily time budget"
                result.trace.append(f"  -> '{current.title}' did NOT fit: {reason}.")

                if iteration < MAX_AGENT_ITERATIONS:
                    # REVISE: ask the model to fix just this task, then re-check next loop.
                    try:
                        client = self._get_client()
                        revised_task = _revise_task(client, current, reason, available_minutes)
                        logger.info(
                            "Agent REVISE for pet=%s: '%s' %dmin -> '%s' %dmin (%s)",
                            pet.name, current.title, current.duration_minutes,
                            revised_task.title, revised_task.duration_minutes, reason,
                        )
                        result.trace.append(
                            f"  REVISE: asked Gemini to fix '{current.title}' ({reason}) -> "
                            f"got '{revised_task.title}', {revised_task.duration_minutes}min, "
                            f"{revised_task.priority.name.lower()} priority. Will re-check next iteration."
                        )
                        still_pending.append((revised_task, original or current))
                    except (AIAssistantError, ValueError, json.JSONDecodeError) as e:
                        logger.warning("Agent REVISE failed for '%s': %s -- dropping instead", current.title, e)
                        result.trace.append(f"  REVISE failed for '{current.title}' ({e}) -> dropping instead.")
                        result.dropped.append(AgentOutcome(task=current, status="dropped", reason=reason))
                else:
                    result.trace.append(f"  -> DROP '{current.title}': iterations exhausted ({reason}).")
                    result.dropped.append(AgentOutcome(task=current, status="dropped", reason=reason))

            pending = still_pending

        logger.info(
            "Agent FINAL for pet=%s: accepted=%d revised=%d dropped=%d (in %d iteration(s))",
            pet.name, len(result.accepted), len(result.revised), len(result.dropped), result.iterations_used,
        )
        result.trace.append(
            f"FINAL: accepted={len(result.accepted)}, revised={len(result.revised)}, "
            f"dropped={len(result.dropped)}, in {result.iterations_used} iteration(s)."
        )
        return result
