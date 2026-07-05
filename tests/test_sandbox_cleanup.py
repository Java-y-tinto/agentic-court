# Workspace lifecycle: a session's workspace directory is removed with the
# session, and the startup sweep clears whatever a hard-killed run left behind.

from docker.errors import DockerException

import src.modules.sandbox as sandbox_mod
from src.modules.sandbox import Sandbox, cleanup_stale_sandboxes


def _sandbox(monkeypatch, session_id, root):
    monkeypatch.setattr(sandbox_mod.docker, "from_env", lambda: object())
    return Sandbox(session_id, root)


def test_stop_removes_workspace_with_contents(monkeypatch, tmp_path):
    sb = _sandbox(monkeypatch, "sess1", tmp_path)
    sb._workspace.mkdir(parents=True)
    (sb._workspace / "out.txt").write_text("result")

    sb.stop()

    assert not sb._workspace.exists()


def test_stop_removes_symlinks_without_following_them(monkeypatch, tmp_path):
    target = tmp_path / "host-file.txt"
    target.write_text("host data")
    sb = _sandbox(monkeypatch, "sess2", tmp_path / "ws")
    sb._workspace.mkdir(parents=True)
    (sb._workspace / "link").symlink_to(target)

    sb.stop()

    assert not sb._workspace.exists()
    assert target.read_text() == "host data"  # the agent-planted link, not its target


def test_startup_sweep_removes_leftover_workspaces(monkeypatch, tmp_path):
    def no_docker():
        raise DockerException("unreachable")

    monkeypatch.setattr(sandbox_mod.docker, "from_env", no_docker)
    leftover = tmp_path / "old-session"
    leftover.mkdir()
    (leftover / "artifact.txt").write_text("x")

    cleanup_stale_sandboxes(workspace_root=tmp_path)  # docker being down must not stop the sweep

    assert not leftover.exists()


class _DummyDocker:
    class containers:
        @staticmethod
        def list(**kwargs):
            return []


def test_startup_sweep_skips_symlinked_dirs(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox_mod.docker, "from_env", lambda: _DummyDocker())
    real = tmp_path / "real-dir-outside-root"
    real.mkdir()
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "planted-link").symlink_to(real)

    cleanup_stale_sandboxes(workspace_root=root)

    assert real.exists()  # never traversed or removed through the link
