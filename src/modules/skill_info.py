# Static skill inspection for the Skills UI: the user must be able to read a
# skill's code, see what it can do, and notice when it changed since they last
# reviewed it. Everything here is host-side analysis of src/MCP/skills/ source —
# no sandbox needed, so the Skills dialog works before any session starts.

import ast
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .logger import logger
from .skills import SKILLS_DIR, SkillGroup, group_skills

# Capability heuristics: source patterns -> a human-readable capability label.
# ponytail: regex over imports/calls, not a real dataflow analysis — good enough
# to make execution.py and a pure text skill render differently, which is the
# point of the panel.
_CAPABILITIES = [
    (r"\bsubprocess\b|\bos\.system\b|\bos\.exec", "subprocess"),
    (r"\bsocket\b|\burllib\b|\brequests\b|\bhttpx\b|\bhttp\.client\b", "network code"),
    (r"\bopen\(|\bPath\(|\bpathlib\b|read_text|write_text", "filesystem"),
    (r"os\.environ|os\.getenv", "reads env vars"),
]

_SCAN_FLAGS = [
    (r"\bexec\(|\beval\(", "uses exec/eval"),
    (r"[A-Za-z0-9+/=]{120,}", "long opaque blob (possible encoded payload)"),
    (r"\b__import__\b", "dynamic import"),
]


@dataclass(frozen=True)
class SkillInfo:
    file: str
    tools: tuple[str, ...]
    group_label: str  # declared dependencies, e.g. "mcp + pypdf"
    shared_with: tuple[str, ...]  # other skills in the same env/server process
    resolved_deps: str
    sha256: str
    capabilities: str
    scan: str  # "clean" or the flag list
    source: str


def _tool_names(tree: ast.AST) -> list[str]:
    """Tool names a skill registers: nested defs decorated with @mcp.tool()
    plus direct mcp.tool()(fn) registrations."""
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for dec in node.decorator_list:
                target = dec.func if isinstance(dec, ast.Call) else dec
                if isinstance(target, ast.Attribute) and target.attr == "tool":
                    names.append(node.name)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Call):
            inner = node.func.func
            if isinstance(inner, ast.Attribute) and inner.attr == "tool":
                for arg in node.args:
                    if isinstance(arg, ast.Name):
                        names.append(arg.id)
    return names


def _matches(source: str, patterns: list[tuple[str, str]]) -> list[str]:
    return [label for pattern, label in patterns if re.search(pattern, source)]


def _resolved_deps(group: SkillGroup) -> str:
    """Installed packages in the group's env (pinned versions — the real attack
    surface, not the loose declaration). Empty if the env isn't built yet."""
    if not (group.env / "pyvenv.cfg").exists():
        return ""
    try:
        out = subprocess.run(
            ["uv", "pip", "list", "--python", str(group.python), "--format", "json"],
            check=True, capture_output=True, text=True,
        ).stdout
        return ", ".join(f"{p['name']}=={p['version']}" for p in json.loads(out))
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        logger.warning("[Skills] Could not resolve deps for %s: %s", group.env, exc)
        return ""


def inspect_skills() -> tuple[list[SkillInfo], list[str]]:
    """(recognized skills, ignored file names). Ignored = no PEP 723 header or
    no register(mcp) entry point."""
    groups = group_skills()
    grouped = {path: group for group in groups for path in group.files}
    infos: list[SkillInfo] = []
    ignored: list[str] = []

    for path in sorted(SKILLS_DIR.glob("*.py")):
        if path.name.startswith("__"):
            continue
        source = path.read_text()
        group = grouped.get(path)
        if group is None or "def register" not in source:
            ignored.append(path.name)
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError:
            ignored.append(path.name)
            continue
        capabilities = _matches(source, _CAPABILITIES)
        flags = _matches(source, _SCAN_FLAGS)
        infos.append(SkillInfo(
            file=path.name,
            tools=tuple(_tool_names(tree)),
            group_label=" + ".join(d.split("=")[0].split(">")[0].split("<")[0] for d in group.dependencies) or "no deps",
            shared_with=tuple(f.name for f in group.files if f != path),
            resolved_deps=_resolved_deps(group),
            sha256=hashlib.sha256(source.encode()).hexdigest(),
            capabilities=" · ".join(capabilities) or "none detected",
            scan="clean" if not flags else " · ".join(flags),
            source=source,
        ))
    return infos, ignored
