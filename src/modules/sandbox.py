# Per-session container sandbox. Approved tool calls execute inside an isolated
# gVisor container instead of on the host. The session workspace directory is the
# only surface shared between host and agent: the user drops inputs there and
# collects outputs from it; nothing else crosses the boundary. No network.
#
# Tooling is served by per-skill MCP servers (src/MCP/skills/) running inside
# the container; the host talks to them over stdio via `docker exec` (see
# src/modules/skills.py and src/modules/mcp_client.py).

import os
import shutil
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import docker
from docker.errors import APIError, DockerException, ImageNotFound

from .logger import logger
from .skills import SkillGroup, SkillSet, group_skills, prepare_envs, python_dir

# Name prefix for session containers, so a startup sweep can find and remove any
# left behind by a run that exited before it could stop its own sandbox.
NAME_PREFIX = "sentinel-sandbox-"

# The hardening every sentinel container runs with — shared with
# scripts/bench_cold_start.py so the benchmark always measures the real flags.
# The user mapping matches the host user, so workspace files stay readable on
# the host and the agent isn't root inside the container.
HARDENING = dict(
    network_mode="none",
    mem_limit="512m",
    pids_limit=128,
    nano_cpus=1_000_000_000,  # 1 CPU
    user=f"{os.getuid()}:{os.getgid()}",
    cap_drop=["ALL"],
    security_opt=["no-new-privileges"],
    read_only=True,
    tmpfs={"/tmp": "size=64m"},
)

# MCP skills, mounted read-only at /opt/mcp inside the container.
_MCP_DIR = Path(__file__).resolve().parents[1] / "MCP"


def _mounts(workspace: Path, groups: list[SkillGroup]) -> dict[str, dict[str, str]]:
    """Volume spec for a session container. /workspace is the ONLY writable
    mount. Read-only is load-bearing everywhere else: skills and their
    environments are Python the MCP servers execute, so a writable mount would
    let the agent drop code there and self-grant tools (or poison a later
    session). Group envs and uv's managed interpreters are mounted at their host
    paths, because the venvs link to their base interpreter by absolute path."""
    mounts = {
        str(workspace.resolve()): {"bind": "/workspace", "mode": "rw"},
        str(_MCP_DIR): {"bind": "/opt/mcp", "mode": "ro"},
    }
    if groups:
        base = str(python_dir())
        mounts[base] = {"bind": base, "mode": "ro"}
        for group in groups:
            mounts[str(group.env)] = {"bind": str(group.env), "mode": "ro"}
    return mounts


class SandboxNotActive(RuntimeError):
    pass


def cleanup_stale_sandboxes() -> None:
    """Remove session containers left over from a previous run (e.g. one killed
    before it could stop its sandbox). Workspace directories are deliberately
    NOT swept: workspaces persist across sessions so a new chat never destroys
    the user's files."""
    try:
        client = docker.from_env()
        stale = client.containers.list(all=True, filters={"name": NAME_PREFIX})
    except DockerException as exc:
        logger.warning("[Sandbox] Could not sweep stale sandboxes: %s", exc)
        stale = []
    for container in stale:
        try:
            container.remove(force=True)
            logger.info("[Sandbox] Swept stale container %s", container.name)
        except APIError as exc:
            logger.warning("[Sandbox] Failed to remove %s: %s", container.name, exc)


def _remove_workspace(path: Path) -> None:
    try:
        shutil.rmtree(path)  # does not follow symlinks, so links can't reach host paths
        logger.info("[Sandbox] Removed workspace %s", path)
    except OSError as exc:
        logger.warning("[Sandbox] Failed to remove workspace %s: %s", path, exc)


# ContextVar instead of a module global so concurrent sessions (each entering
# its own sandbox in its own thread or async task) don't clobber each other.
_active: ContextVar["Sandbox | None"] = ContextVar("active_sandbox", default=None)


def get_active() -> "Sandbox":
    sandbox = _active.get()
    if sandbox is None:
        raise SandboxNotActive("No sandbox session is active")
    return sandbox


class Sandbox:
    def __init__(
        self,
        session_id: str,
        workspace_root: Path,
        image: str = "python:3.13-slim",
        runtime: str = "runsc",
        skill_env: dict[str, dict[str, str]] | None = None,
    ):
        self._session_id = session_id
        self._workspace = workspace_root / session_id
        self._image = image
        self._runtime = runtime
        self._skill_env = skill_env or {}
        self._client = docker.from_env()
        self._container = None
        self._skills: SkillSet | None = None

    @property
    def workspace(self) -> Path:
        return self._workspace

    @property
    def skills(self) -> SkillSet:
        return self._skills

    def start(self) -> None:
        self._workspace.mkdir(parents=True, exist_ok=True)

        # Host-side, before the container exists: uv builds one isolated env
        # per dependency-declaration group here (the only place network is
        # available), and the env paths feed the read-only mounts below.
        groups = prepare_envs(group_skills())

        try:
            self._client.images.get(self._image)
        except ImageNotFound:
            logger.info(f"[Sandbox] Pulling image {self._image} (first run only)...")
            self._client.images.pull(self._image)

        try:
            self._container = self._client.containers.run(
                self._image,
                command=["sleep", "infinity"],
                name=f"{NAME_PREFIX}{self._session_id[:8]}",
                runtime=self._runtime,
                **HARDENING,
                volumes=_mounts(self._workspace, groups),
                working_dir="/workspace",
                detach=True,
            )
        except APIError as e:
            if "runtime" in str(e).lower():
                raise RuntimeError(
                    f"Container runtime '{self._runtime}' is not available in Docker. "
                    "Install gVisor with: sudo bash scripts/setup-gvisor.sh "
                    "(or set SANDBOX_RUNTIME=runc to run without kernel-level isolation)"
                ) from e
            raise

        logger.info(
            f"[Sandbox] Started {self._container.name} "
            f"(runtime={self._runtime}, workspace={self._workspace})"
        )

        self._skills = SkillSet(groups, self._container.name, skill_env=self._skill_env)
        self._skills.start()

    def stop(self, *, remove_workspace: bool = False) -> None:
        """Stop the container. The workspace is kept by default — it survives
        the session (and app restarts) so a new chat never destroys the user's
        files; pass remove_workspace=True to discard it explicitly."""
        if self._skills is not None:
            self._skills.stop()
            self._skills = None
        if self._container is not None:
            try:
                self._container.remove(force=True)
                logger.info(f"[Sandbox] Removed {self._container.name}")
            except APIError as e:
                logger.warning(f"[Sandbox] Failed to remove container: {e}")
            finally:
                self._container = None
        if remove_workspace and self._workspace.exists():
            _remove_workspace(self._workspace)

    @contextmanager
    def activate(self):
        """Bind this already-started sandbox as the active one for the current
        context, without touching the container lifecycle. For server/UI use,
        where ContextVars don't cross threads: call start() once per session,
        activate() around each request, stop() on session end."""
        token = _active.set(self)
        try:
            yield self
        finally:
            _active.reset(token)

    def __enter__(self) -> "Sandbox":
        self.start()
        self._token = _active.set(self)
        return self

    def __exit__(self, *_: object) -> bool:
        _active.reset(self._token)
        self.stop()
        return False
