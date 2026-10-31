"""Shared consult dispatch for the HTTP and MCP edges.

Both wire surfaces (``waiter_brain.server``'s ``/consult`` routes and
``waiter_brain.mcp``'s tools) run one consult turn or read the metrics through the same
two helpers here, so they return byte-identical JSON shapes. The resolver is injected
into the :class:`~waiter_brain.consult.ConsultSession` by the host; nothing here imports
a model SDK and the consult core is never modified.
"""

import secrets

from .admin import ApiError

DEFAULT_TABLE = "consult"

CONSULT_TOKEN_ENV = "WAITER_CONSULT_TOKEN"


def authorized(headers, token):
    """Gate the consult edge with its OWN scoped token, separate from staff and admin.

    The consult routes are the Brain-as-a-service integration surface; reusing the staff
    (kitchen) or admin credential would let one role open another's routes and destroy
    attribution. The scheme matches the waiter server's other channels: 403 when the
    consult token is unset (the edge is disabled), 401 when the Authorization header is
    missing or does not match ``Bearer <consult token>``.
    """
    if not token:
        raise ApiError(403, "consult API disabled: start the server with --consult-token")
    given = headers.get("Authorization", "")
    if not secrets.compare_digest(given.encode(), f"Bearer {token}".encode()):
        raise ApiError(401, "missing or wrong consult token")


def consult_turn(session, message, visit_id=None, table=DEFAULT_TABLE):
    """Run one consult turn and return the Consult as a plain dict.

    When ``visit_id`` is omitted a visit is opened on ``table`` first, so the caller
    always learns the visit id in the response. Raises ``ValueError`` for a missing or
    blank message and ``KeyError`` for an unknown ``visit_id`` (the Waiter raises it).
    """
    if not isinstance(message, str) or not message.strip():
        raise ValueError("'message' is required")
    if visit_id is None:
        visit_id = session.open(table).visit_id
    else:
        node = session.g.node(visit_id)
        if node is None or node.type != "visit":
            raise KeyError(visit_id)
    return dict(session.handle(visit_id, message).__dict__)


def consult_metrics(session):
    """Assemble the aggregate + per-visit metrics the UI charts as a falling-LLM trend."""
    visits = sorted(session._turns)
    return {
        "total_llm_calls": session.total_llm_calls(),
        "hit_rate": session.hit_rate(),
        "avg_llm_calls_per_visit": session.avg_llm_calls_per_visit(),
        "visits_seen": session.visits_seen(),
        "allergen_llm_calls": session.allergen_llm_calls(),
        "per_visit": {vid: {"llm_calls": session.llm_calls_for(vid)} for vid in visits},
    }
