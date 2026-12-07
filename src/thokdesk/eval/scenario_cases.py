"""Labels and scripted inputs for offline conversation checks."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from thokdesk.domain import OrderStatus, ReasonCode

SCENARIO_FILE = "scenarios.jsonl"

Category = Literal[
    "voice",
    "photo",
    "pdf",
    "clarification",
    "owner_edit",
    "owner_reject",
    "credit_hold",
    "stale_tap",
]


class ExpectedStep(BaseModel, extra="forbid"):
    """The persisted order and outbound behavior expected after one step."""

    status: OrderStatus
    shop_reply: str
    lines: list[tuple[str, int]]
    owner_card: bool = False
    reason: ReasonCode | None = None
    choices: list[str] = Field(default_factory=list)
    version_unchanged: bool = False


class Submit(BaseModel, extra="forbid"):
    """Send a text or media order, with scripted text for the media provider."""

    action: Literal["submit"] = "submit"
    expect: ExpectedStep
    kind: Literal["text", "voice", "image", "pdf"]
    text: str
    caption: str | None = None
    photo: str | None = None
    pdf_merged_reading: bool = False


class Tap(BaseModel, extra="forbid"):
    """Tap a button actually released at the specified earlier step (numbered from one)."""

    action: Literal["tap"] = "tap"
    expect: ExpectedStep
    role: Literal["shop", "owner"]
    from_step: int = Field(ge=1)
    button: str
    sku_id: str | None = None


class Edit(BaseModel, extra="forbid"):
    """Edit one line's quantity through the owner edit command."""

    action: Literal["edit"] = "edit"
    expect: ExpectedStep
    line_no: int = Field(ge=1)
    qty: int = Field(gt=0)


Step = Annotated[Submit | Tap | Edit, Field(discriminator="action")]


class Scenario(BaseModel, extra="forbid"):
    """A conversation in an isolated copy of the seed world."""

    case_id: str
    category: Category
    customer_id: str
    steps: list[Step] = Field(min_length=2)


def load_scenarios(path: Path) -> list[Scenario]:
    """Load the frozen conversation labels."""
    return [
        Scenario.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
