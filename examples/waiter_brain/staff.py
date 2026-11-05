"""Staff channel: kitchen tickets and guests asking for a person (standard library only).

GET  /staff/tickets[?status=new|preparing|served|cancelled]  -> {"tickets": [...]}
POST /staff/tickets/<id>/preparing                            -> the ticket (409 if it can't move there)
POST /staff/tickets/<id>/served                               -> the ticket; its serving time drives the service
GET  /staff/alerts                                            -> {"alerts": [{"visit", "table", "reason"}]}
POST /staff/alerts/<visit>/resolve                            -> {"visit", "resolved"}

Every request needs ``Authorization: Bearer <staff token>`` (``--staff-token`` / ``WAITER_STAFF_TOKEN``).
The staff token is separate from the admin token: the floor and the kitchen can't edit the brain.
"""

import re
import secrets
import urllib.parse

from .admin import ApiError
from .waiter import TicketConflict

STATUSES = ("new", "preparing", "served", "cancelled")


def authorized(headers, token):
    if not token:
        raise ApiError(403, "staff API disabled: start the server with --staff-token")
    given = headers.get("Authorization", "")
    if not secrets.compare_digest(given.encode(), f"Bearer {token}".encode()):
        raise ApiError(401, "missing or wrong staff token")


def handle(method, path, waiter):
    """Route one staff request. Returns (status, payload)."""
    url = urllib.parse.urlparse(path)
    q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query, keep_blank_values=True).items()}
    if method == "GET" and url.path == "/staff/tickets":
        status = q.get("status")
        if status is not None and status not in STATUSES:
            raise ApiError(400, f"status must be one of {', '.join(STATUSES)}")
        return 200, {"tickets": waiter.tickets(status)}
    m = re.fullmatch(r"/staff/tickets/([^/]+)/(preparing|served)", url.path)
    if method == "POST" and m:
        try:
            return 200, waiter.move_ticket(urllib.parse.unquote(m.group(1)), m.group(2))
        except KeyError:
            raise ApiError(404, "unknown ticket")
        except TicketConflict as exc:
            raise ApiError(409, str(exc))
    if method == "GET" and url.path == "/staff/alerts":
        return 200, {"alerts": waiter.staff_alerts()}
    m = re.fullmatch(r"/staff/alerts/([^/]+)/resolve", url.path)
    if method == "POST" and m:
        vid = urllib.parse.unquote(m.group(1))
        try:
            return 200, {"visit": vid, "resolved": waiter.resolve_alert(vid)}
        except KeyError:
            raise ApiError(404, "unknown visit")
    raise ApiError(404, "not found")
