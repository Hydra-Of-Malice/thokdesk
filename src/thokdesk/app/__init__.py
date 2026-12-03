"""The ThokDesk web app: WhatsApp webhook, background worker, pipeline, owner dashboard and the
demo web chat. See ``README.md`` in this package for the request flow and the routes."""

from thokdesk.app.main import create_app
from thokdesk.app.pipeline import Pipeline

__all__ = ["Pipeline", "create_app"]
