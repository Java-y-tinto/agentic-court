# Workspace lifecycle: workspaces persist across sessions (a new chat must
# never destroy the user's files); removal only happens when explicitly asked,
# and the startup sweep touches containers, not workspaces.

from docker.errors import DockerException

import src.modules.sandbox as sandbox_mod
from src.modules.sandbox import Sandbox, cleanup_stale_sandboxes


def _sandbox(monkeypatch, session_id, root):
    monkeypatch.setattr(sandbox_mod.docker, "from_env", lambda: object())
    return Sandbox(session_id, root)


def test_stop_keeps_workspace_by_default(monkeypatch, tmp_path):
    sb = _sandbox(monkeypatch, "sess1", tmp_path)
    sb._workspace.mkdir(parents=True)
    (sb._workspace / "out.txt").write_text("result")

    sb.stop()

    assert (sb._workspace / "out.txt").read_text() == "result"


def test_explicit_remove_deletes_workspace_with_contents(monkeypatch, tmp_path):
    sb = _sandbox(monkeypatch, "sess1", tmp_path)
    sb._workspace.mkdir(parents=True)
    (sb._workspace / "out.txt").write_text("result")

    sb.stop(remove_workspace=True)

    assert not sb._workspace.exists()


def test_explicit_remove_deletes_symlinks_without_following_them(monkeypatch, tmp_path):
    target = tmp_path / "host-file.txt"
    target.write_text("host data")
    sb = _sandbox(monkeypatch, "sess2", tmp_path / "ws")
    sb._workspace.mkdir(parents=True)
    (sb._workspace / "link").symlink_to(target)

    sb.stop(remove_workspace=True)

    assert not sb._workspace.exists()
    assert target.read_text() == "host data"  # the agent-planted link, not its target


def test_startup_sweep_survives_docker_down(monkeypatch):
    def no_docker():
        raise DockerException("unreachable")

    monkeypatch.setattr(sandbox_mod.docker, "from_env", no_docker)
    cleanup_stale_sandboxes()  # must not raise


class _DummyDocker:
    class containers:
        @staticmethod
        def list(**kwargs):
            return []


def test_startup_sweep_leaves_workspaces_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox_mod.docker, "from_env", lambda: _DummyDocker())
    leftover = tmp_path / "old-session"
    leftover.mkdir()
    (leftover / "artifact.txt").write_text("x")

    cleanup_stale_sandboxes()

    assert (leftover / "artifact.txt").exists()
