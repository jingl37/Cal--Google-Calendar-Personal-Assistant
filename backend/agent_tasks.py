"""Task tool for the agent.

The agent calls tools synchronously from a worker thread, while the task store
is async. So the tool only collects the request, and the chat route saves
the tasks (with Undo entries) once the turn is over.
"""

from contextvars import ContextVar

TASK_SINK: ContextVar[list | None] = ContextVar("agent_task_sink", default=None)


def start_task_sink() -> list:
    sink: list = []
    TASK_SINK.set(sink)
    return sink


def add_task(title: str, due_at: str = None, estimate_minutes: int = None):
    """
    Adds a to-do task to the user's Cal task list (not to their calendar).

    Args:
        title: What needs doing (e.g., 'Finish CS 101 problem set').
        due_at: Optional deadline in ISO 8601 with offset (e.g., '2026-06-09T23:59:00-04:00').
        estimate_minutes: Optional estimate of how long it will take, in minutes.
    """
    sink = TASK_SINK.get()
    if sink is None:
        return "Tasks aren't available right now."
    sink.append({"title": title, "due_at": due_at, "estimate_minutes": estimate_minutes, "origin": "agent"})
    return f'Task "{title}" added.'
