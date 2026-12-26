"""
Who may use this API.

Each team has its own key, sent in the X-API-Key header. Partner teams can read courses and learner profiles, add
students, and send results under their own team label. Everything else needs the instructor key.

With no keys set, the API answers only requests made on the same computer, so local use needs no setup and a server
that was put online by mistake stays closed.
"""

import ipaddress
import secrets
from dataclasses import dataclass

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from app.config import settings

_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="The key given to your team")

PARTNER_ROUTES = {
    ("GET", "/api/v1/courses"),
    ("GET", "/api/v1/courses/{course_id}/dag"),
    ("GET", "/api/v1/students/{student_id}/context-bundle"),
    ("POST", "/api/v1/students"),
    ("POST", "/api/v1/events"),
}


@dataclass(frozen=True)
class Caller:
    name: str
    source_team: str | None = None  # the only label this caller may send results under; None means any
    full_access: bool = False


INSTRUCTOR = Caller("instructor", full_access=True)
KCG = Caller("KCG", "TEAM_3_KCG")
SVCE = Caller("SVCE", "TEAM_2_SVCE")
TUTOR = Caller("AI tutor", "TEAM_2_SVCE")  # it forwards results marked by Team 2's platform


def _keys() -> list[tuple[str, Caller]]:
    pairs = [
        (settings.instructor_api_key, INSTRUCTOR),
        (settings.partner_kcg_api_key, KCG),
        (settings.partner_svce_api_key, SVCE),
        (settings.tutor_api_key, TUTOR),
    ]
    return [(key, caller) for key, caller in pairs if key]


def _is_this_computer(request: Request) -> bool:
    if request.url.hostname not in ("localhost", "127.0.0.1", "::1"):
        return False  # reached through a public name, for example a tunnel
    try:
        return ipaddress.ip_address(request.client.host).is_loopback if request.client else False
    except ValueError:
        return False


async def require_caller(request: Request, key: str | None = Security(_header)) -> Caller:
    keys = _keys()
    if not keys:
        if key:
            raise HTTPException(401, "This server has no access keys set up, so it cannot accept one.")
        if not _is_this_computer(request):
            raise HTTPException(401, "No access keys are set up, so only this computer can use the API.")
        caller = INSTRUCTOR
    else:
        given = (key or "").encode()
        caller = None
        for expected, owner in keys:  # no early exit, so timing does not hint at a match
            if secrets.compare_digest(given, expected.encode()):
                caller = owner
        if caller is None:
            raise HTTPException(401, "A valid X-API-Key header is required.", headers={"WWW-Authenticate": "ApiKey"})

    if not caller.full_access and (request.method, request.scope["route"].path) not in PARTNER_ROUTES:
        raise HTTPException(403, "This action needs the instructor key.")
    request.state.caller = caller
    return caller


def check_source(request: Request, source_team: str) -> None:
    """A team can only send results under its own label."""
    caller: Caller = request.state.caller
    if caller.source_team and caller.source_team != source_team:
        raise HTTPException(403, f"The {caller.name} key can only send results as {caller.source_team}.")
