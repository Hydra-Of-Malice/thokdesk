"""The committed Kiro configuration parses, points at files that exist and offers only the
read-only MCP tools."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KIRO = ROOT / ".kiro"
READ_ONLY = {
    "list_waiting_orders",
    "get_order",
    "explain_decision",
    "shop_khata",
    "low_stock",
    "blocked_replies",
}


def test_steering_front_matter_and_file_references() -> None:
    files = sorted((KIRO / "steering").glob("*.md"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---\ninclusion: "), path.name
        for ref in re.findall(r"#\[\[file:([^\]]+)\]\]", text):
            assert (ROOT / ref).is_file(), f"{path.name} references missing {ref}"


def test_hooks_are_command_hooks_in_the_v1_shape() -> None:
    config = json.loads((KIRO / "hooks" / "checks.json").read_text(encoding="utf-8"))
    assert config["version"] == "v1"
    for hook in config["hooks"]:
        assert hook["name"] and hook["trigger"] in {"PostFileSave", "Stop"}
        assert hook["action"]["type"] == "command" and hook["action"]["command"]


def test_mcp_settings_auto_approve_only_read_only_tools() -> None:
    config = json.loads((KIRO / "settings" / "mcp.json").read_text(encoding="utf-8"))
    server = config["mcpServers"]["thokdesk"]
    assert server["args"][-2:] == ["thokdesk", "mcp"]
    assert set(server["autoApprove"]) == READ_ONLY
