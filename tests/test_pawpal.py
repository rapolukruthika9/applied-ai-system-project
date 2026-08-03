"""
Core scheduler tests for PawPal+ (pre-existing Phase 4 behavior).

Covers: basic task/pet behaviors, sorting, conflict detection, recurrence,
filtering, and validation -- see README.md "Testing PawPal+" for the
narrative description of what each group covers.
"""

from datetime import date, timedelta

import pytest

from pawpal_system import Owner, Pet, Priority, Scheduler, Task, minutes_since_midnight


@pytest.fixture
def owner():
    o = Owner(name="Jordan", email="jordan@example.com")
    o.add_pet(Pet(name="Biscuit", species="dog", breed="Golden Retriever", age=3))
    o.add_pet(Pet(name="Whiskers", species="cat", breed="Tabby", age=5))
    return o


@pytest.fixture
def scheduler(owner):
    return Scheduler(owner=owner)


# --- Basic behaviors ---------------------------------------------------

def test_mark_complete_changes_status():
    task = Task(title="Walk", duration_minutes=20, priority=Priority.HIGH, pet_name="Biscuit")
    assert task.is_complete is False
    task.mark_complete()
    assert task.is_complete is True


def test_adding_task_increases_pet_task_count(scheduler, owner):
    pet = owner.get_pet_by_name("Biscuit")
    assert pet.task_count() == 0
    scheduler.add_task(Task(title="Walk", duration_minutes=20, priority=Priority.HIGH, pet_name="Biscuit"))
    assert pet.task_count() == 1


def test_pet_with_no_tasks_has_zero_count():
    pet = Pet(name="Rex", species="dog", breed="Mixed", age=2)
    assert pet.task_count() == 0


# --- Sorting -------------------------------------------------------------

def test_sort_by_time_returns_chronological_order(scheduler):
    scheduler.add_task(Task(title="Evening", duration_minutes=10, priority=Priority.LOW,
                             pet_name="Biscuit", preferred_time=minutes_since_midnight("18:00")))
    scheduler.add_task(Task(title="Morning", duration_minutes=10, priority=Priority.LOW,
                             pet_name="Biscuit", preferred_time=minutes_since_midnight("08:00")))
    ordered = scheduler.sort_by_time()
    assert [t.title for t in ordered] == ["Morning", "Evening"]


def test_sort_by_time_puts_unscheduled_tasks_last(scheduler):
    scheduler.add_task(Task(title="Unscheduled", duration_minutes=10, priority=Priority.LOW, pet_name="Biscuit"))
    scheduler.add_task(Task(title="Morning", duration_minutes=10, priority=Priority.LOW,
                             pet_name="Biscuit", preferred_time=minutes_since_midnight("08:00")))
    ordered = scheduler.sort_by_time()
    assert ordered[-1].title == "Unscheduled"


def test_sort_by_time_on_empty_task_list_returns_empty(scheduler):
    assert scheduler.sort_by_time() == []


# --- Conflict detection ----------------------------------------------------

def test_detect_conflicts_flags_overlapping_same_time_tasks(scheduler):
    t1 = Task(title="Walk", duration_minutes=30, priority=Priority.HIGH,
              pet_name="Biscuit", preferred_time=minutes_since_midnight("08:00"))
    t2 = Task(title="Feeding", duration_minutes=10, priority=Priority.HIGH,
              pet_name="Biscuit", preferred_time=minutes_since_midnight("08:00"))
    scheduler.add_task(t1)
    scheduler.add_task(t2)
    conflicts = scheduler.detect_conflicts()
    assert len(conflicts) == 1


def test_get_conflict_warnings_returns_readable_strings_not_a_crash(scheduler):
    t1 = Task(title="Walk", duration_minutes=30, priority=Priority.HIGH,
              pet_name="Biscuit", preferred_time=minutes_since_midnight("08:00"))
    t2 = Task(title="Feeding", duration_minutes=10, priority=Priority.HIGH,
              pet_name="Biscuit", preferred_time=minutes_since_midnight("08:00"))
    scheduler.add_task(t1)
    scheduler.add_task(t2)
    warnings = scheduler.get_conflict_warnings()
    assert len(warnings) == 1
    assert "Walk" in warnings[0] and "Feeding" in warnings[0]


def test_back_to_back_tasks_do_not_conflict(scheduler):
    t1 = Task(title="Walk", duration_minutes=30, priority=Priority.HIGH,
              pet_name="Biscuit", preferred_time=minutes_since_midnight("08:00"))
    t2 = Task(title="Feeding", duration_minutes=10, priority=Priority.HIGH,
              pet_name="Biscuit", preferred_time=minutes_since_midnight("08:30"))
    scheduler.add_task(t1)
    scheduler.add_task(t2)
    assert scheduler.detect_conflicts() == []


def test_no_conflicts_when_no_tasks_exist(scheduler):
    assert scheduler.detect_conflicts() == []


# --- Recurrence ------------------------------------------------------------

def test_completing_daily_task_creates_next_day_occurrence(scheduler):
    today = date.today()
    task = Task(title="Walk", duration_minutes=20, priority=Priority.HIGH, pet_name="Biscuit",
                is_recurring=True, frequency="daily", due_date=today)
    scheduler.add_task(task)
    follow_up = scheduler.mark_task_complete(task)
    assert follow_up is not None
    assert follow_up.due_date == today + timedelta(days=1)
    assert follow_up.is_complete is False


def test_completing_weekly_task_creates_next_week_occurrence(scheduler):
    today = date.today()
    task = Task(title="Vet checkup", duration_minutes=45, priority=Priority.HIGH, pet_name="Whiskers",
                is_recurring=True, frequency="weekly", due_date=today)
    scheduler.add_task(task)
    follow_up = scheduler.mark_task_complete(task)
    assert follow_up is not None
    assert follow_up.due_date == today + timedelta(days=7)


def test_completing_non_recurring_task_creates_no_follow_up(scheduler):
    task = Task(title="One-off vet visit", duration_minutes=30, priority=Priority.MEDIUM, pet_name="Biscuit")
    scheduler.add_task(task)
    follow_up = scheduler.mark_task_complete(task)
    assert follow_up is None
    assert task.is_complete is True


# --- Filtering ---------------------------------------------------------

def test_filter_tasks_by_pet_name(scheduler):
    scheduler.add_task(Task(title="Walk", duration_minutes=20, priority=Priority.HIGH, pet_name="Biscuit"))
    scheduler.add_task(Task(title="Litter", duration_minutes=10, priority=Priority.MEDIUM, pet_name="Whiskers"))
    filtered = scheduler.filter_tasks(pet_name="Biscuit")
    assert len(filtered) == 1
    assert filtered[0].title == "Walk"


def test_filter_tasks_by_completion_status(scheduler):
    t1 = Task(title="Walk", duration_minutes=20, priority=Priority.HIGH, pet_name="Biscuit")
    t2 = Task(title="Feeding", duration_minutes=10, priority=Priority.HIGH, pet_name="Biscuit")
    t2.mark_complete()
    scheduler.add_task(t1)
    scheduler.add_task(t2)
    pending = scheduler.filter_tasks(is_complete=False)
    complete = scheduler.filter_tasks(is_complete=True)
    assert [t.title for t in pending] == ["Walk"]
    assert [t.title for t in complete] == ["Feeding"]


# --- Validation --------------------------------------------------------

def test_adding_task_for_unknown_pet_raises_value_error(scheduler):
    task = Task(title="Walk", duration_minutes=20, priority=Priority.HIGH, pet_name="Nonexistent")
    with pytest.raises(ValueError):
        scheduler.add_task(task)
