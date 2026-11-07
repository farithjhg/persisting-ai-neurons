"""Shared consult dispatch for the HTTP and MCP edges.

Both wire surfaces (``examples.waiter_brain.server``'s ``/consult`` routes and
``examples.waiter_brain.mcp``'s tools) run one consult turn or read the metrics through the same
two helpers here, so they return byte-identical JSON shapes. The resolver is injected
into the :class:`~examples.waiter_brain.consult.ConsultSession` by the host; nothing here imports
a model SDK and the consult core is never modified.
"""

import secrets

from .admin import ApiError
from .stats import clopper_pearson_upper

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


def consult_turn(session, message, visit_id=None, table=DEFAULT_TABLE, language="en", resolve=True):
    """Run one consult turn and return the Consult as a plain dict.

    When ``visit_id`` is omitted a visit is opened on ``table`` first, so the caller
    always learns the visit id in the response. ``language`` (the host's answer language)
    and ``resolve`` (False: the host answers a MISS with its own flow) are passed to
    :meth:`ConsultSession.handle`. Raises ``ValueError`` for a missing or blank message and
    ``KeyError`` for an unknown ``visit_id`` (the Waiter raises it).
    """
    if not isinstance(message, str) or not message.strip():
        raise ValueError("'message' is required")
    if not isinstance(language, str) or not language.strip() or len(language) > 8:
        raise ValueError("'language' must be a short language code such as 'en' or 'es'")
    if not isinstance(resolve, bool):
        raise ValueError("'resolve' must be true or false")
    if visit_id is None:
        visit_id = session.open(table).visit_id
    else:
        node = session.g.node(visit_id)
        if node is None or node.type != "visit":
            raise KeyError(visit_id)
    return dict(session.handle(visit_id, message, language=language, resolve=resolve).__dict__)


def consult_learn(session, learn_key, answer):
    """Keep the host's answer for a learnable MISS. ``KeyError``: a key this session did not
    issue (or already learned); ``LearnRefused``: an answer the Brain will not keep."""
    if not isinstance(learn_key, str) or not learn_key:
        raise ValueError("'learn_key' is required")
    rec = session.learn(learn_key, answer)
    return {"learned": True, "key": rec["key"], "learned_at": rec["learned_at"]}


def consult_answers(session):
    """Everything the Brain learned from host answers, for staff review."""
    return {"answers": session.learned_answers()}


def consult_forget(session, learn_key):
    if not isinstance(learn_key, str) or not learn_key:
        raise ValueError("'learn_key' is required")
    return {"forgotten": session.forget(learn_key), "key": learn_key}


def consult_outcome(session, learn_key, event_id, verdict, source):
    """Report whether a learned answer was right. ``ValueError``: bad input; ``KeyError``: no live answer under
    ``learn_key``; ``OutcomeConflict``: ``event_id`` already reported with another verdict."""
    if not isinstance(learn_key, str) or not learn_key:
        raise ValueError("'learn_key' is required")
    return session.outcome(learn_key, event_id, verdict, source)


def consult_metrics(session):
    """Assemble the aggregate + per-visit metrics the UI charts as a falling-LLM trend."""
    visits = sorted(session._turns)
    totals = session.answers.totals
    labelled = totals["confirmed"] + totals["wrong"]
    return {
        "total_llm_calls": session.total_llm_calls(),
        "hit_rate": session.hit_rate(),
        "avg_llm_calls_per_visit": session.avg_llm_calls_per_visit(),
        "visits_seen": session.visits_seen(),
        "allergen_llm_calls": session.allergen_llm_calls(),
        "answer_hits": session.answer_hits(),
        "answers_learned": session.answers_learned(),
        # Outcome evidence on learned answers, from the answer log (they survive a restart).
        "audits": totals["audits"],
        "audit_disagreements": totals["audit_disagreements"],
        "answers_withdrawn": totals["withdrawn"],
        "outcomes_confirmed": totals["confirmed"],
        "outcomes_wrong": totals["wrong"],
        "wrong_rate": totals["wrong"] / labelled if labelled else 0.0,
        "wrong_rate_upper_95": clopper_pearson_upper(totals["wrong"], labelled),
        "per_visit": {vid: {"llm_calls": session.llm_calls_for(vid)} for vid in visits},
    }
