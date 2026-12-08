"""Public privacy policy and data-deletion pages.

Meta requires both URLs before a WhatsApp app can be published. They need no login. The contact
address comes from ``PRIVACY_CONTACT_EMAIL``; the distributor name comes from the loaded world.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from thokdesk.app.web import templates

router = APIRouter(tags=["legal"])


def _context(request: Request) -> dict[str, object]:
    runtime = request.app.state.runtime
    settings = request.app.state.settings
    return {
        "distributor": runtime.world.distributor_name if runtime else "ThokDesk",
        "contact": settings.privacy_contact_email,
        "updated": "9 December 2026" if settings.guest_demo else "7 December 2026",
        "guest_demo": settings.guest_demo,
        "guest_ttl_hours": settings.guest_ttl_hours,
    }


@router.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
async def privacy(request: Request) -> HTMLResponse:
    """The privacy policy: what ThokDesk keeps, why, who processes it and for how long."""
    return templates.TemplateResponse(request, "privacy.html", _context(request))


@router.get("/data-deletion", response_class=HTMLResponse, include_in_schema=False)
async def data_deletion(request: Request) -> HTMLResponse:
    """How a shop asks for its data to be deleted."""
    return templates.TemplateResponse(request, "data_deletion.html", _context(request))
