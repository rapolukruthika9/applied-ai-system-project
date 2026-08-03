from datetime import date

import streamlit as st
from dotenv import load_dotenv

from ai_assistant import AIAssistantError, PetCareAssistant
from agentic_planner import SchedulingAgent
from pawpal_system import Owner, Pet, Priority, Scheduler, Task, minutes_since_midnight

load_dotenv()

st.set_page_config(page_title="PawPal+", page_icon="🐾", layout="centered")

st.title("🐾 PawPal+")

st.markdown(
    """
**PawPal+** is a pet care planning assistant. Add your pets, add care tasks for
them, and generate a prioritized daily schedule. The scheduler sorts by time
or priority, filters by pet or completion status, flags overlapping tasks,
and automatically re-creates recurring tasks when you complete them.
"""
)

# ---------------------------------------------------------------------------
# Application "memory" via st.session_state
# ---------------------------------------------------------------------------
if "owner" not in st.session_state:
    st.session_state.owner = Owner(name="Jordan", email="jordan@example.com")

if "scheduler" not in st.session_state:
    st.session_state.scheduler = Scheduler(owner=st.session_state.owner)

if "assistant" not in st.session_state:
    st.session_state.assistant = PetCareAssistant()

if "agent" not in st.session_state:
    st.session_state.agent = SchedulingAgent(assistant=st.session_state.assistant)

if "ai_suggestions" not in st.session_state:
    st.session_state.ai_suggestions = {}  # pet name -> list[Task]

if "agent_plan" not in st.session_state:
    st.session_state.agent_plan = {}  # pet name -> AgentPlanResult

owner: Owner = st.session_state.owner
scheduler: Scheduler = st.session_state.scheduler
assistant: PetCareAssistant = st.session_state.assistant
agent: SchedulingAgent = st.session_state.agent

st.divider()

# ---------------------------------------------------------------------------
# Owner info
# ---------------------------------------------------------------------------
st.subheader("Owner")
col1, col2 = st.columns(2)
with col1:
    owner.name = st.text_input("Owner name", value=owner.name)
with col2:
    owner.email = st.text_input("Owner email", value=owner.email)

st.divider()

# ---------------------------------------------------------------------------
# Add a pet -> Owner.add_pet()
# ---------------------------------------------------------------------------
st.subheader("Add a Pet")

with st.form("add_pet_form", clear_on_submit=True):
    pcol1, pcol2, pcol3, pcol4 = st.columns(4)
    with pcol1:
        new_pet_name = st.text_input("Pet name", value="")
    with pcol2:
        new_species = st.selectbox("Species", ["dog", "cat", "other"])
    with pcol3:
        new_breed = st.text_input("Breed", value="")
    with pcol4:
        new_age = st.number_input("Age", min_value=0, max_value=40, value=1)

    submitted_pet = st.form_submit_button("Add pet")
    if submitted_pet:
        if not new_pet_name.strip():
            st.error("Pet name can't be empty.")
        elif owner.get_pet_by_name(new_pet_name) is not None:
            st.error(f"A pet named '{new_pet_name}' already exists.")
        else:
            owner.add_pet(
                Pet(name=new_pet_name, species=new_species, breed=new_breed, age=int(new_age))
            )
            st.success(f"Added {new_pet_name}!")

if owner.pets:
    st.table(
        [
            {"name": p.name, "species": p.species, "breed": p.breed, "age": p.age, "tasks": p.task_count()}
            for p in owner.pets
        ]
    )
else:
    st.info("No pets yet. Add one above.")

st.divider()

# ---------------------------------------------------------------------------
# Add a task -> Scheduler.add_task()
# ---------------------------------------------------------------------------
st.subheader("Add a Task")

if not owner.pets:
    st.info("Add a pet first before scheduling tasks for them.")
else:
    with st.form("add_task_form", clear_on_submit=True):
        tcol1, tcol2, tcol3 = st.columns(3)
        with tcol1:
            task_title = st.text_input("Task title", value="Morning walk")
        with tcol2:
            duration = st.number_input("Duration (minutes)", min_value=1, max_value=240, value=20)
        with tcol3:
            priority_label = st.selectbox("Priority", ["low", "medium", "high"], index=2)

        tcol4, tcol5 = st.columns(2)
        with tcol4:
            task_pet_name = st.selectbox("Pet", [p.name for p in owner.pets])
        with tcol5:
            task_time = st.time_input("Preferred time", value=None)

        rcol1, rcol2 = st.columns(2)
        with rcol1:
            recurring = st.checkbox("Recurring task")
        with rcol2:
            frequency = st.selectbox("Frequency", ["daily", "weekly"], disabled=not recurring)

        submitted_task = st.form_submit_button("Add task")
        if submitted_task:
            preferred_minutes = None
            if task_time is not None:
                preferred_minutes = minutes_since_midnight(
                    f"{task_time.hour:02d}:{task_time.minute:02d}"
                )
            new_task = Task(
                title=task_title,
                duration_minutes=int(duration),
                priority=Priority[priority_label.upper()],
                pet_name=task_pet_name,
                preferred_time=preferred_minutes,
                is_recurring=recurring,
                frequency=frequency if recurring else "",
                due_date=date.today() if recurring else None,
            )
            try:
                scheduler.add_task(new_task)
                st.success(f"Added '{task_title}' for {task_pet_name}!")
            except ValueError as e:
                st.error(str(e))

st.divider()

# ---------------------------------------------------------------------------
# Task list: sorting + filtering + conflict warnings + mark complete
# ---------------------------------------------------------------------------
st.subheader("Tasks")

if not owner.get_all_tasks():
    st.info("No tasks yet. Add one above.")
else:
    fcol1, fcol2, fcol3 = st.columns(3)
    with fcol1:
        pet_filter = st.selectbox("Filter by pet", ["All"] + [p.name for p in owner.pets])
    with fcol2:
        status_filter = st.selectbox("Filter by status", ["All", "Pending", "Complete"])
    with fcol3:
        sort_mode = st.selectbox("Sort by", ["Time", "Priority"])

    # Scheduler.filter_tasks() does the actual filtering; None means "don't filter on this"
    is_complete_filter = {"All": None, "Pending": False, "Complete": True}[status_filter]
    filtered = scheduler.filter_tasks(
        pet_name=None if pet_filter == "All" else pet_filter,
        is_complete=is_complete_filter,
    )
    # Sort the filtered set using the same ordering the Scheduler would use
    ordering = {t.title: i for i, t in enumerate(
        scheduler.sort_by_time() if sort_mode == "Time" else scheduler.sort_tasks()
    )}
    filtered.sort(key=lambda t: ordering.get(t.title, len(ordering)))

    # Conflict warnings, shown prominently so a pet owner notices before their day starts
    warnings = scheduler.get_conflict_warnings()
    for w in warnings:
        st.warning(w)

    for i, task in enumerate(filtered):
        time_str = (
            f"{task.preferred_time // 60:02d}:{task.preferred_time % 60:02d}"
            if task.preferred_time is not None
            else "unscheduled"
        )
        rec_str = f" ({task.frequency})" if task.is_recurring else ""
        row1, row2, row3 = st.columns([3, 1, 1])
        with row1:
            label = f"**{time_str}** — {task.title} ({task.duration_minutes} min, {task.priority.name}, {task.pet_name}){rec_str}"
            if task.is_complete:
                st.markdown(f"~~{label}~~")
            else:
                st.markdown(label)
        with row2:
            if not task.is_complete:
                if st.button("Mark complete", key=f"complete_{i}_{task.title}"):
                    follow_up = scheduler.mark_task_complete(task)
                    if follow_up:
                        st.success(f"Done! Next occurrence created for {follow_up.due_date}.")
                    else:
                        st.success("Marked complete!")
                    st.rerun()
        with row3:
            st.write("✅ done" if task.is_complete else "⏳ pending")

st.divider()

# ---------------------------------------------------------------------------
# AI Care Suggestions (RAG) -> PetCareAssistant.suggest_tasks()
#
# Retrieves care guidelines relevant to the selected pet from knowledge/,
# grounds a Gemini call in that retrieved context, validates the model's
# output against the Task schema (retrying once on failure), and lets the
# owner add any suggestion straight into the real schedule.
# ---------------------------------------------------------------------------
st.subheader("🤖 AI Care Suggestions")
st.caption(
    "Retrieval-augmented suggestions: grounded in the care guidelines in `knowledge/`, "
    "not just the model's general knowledge. Requires a `GEMINI_API_KEY` (see README)."
)
st.caption(
    "⚠️ General guidance only, not veterinary advice. For a sick, injured, or high-risk pet, "
    "talk to a vet before changing their care routine."
)

if not owner.pets:
    st.info("Add a pet first to get AI-suggested care tasks.")
else:
    ai_pet_name = st.selectbox("Get suggestions for", [p.name for p in owner.pets], key="ai_pet_select")
    if st.button("Suggest care tasks"):
        pet = owner.get_pet_by_name(ai_pet_name)
        with st.spinner("Retrieving guidelines and asking Gemini..."):
            try:
                suggestions = assistant.suggest_tasks(pet)
                st.session_state.ai_suggestions[ai_pet_name] = suggestions
            except AIAssistantError as e:
                st.error(str(e))
                st.session_state.ai_suggestions[ai_pet_name] = []

    pet_suggestions = st.session_state.ai_suggestions.get(ai_pet_name, [])
    if pet_suggestions:
        st.write(f"Suggested tasks for **{ai_pet_name}**:")
        selected = []
        for i, sugg in enumerate(pet_suggestions):
            rec = f" ({sugg.frequency})" if sugg.is_recurring else ""
            checked = st.checkbox(
                f"{sugg.title} — {sugg.duration_minutes} min, {sugg.priority.name}{rec}",
                value=True,
                key=f"ai_sugg_{ai_pet_name}_{i}",
            )
            if checked:
                selected.append(sugg)

        if st.button("Add selected to schedule", key=f"ai_add_{ai_pet_name}"):
            for sugg in selected:
                sugg.due_date = date.today() if sugg.is_recurring else None
                scheduler.add_task(sugg)
            st.session_state.ai_suggestions[ai_pet_name] = []
            st.success(f"Added {len(selected)} AI-suggested task(s) for {ai_pet_name}.")
            st.rerun()

st.divider()

# ---------------------------------------------------------------------------
# AI Scheduling Agent (Agentic Workflow) -> SchedulingAgent.plan_schedule()
#
# This is a second, separate AI feature from the RAG suggestions above. It
# PLANS via RAG, then ACTS by staging the plan into a copy of the real
# scheduler, CHECKS the result against real constraints (time budget,
# conflicts), and REVISES anything that doesn't fit -- looping until each
# task is accepted, successfully revised, or dropped with a stated reason.
# Nothing touches the real schedule until you click "Apply".
# ---------------------------------------------------------------------------
st.subheader("🧠 AI Scheduling Agent")
st.caption(
    "Plans care tasks, stages them against your real schedule, checks whether they actually fit "
    "the time budget without conflicts, and revises anything that doesn't -- automatically."
)
st.caption(
    "⚠️ General guidance only, not veterinary advice. For a sick, injured, or high-risk pet, "
    "talk to a vet before changing their care routine."
)

if not owner.pets:
    st.info("Add a pet first to run the scheduling agent.")
else:
    acol1, acol2 = st.columns(2)
    with acol1:
        agent_pet_name = st.selectbox("Plan for", [p.name for p in owner.pets], key="agent_pet_select")
    with acol2:
        agent_minutes = st.number_input(
            "Daily time budget for the agent (minutes)", min_value=15, max_value=600, value=120, step=15, key="agent_minutes"
        )

    if st.button("Plan & fit tasks with AI agent"):
        pet = owner.get_pet_by_name(agent_pet_name)
        with st.spinner("Planning, staging, checking, and revising..."):
            try:
                plan = agent.plan_schedule(owner, pet, int(agent_minutes))
                st.session_state.agent_plan[agent_pet_name] = plan
            except AIAssistantError as e:
                st.error(str(e))
                st.session_state.agent_plan[agent_pet_name] = None

    plan = st.session_state.agent_plan.get(agent_pet_name)
    if plan is not None:
        st.write(f"**Agent report for {agent_pet_name}** ({plan.iterations_used} iteration(s)):")
        st.write(plan.summary())

        to_apply = list(plan.accepted) + [o.task for o in plan.revised]
        if to_apply:
            for t in plan.accepted:
                st.markdown(f"✅ **Accepted** — {t.title} ({t.duration_minutes} min, {t.priority.name})")
            for o in plan.revised:
                st.markdown(
                    f"🔧 **Revised** — {o.task.title}: {o.original.duration_minutes} min → "
                    f"{o.task.duration_minutes} min ({o.reason})"
                )
            if st.button("Apply accepted + revised tasks to schedule", key=f"agent_apply_{agent_pet_name}"):
                for t in to_apply:
                    t.due_date = date.today() if t.is_recurring else None
                    scheduler.add_task(t)
                st.session_state.agent_plan[agent_pet_name] = None
                st.success(f"Added {len(to_apply)} agent-planned task(s) for {agent_pet_name}.")
                st.rerun()
        for o in plan.dropped:
            st.markdown(f"❌ **Dropped** — {o.task.title}: {o.reason}")

st.divider()

# ---------------------------------------------------------------------------
# Generate schedule -> Scheduler.build_daily_schedule()
# ---------------------------------------------------------------------------
st.subheader("Build Schedule")

available_minutes = st.number_input(
    "Minutes available today", min_value=15, max_value=600, value=120, step=15
)

if st.button("Generate schedule"):
    all_tasks = owner.get_all_tasks()
    if not all_tasks:
        st.warning("Add at least one task first.")
    else:
        for w in scheduler.get_conflict_warnings():
            st.warning(w + " — only one will be placed in today's schedule.")

        schedule = scheduler.build_daily_schedule(int(available_minutes))
        if schedule:
            st.success("Today's Schedule:")
            for t in schedule:
                time_str = (
                    f"{t.preferred_time // 60:02d}:{t.preferred_time % 60:02d}"
                    if t.preferred_time is not None
                    else "unscheduled"
                )
                st.write(f"**{time_str}** — {t.title} ({t.duration_minutes} min, {t.priority.name}, {t.pet_name})")
        else:
            st.info("No tasks fit in the available time.")
