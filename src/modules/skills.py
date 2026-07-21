# Skill discovery, dependency-set grouping, and per-group MCP sessions.
#
# Each file in src/MCP/skills/ declares its dependencies in a PEP 723 header and
# exposes register(mcp). Skills with an IDENTICAL declaration share one uv-built
# environment and one server process — identical dependencies cannot conflict,
# and one process instead of one per skill keeps the container's memory budget
# intact. A skill whose declaration differs (e.g. it pinned a newer version)
# automatically falls into its own group, environment, and process, so it can
# never break the others. Environments are built host-side (the only place with
# network) and mounted read-only into the sandbox at their host paths.

import hashlib
import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

from mcp.types import Tool as MCPTool

from .logger import logger
from .mcp_client import MCPSession

SKILLS_DIR = Path(__file__).resolve().parents[1] / "MCP" / "skills"
ENVS_DIR = Path(__file__).resolve().parents[2] / ".skill-envs"
CONTAINER_MCP_DIR = "/opt/mcp"

_PEP723_BLOCK = re.compile(r"^# /// script\s*$(.*?)^# ///\s*$", re.MULTILINE | re.DOTALL)


def _uv(*args: str) -> str:
    # only-managed: env interpreters must live under `uv python dir` (mounted
    # read-only into the sandbox), never a system python the container lacks
    env = {**os.environ, "UV_PYTHON_PREFERENCE": "only-managed"}
    # --no-color: stdout is parsed (python dir → a mount path); FORCE_COLOR et al.
    # would otherwise embed ANSI codes in it even though stdout is a pipe
    result = subprocess.run(["uv", "--no-color", *args], env=env, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def python_dir() -> Path:
    """Root of uv's managed interpreters — the base every skill env links to."""
    return Path(_uv("python", "dir"))


def read_metadata(path: Path) -> tuple[str, tuple[str, ...]]:
    """The (requires-python, dependencies) a skill declares in its PEP 723 header."""
    match = _PEP723_BLOCK.search(path.read_text())
    if match is None:
        raise ValueError(f"{path.name} has no PEP 723 header")
    toml = "\n".join(
        line[2:] if line.startswith("# ") else line[1:]
        for line in match.group(1).strip().splitlines()
    )
    meta = tomllib.loads(toml)
    return meta.get("requires-python", ""), tuple(sorted(meta.get("dependencies", [])))


@dataclass(frozen=True)
class SkillGroup:
    """Skills sharing one dependency declaration: one env, one server process."""

    files: tuple[Path, ...]
    requires_python: str
    dependencies: tuple[str, ...]
    env: Path  # env dir on the host, mounted read-only at the same path

    @property
    def python(self) -> Path:
        return self.env / "bin" / "python3"


def group_skills(skills_dir: Path = SKILLS_DIR, envs_dir: Path = ENVS_DIR) -> list[SkillGroup]:
    """Group the skill files by their exact PEP 723 declaration. The env path is
    derived from the declaration, so a skill that changes its dependencies moves
    to a fresh env instead of mutating the one it shared."""
    by_declaration: dict[tuple[str, tuple[str, ...]], list[Path]] = {}
    for path in sorted(skills_dir.glob("*.py")):
        if path.name.startswith("__"):
            continue
        try:
            declaration = read_metadata(path)
        except (ValueError, tomllib.TOMLDecodeError) as exc:
            logger.warning("[Skills] Skipping %s: %s", path.name, exc)
            continue
        by_declaration.setdefault(declaration, []).append(path)

    groups = []
    for (requires_python, dependencies), files in by_declaration.items():
        digest = hashlib.sha256(repr((requires_python, dependencies)).encode()).hexdigest()[:12]
        groups.append(SkillGroup(tuple(files), requires_python, dependencies, envs_dir / digest))
    return groups


def prepare_envs(groups: list[SkillGroup], envs_dir: Path = ENVS_DIR) -> list[SkillGroup]:
    """Build or refresh each group's isolated environment, host-side: network is
    only ever needed here (first run), never inside the sandbox. Envs of
    declarations that no longer exist are swept. A group that fails to build is
    skipped with a warning, not fatal."""
    ready = []
    for group in groups:
        try:
            if not (group.env / "pyvenv.cfg").exists():
                request = ["--python", group.requires_python] if group.requires_python else []
                _uv("venv", str(group.env), *request)
            if group.dependencies:
                _uv("pip", "install", "--python", str(group.python), *group.dependencies)
        except subprocess.CalledProcessError as exc:
            names = ", ".join(f.name for f in group.files)
            logger.warning("[Skills] Skipping %s: %s", names, exc.stderr.strip())
            continue
        ready.append(group)

    keep = {group.env for group in groups}
    for stale in envs_dir.glob("*"):
        if stale not in keep:
            shutil.rmtree(stale, ignore_errors=True)
    return ready


class SkillSet:
    """The sandbox's dynamic toolbox: one MCP server per skill group, tools
    aggregated behind a single tools()/call_tool() facade."""

    def __init__(
        self,
        groups: list[SkillGroup],
        container_name: str,
        skill_env: dict[str, dict[str, str]] | None = None,
    ):
        self._groups = groups
        self._container_name = container_name
        self._skill_env = skill_env or {}  # skill file name -> env vars for its server
        self._sessions: list[MCPSession] = []
        self._routes: dict[str, MCPSession] = {}
        self._tools: list[MCPTool] = []

    def start(self) -> None:
        for group in self._groups:
            names = [f.name for f in group.files]
            env: dict[str, str] = {}
            for name in names:
                env.update(self._skill_env.get(name, {}))
            env_flags = [flag for key, value in env.items() for flag in ("-e", f"{key}={value}")]
            session = MCPSession([
                "docker", "exec", "-i", *env_flags, self._container_name,
                str(group.python), f"{CONTAINER_MCP_DIR}/server.py", *names,
            ])
            try:
                session.start()
            except Exception as exc:
                logger.warning("[Skills] Server for %s failed to start: %s", names, exc)
                session.stop()
                continue
            self._sessions.append(session)
            for tool in session.tools():
                if tool.name in self._routes:
                    logger.warning("[Skills] Duplicate tool %r from %s ignored", tool.name, names)
                    continue
                self._routes[tool.name] = session
                self._tools.append(tool)
        logger.info(
            "[Skills] %d tool(s) discovered from %d server(s)", len(self._tools), len(self._sessions)
        )

    def tools(self) -> list[MCPTool]:
        return self._tools

    def call_tool(self, name: str, args: dict) -> str:
        return self._routes[name].call_tool(name, args)

    def stop(self) -> None:
        for session in self._sessions:
            session.stop()
        self._sessions.clear()
