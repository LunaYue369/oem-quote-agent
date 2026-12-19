"""Derive the project status from where a graph run stopped."""

from langgraph.types import StateSnapshot


def status_after_run(snapshot: StateSnapshot) -> str:
    """Map the last checkpoint of a finished run to a project status."""
    if snapshot.next:
        if not snapshot.interrupts:
            raise ValueError(f"the checkpoint stops before {snapshot.next} without an interrupt; it is not the checkpoint of a finished run")
        return snapshot.interrupts[0].value["kind"]

    state = snapshot.values
    feedback = state["quote_feedback"]
    if feedback is not None and feedback["kind"] == "accept":
        return "accepted"
    ai_message = state["ai_message"]
    if ai_message is not None and ai_message["kind"] == "goodbye":
        return "ended"
    raise ValueError("the graph reached END, but neither by acceptance nor by the customer ending the conversation")
