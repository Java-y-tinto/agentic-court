# Persisted desktop-app settings (.sentinel-ui.json at the repo root, gitignored).
# One flat JSON document; load() reads it, save() writes it, apply() pushes the
# values into the backend (env vars read per call + policy overrides), so
# "applied at next session start" holds without a restart.

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from src.modules.connections import Connection
from src.modules.logger import logger
from src.modules.models import ModelSelection, default_selection
from src.tools.policy import set_tool_default

SETTINGS_PATH = Path(__file__).resolve().parents[2] / ".sentinel-ui.json"

# The pseudo-skill whose "env vars" are host-side process env (e.g. TAVILY_API_KEY).
HOST_WEB_SEARCH = "web_search (host-side)"

# Sandbox skill servers run beside run_shell as the same uid, so anything in
# their env is readable by the agent (/proc/<pid>/environ). Env names shaped
# like a credential are dropped before they reach the container, so a key put
# on a sandbox skill by mistake can't break credential blindness. Host-side
# secrets belong on HOST_WEB_SEARCH, which never touches the sandbox.
_SECRET_HINT = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.IGNORECASE)


@dataclass
class AppSettings:
    connections: list[Connection] = field(default_factory=list)
    # Role -> model spec ("" = agent's model; agent "" = env default)
    roles: dict[str, str] = field(default_factory=lambda: {"agent": "", "worker": "", "inspector": "", "judge": ""})
    max_iterations: int = 3
    max_tool_rounds: int = 8
    max_web_searches: int = 20  # per session; 0 = unlimited
    ctx_budget: int = 8000
    memory_on: bool = True
    runtime: str = "runsc"
    policy_overrides: dict[str, str] = field(default_factory=dict)  # tool -> allow|ask|deny
    skill_env: dict[str, dict[str, str]] = field(default_factory=dict)  # skill file -> {KEY: value}
    skill_reviews: dict[str, dict[str, str]] = field(default_factory=dict)  # file -> {sha256, date}

    def save(self) -> None:
        SETTINGS_PATH.write_text(json.dumps(asdict(self), indent=2))

    def apply(self) -> None:
        os.environ["MAX_ITERATIONS"] = str(self.max_iterations)
        os.environ["MAX_TOOL_ROUNDS"] = str(self.max_tool_rounds)
        os.environ["MAX_WEB_SEARCHES"] = str(self.max_web_searches)
        os.environ["MAX_CONTEXT_TOKENS"] = str(self.ctx_budget)
        os.environ["MEMORY"] = "on" if self.memory_on else "off"
        for tool, level in self.policy_overrides.items():
            set_tool_default(tool, level)
        # Host-side env vars (the web_search pseudo-skill) go into this process,
        # never near the sandbox.
        for key, value in self.skill_env.get(HOST_WEB_SEARCH, {}).items():
            os.environ[key] = value

    def selection(self) -> ModelSelection:
        agent = self.roles.get("agent", "") or default_selection().model
        return ModelSelection(
            model=agent,
            judge=self.roles.get("judge", "") or agent,
            worker=self.roles.get("worker", ""),
            inspector=self.roles.get("inspector", ""),
        )

    def sandbox_skill_env(self) -> dict[str, dict[str, str]]:
        """Env vars for skill server processes only: host-side pseudo-skills and
        credential-shaped names are excluded (credential blindness)."""
        safe: dict[str, dict[str, str]] = {}
        for skill, env in self.skill_env.items():
            if skill == HOST_WEB_SEARCH:
                continue
            kept = {k: v for k, v in env.items() if not _SECRET_HINT.search(k)}
            dropped = set(env) - set(kept)
            if dropped:
                logger.warning(
                    "[UI] Dropping credential-shaped env %s from sandbox skill %r "
                    "(would break credential blindness)", sorted(dropped), skill,
                )
            if kept:
                safe[skill] = kept
        return safe


def load() -> AppSettings:
    if not SETTINGS_PATH.exists():
        return AppSettings()
    try:
        raw = json.loads(SETTINGS_PATH.read_text())
        raw["connections"] = [Connection(**c) for c in raw.get("connections", [])]
        # Keys a removed setting left behind must not reset the whole file.
        known = {f.name for f in fields(AppSettings)}
        return AppSettings(**{k: v for k, v in raw.items() if k in known})
    except (json.JSONDecodeError, TypeError) as exc:
        # A hand-edited file that no longer parses must not brick the app.
        from src.modules.logger import logger

        logger.warning("[UI] Could not read %s, using defaults: %s", SETTINGS_PATH, exc)
        return AppSettings()
