"""
CLI demo for PawPal+.

Phase 4: tasks are added out of order on purpose to prove sort_by_time()
actually sorts, two tasks are scheduled at the same time to prove conflict
warnings fire without crashing, and a recurring task is marked complete to
prove the next occurrence gets created automatically.
"""

from datetime import date
import json
import os

from dotenv import load_dotenv

from ai_assistant import AIAssistantError, KnowledgeBase, PetCareAssistant
from agentic_planner import SchedulingAgent
from pawpal_system import Owner, Pet, Priority, Scheduler, Task, minutes_since_midnight

load_dotenv()


class _DemoClient:
    """Stands in for GeminiClient only when GEMINI_API_KEY isn't set, so
    `python main.py` still produces a complete, readable demonstration of
    both AI features out of the box -- no API key required to see them work.
    Every section that uses this is clearly labeled [DEMO MODE] in the
    output; this is NOT live model output. The first scripted RAG response
    is deliberately malformed to also demonstrate the retry guardrail
    recovering, the same way tests/test_ai_assistant.py does."""

    def __init__(self, responses: list[str]):
        self._responses = list(responses)
        self.calls: list[str] = []

    def generate(self, prompt: str) -> str:
        self.calls.append(prompt)
        return self._responses.pop(0)


def format_time(minutes: int | None) -> str:
    if minutes is None:
        return "unscheduled"
    hours, mins = divmod(minutes, 60)
    return f"{hours:02d}:{mins:02d}"


def print_tasks(title: str, tasks: list[Task]) -> None:
    print(f"\n{title}")
    print("-" * len(title))
    if not tasks:
        print("  (no tasks)")
        return
    for task in tasks:
        status = "done" if task.is_complete else "pending"
        due = f" due {task.due_date}" if task.due_date else ""
        print(
            f"  {format_time(task.preferred_time)}  {task.title:<20} "
            f"({task.duration_minutes} min, {task.priority.name}, {task.pet_name}) "
            f"[{status}]{due}"
        )


def main() -> None:
    owner = Owner(name="Jordan", email="jordan@example.com")
    scheduler = Scheduler(owner=owner)

    biscuit = Pet(name="Biscuit", species="dog", breed="Golden Retriever", age=3)
    whiskers = Pet(name="Whiskers", species="cat", breed="Tabby", age=5)
    owner.add_pet(biscuit)
    owner.add_pet(whiskers)

    today = date.today()

    # Added deliberately out of chronological order to prove sort_by_time() works.
    tasks = [
        Task(
            title="Playtime",
            duration_minutes=15,
            priority=Priority.LOW,
            pet_name="Biscuit",
            preferred_time=minutes_since_midnight("18:00"),
        ),
        Task(
            title="Morning walk",
            duration_minutes=30,
            priority=Priority.HIGH,
            pet_name="Biscuit",
            preferred_time=minutes_since_midnight("08:00"),
            is_recurring=True,
            frequency="daily",
            due_date=today,
        ),
        Task(
            title="Vet checkup",
            duration_minutes=45,
            priority=Priority.HIGH,
            pet_name="Whiskers",
            preferred_time=minutes_since_midnight("14:00"),
        ),
        Task(
            title="Feeding",
            duration_minutes=10,
            priority=Priority.HIGH,
            pet_name="Biscuit",
            preferred_time=minutes_since_midnight("08:00"),  # same time as the walk, on purpose
        ),
        Task(
            title="Litter box cleaning",
            duration_minutes=10,
            priority=Priority.MEDIUM,
            pet_name="Whiskers",
            preferred_time=minutes_since_midnight("09:00"),
        ),
    ]
    for task in tasks:
        scheduler.add_task(task)

    print(f"Owner: {owner.name} ({len(owner.pets)} pets, {len(owner.get_all_tasks())} tasks)")

    # --- Sorting ---
    print_tasks("All tasks sorted by time (sort_by_time)", scheduler.sort_by_time())
    print_tasks("All tasks sorted by priority (sort_tasks)", scheduler.sort_tasks())

    # --- Filtering ---
    print_tasks("Tasks for Biscuit only (filter_tasks)", scheduler.filter_tasks(pet_name="Biscuit"))
    print_tasks(
        "Incomplete tasks only (filter_tasks)",
        scheduler.filter_tasks(is_complete=False),
    )

    # --- Conflict detection (lightweight warnings, no crash) ---
    warnings = scheduler.get_conflict_warnings()
    print("\nConflict warnings")
    print("------------------")
    if warnings:
        for w in warnings:
            print(f"  {w}")
    else:
        print("  (none)")

    # --- Recurring task auto-continuation ---
    morning_walk = tasks[1]
    follow_up = scheduler.mark_task_complete(morning_walk)
    print(f"\nMarked '{morning_walk.title}' complete (was due {morning_walk.due_date}).")
    if follow_up:
        print(f"Next occurrence auto-created: due {follow_up.due_date}, is_complete={follow_up.is_complete}")
    print(f"Owner now has {len(owner.get_all_tasks())} tasks (was 5, now includes the new occurrence).")

    # --- Final schedule ---
    print_tasks("Today's Schedule (fits in 90 minutes)", scheduler.build_daily_schedule(90))

    # --- AI Care Suggestions (RAG) ---
    # Retrieves care guidelines for Biscuit from knowledge/ (including
    # breed_facts.json for Golden Retriever) and asks Gemini for grounded
    # suggestions. If no GEMINI_API_KEY is configured, falls back to a
    # scripted [DEMO MODE] response instead of just skipping, so this script
    # is a complete, reproducible demonstration with zero setup -- including
    # the retry guardrail, since the first scripted response is deliberately
    # malformed.
    print("\nAI Care Suggestions (RAG)")
    print("--------------------------")
    try:
        if os.environ.get("GEMINI_API_KEY"):
            assistant = PetCareAssistant()
        else:
            print("[DEMO MODE -- no GEMINI_API_KEY set; using scripted responses, not live Gemini]")
            demo_client = _DemoClient([
                "Sure! Here are some ideas for Biscuit: a walk and some brushing.",  # malformed -> triggers retry
                json.dumps([
                    {"title": "Take a 45-minute run", "duration_minutes": 45, "priority": "high",
                     "frequency": "daily", "reason": "Because Golden Retrievers need consistent daily "
                     "exercise to avoid the weight gain and joint issues they're prone to."},
                    {"title": "Brush the coat 2-3 times this week", "duration_minutes": 10, "priority": "medium",
                     "frequency": "weekly", "reason": "Because heavy seasonal shedding builds up fast without "
                     "regular brushing."},
                ]),
            ])
            assistant = PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=demo_client)
        suggestions = assistant.suggest_tasks(biscuit)
        for s in suggestions:
            rec = f" ({s.frequency})" if s.is_recurring else ""
            print(f"  {s.title:<40} ({s.duration_minutes} min, {s.priority.name}, {s.pet_name}){rec}")
    except AIAssistantError as e:
        print(f"  Skipped: {e}")

    # --- AI Scheduling Agent (Agentic Workflow) ---
    # Plans candidate tasks (RAG), stages them into a copy of the real
    # schedule, checks whether they actually fit the time budget, and
    # revises anything that doesn't -- a plan/act/check/revise loop. Same
    # [DEMO MODE] fallback as above when no API key is configured.
    print("\nAI Scheduling Agent (Agentic Workflow)")
    print("----------------------------------------")
    try:
        if os.environ.get("GEMINI_API_KEY"):
            agent = SchedulingAgent()
        else:
            print("[DEMO MODE -- no GEMINI_API_KEY set; using scripted responses, not live Gemini]")
            demo_client2 = _DemoClient([
                json.dumps([{"title": "Take a long trail hike", "duration_minutes": 60,
                             "priority": "medium", "frequency": ""}]),  # oversized -> triggers a revision
                json.dumps({"title": "Take a long trail hike", "duration_minutes": 15,
                            "priority": "medium", "frequency": ""}),
            ])
            demo_assistant = PetCareAssistant(knowledge_base=KnowledgeBase("knowledge"), client=demo_client2)
            agent = SchedulingAgent(assistant=demo_assistant, client=demo_client2)
        plan = agent.plan_schedule(owner, biscuit, available_minutes=100)
        print(f"  {plan.summary()}")
        print("  Reasoning trace:")
        for line in plan.trace:
            print(f"    {line}")
    except AIAssistantError as e:
        print(f"  Skipped: {e}")


if __name__ == "__main__":
    main()
