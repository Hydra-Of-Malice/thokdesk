"""Write web/src/kiro/manifest.json from the repository's real Kiro files.

The /kiro page reads this file. It holds the specs (requirements, tasks, files touched), the
steering files, hooks, the custom agent, the MCP servers (environment variable names only, never
values) and the MCP tool names and docstrings parsed from src/thokdesk/mcp_server.py.

    uv run python scripts/kiro_manifest.py           # write the manifest
    uv run python scripts/kiro_manifest.py --check   # exit 1 when the committed file is stale
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
KIRO_DIR = ROOT / ".kiro"
MANIFEST = ROOT / "web" / "src" / "kiro" / "manifest.json"
MCP_SERVER = ROOT / "src" / "thokdesk" / "mcp_server.py"
README = ROOT / "README.md"

INTRO_CHARS = 300
TITLE_CHARS = 110
THEN_CHARS = 200
MAX_FILES = 12

REQ_LINE = re.compile(
    r"^(?:#{3,4}\s+|-\s+)?\*{0,2}(REQ-\d+|AC-\d+|Requirement\s+\d+)\*{0,2}[:\s\u2014-]*(.*?)\*{0,2}\s*$"
)
TASK_LINE = re.compile(r"^\s*- \[([ xX])\]\s+(.*)$")
BACKTICK = re.compile(r"`([^`\n]+)`")
PATH_TOKEN = re.compile(r"^[\w.\-/]+$")
KNOWN_SUFFIXES = (".py", ".ts", ".tsx", ".css", ".json", ".md", ".yml", ".yaml", ".toml", ".sh")


def _rel(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _trim(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:. ")
    return cut + "..."


def _plain(text: str) -> str:
    """Drop markdown bold markers and backticks, for one-line display."""
    return text.replace("**", "").replace("`", "")


def _title_and_intro(text: str) -> tuple[str, str]:
    lines = text.splitlines()
    title, index = "", -1
    for number, line in enumerate(lines):
        if line.startswith("# "):
            title, index = line[2:].strip(), number
            break
    title = re.sub(r"^Requirements?( Document)?:?\s*", "", title)
    paragraph: list[str] = []
    for line in lines[index + 1 :]:
        if line.startswith("#"):
            if paragraph:
                break
            continue
        if not line.strip():
            if paragraph:
                break
            continue
        paragraph.append(line.strip())
    return title, _trim(_plain(" ".join(paragraph)), INTRO_CHARS)


def parse_requirements(text: str) -> list[dict[str, str]]:
    found: dict[str, str] = {}
    for line in text.splitlines():
        match = REQ_LINE.match(line.strip())
        if not match:
            continue
        raw_id, rest = match.groups()
        number = re.search(r"\d+", raw_id)
        assert number
        req_id = f"AC-{number.group()}" if raw_id.startswith("AC") else f"REQ-{number.group()}"
        found.setdefault(req_id, _trim(_plain(rest), TITLE_CHARS).rstrip(",;: "))
    return [{"id": key, "title": value} for key, value in found.items()]


def parse_tasks(text: str) -> list[dict[str, Any]]:
    tasks = []
    for line in text.splitlines():
        match = TASK_LINE.match(line)
        if match:
            mark, body = match.groups()
            tasks.append({"text": _plain(body).strip(), "done": mark.lower() == "x"})
    return tasks


def _exists_exact(relative: str) -> bool:
    """True when the file exists with exactly this case (macOS would match any case)."""
    here = ROOT
    parts = relative.split("/")
    for index, part in enumerate(parts):
        if part not in os.listdir(here):
            return False
        here = here / part
        if index < len(parts) - 1 and not here.is_dir():
            return False
    return here.is_file()


def _ignored(relative: str) -> bool:
    """True when git ignores the path, so a fresh checkout would not have it."""
    try:
        done = subprocess.run(
            ["git", "check-ignore", "-q", relative], cwd=ROOT, capture_output=True, check=False
        )
    except OSError:
        return False
    return done.returncode == 0


def mentioned_files(*texts: str) -> list[str]:
    """Backticked repository paths that exist, in order of first mention, at most MAX_FILES."""
    seen: list[str] = []
    skip = "web/src/kiro/manifest.json"
    for text in texts:
        for token in BACKTICK.findall(text):
            token = re.sub(r"(:\d+)+$", "", token.strip())
            if not PATH_TOKEN.match(token) or token.startswith(("/", "..")):
                continue
            if "/" not in token and not token.endswith(KNOWN_SUFFIXES):
                continue
            if token == skip or token in seen:
                continue
            if _exists_exact(token) and not _ignored(token):
                seen.append(token)
    return seen[:MAX_FILES]


def build_specs() -> list[dict[str, Any]]:
    specs_dir = KIRO_DIR / "specs"
    specs = []
    for folder in sorted(p for p in specs_dir.iterdir() if p.is_dir()):
        req_path, design_path, tasks_path = (
            folder / name for name in ("requirements.md", "design.md", "tasks.md")
        )
        req_text = _read(req_path) if req_path.is_file() else ""
        design_text = _read(design_path) if design_path.is_file() else ""
        tasks_text = _read(tasks_path) if tasks_path.is_file() else ""
        title, intro = _title_and_intro(req_text)
        specs.append(
            {
                "slug": folder.name,
                "title": title or folder.name,
                "intro": intro,
                "requirements": parse_requirements(req_text),
                "ears_count": sum(1 for line in req_text.splitlines() if "SHALL" in line),
                "tasks": parse_tasks(tasks_text),
                "files": mentioned_files(design_text, tasks_text),
            }
        )
    return specs


def _front_matter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    block = text.split("---", 2)[1] if text.count("---") >= 2 else ""
    values = {}
    for line in block.splitlines():
        key, _, value = line.partition(":")
        if value:
            values[key.strip()] = value.strip()
    return values


def _patterns(raw: str) -> list[str]:
    raw = raw.strip()
    if raw.startswith("["):
        try:
            return [str(item) for item in json.loads(raw)]
        except json.JSONDecodeError:
            pass
    return [raw.strip("\"'")] if raw else []


def build_steering() -> list[dict[str, Any]]:
    items = []
    for path in sorted((KIRO_DIR / "steering").glob("*.md")):
        text = _read(path)
        meta = _front_matter(text)
        body = (
            text.split("---", 2)[2] if text.startswith("---") and text.count("---") >= 2 else text
        )
        heading = next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), "")
        description = meta.get("description") or heading
        mode = meta.get("inclusion", "always")
        patterns = _patterns(meta.get("fileMatchPattern", "")) if mode == "fileMatch" else []
        items.append(
            {
                "name": path.stem,
                "file": path.relative_to(ROOT).as_posix(),
                "inclusion": mode,
                "patterns": patterns,
                "description": _trim(description, TITLE_CHARS),
            }
        )
    return items


def build_hooks() -> list[dict[str, Any]]:
    hooks = []
    for path in sorted((KIRO_DIR / "hooks").glob("*.json")):
        data = json.loads(_read(path))
        entries = data["hooks"] if isinstance(data, dict) and "hooks" in data else [data]
        for hook in entries:
            when = hook.get("when") or {}
            action = hook.get("then") or hook.get("action") or {}
            pattern = hook.get("matcher") or " ".join(when.get("patterns", []))
            event = hook.get("trigger") or when.get("type", "")
            body = action.get("command") or action.get("prompt") or ""
            hooks.append(
                {
                    "name": hook.get("name", path.stem),
                    "file": path.relative_to(ROOT).as_posix(),
                    "description": _trim(hook.get("description", ""), THEN_CHARS),
                    "when": {"event": event, "pattern": pattern},
                    "then": {"type": action.get("type", ""), "text": _trim(body, THEN_CHARS)},
                }
            )
    return hooks


def build_agents() -> list[dict[str, Any]]:
    agents = []
    for path in sorted((KIRO_DIR / "agents").glob("*.json")):
        data = json.loads(_read(path))
        agents.append(
            {
                "name": data.get("name", path.stem),
                "file": path.relative_to(ROOT).as_posix(),
                "description": data.get("description", ""),
                "tools": list(data.get("tools", [])),
                "resources": list(data.get("resources", [])),
            }
        )
    return agents


def agent_command() -> str:
    """The kiro-cli line from README.md that starts the custom agent, or an empty string."""
    for line in _read(README).splitlines():
        if "kiro-cli chat --agent" in line:
            return line.strip()
    return ""


def build_mcp() -> list[dict[str, Any]]:
    path = KIRO_DIR / "settings" / "mcp.json"
    servers = json.loads(_read(path)).get("mcpServers", {})
    return [
        {
            "name": name,
            "command": " ".join([cfg.get("command", ""), *map(str, cfg.get("args", []))]).strip(),
            "env_vars": sorted(cfg.get("env", {})),  # names only, never values
            "disabled": bool(cfg.get("disabled", False)),
        }
        for name, cfg in sorted(servers.items())
    ]


def build_mcp_tools() -> list[dict[str, str]]:
    """Tool names from ``READ_ONLY_TOOLS`` and the first paragraph of each function's docstring."""
    tree = ast.parse(_read(MCP_SERVER))
    names: list[str] = []
    for node in tree.body:
        targets = [node.target] if isinstance(node, ast.AnnAssign) else getattr(node, "targets", [])
        if any(isinstance(t, ast.Name) and t.id == "READ_ONLY_TOOLS" for t in targets):
            names = [ast.literal_eval(e) for e in node.value.elts]  # type: ignore[union-attr]
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    tools = []
    for name in names:
        doc = ast.get_docstring(functions[name]) or "" if name in functions else ""
        tools.append({"name": name, "description": " ".join(doc.split("\n\n")[0].split())})
    return tools


def build_manifest() -> dict[str, Any]:
    return {
        "agent": {**build_agents()[0], "run_command": agent_command()},
        "hooks": build_hooks(),
        "mcp": build_mcp(),
        "mcp_tools": build_mcp_tools(),
        "specs": build_specs(),
        "steering": build_steering(),
    }


def render(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    text = render(build_manifest())
    if "--check" in args:
        current = _read(MANIFEST) if MANIFEST.is_file() else ""
        if current != text:
            print(
                f"{_rel(MANIFEST)} is stale. Regenerate it: uv run python scripts/kiro_manifest.py"
            )
            return 1
        print(f"{_rel(MANIFEST)} is up to date")
        return 0
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(text, encoding="utf-8")
    print(f"Wrote {_rel(MANIFEST)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
