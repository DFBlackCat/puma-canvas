"""Shared Canvas boundary for a planned practitioner activity."""

ACTION_ID = "manual_checkpoint"
RUN_BLOCKED = (
    "This plan contains a manual activity. Open its card to record what you see. "
    "Canvas does not run or automatically continue this plan."
)


def is_manual(node):
    return node.get("action_id") == ACTION_ID


def refuse_automatic(nodes):
    if any(is_manual(n) for n in nodes):
        raise ValueError(RUN_BLOCKED)
