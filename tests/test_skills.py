from pathlib import Path

import pytest

from src.modules.sandbox import _mounts
from src.modules.skills import SKILLS_DIR, SkillGroup, group_skills, read_metadata


def _write_skill(directory: Path, name: str, deps: list[str]) -> Path:
    dep_lines = "".join(f'#     "{d}",\n' for d in deps)
    path = directory / name
    path.write_text(
        "# /// script\n"
        '# requires-python = ">=3.11"\n'
        "# dependencies = [\n"
        f"{dep_lines}"
        "# ]\n"
        "# ///\n"
        "def register(mcp):\n"
        "    pass\n"
    )
    return path


# --- skill contract -----------------------------------------------------------

def test_every_skill_declares_pep723_metadata_and_register():
    skill_files = [p for p in SKILLS_DIR.glob("*.py") if not p.name.startswith("__")]
    assert skill_files, "no skills found"
    for path in skill_files:
        _, dependencies = read_metadata(path)  # raises if the header is missing
        assert any(d.startswith("mcp") for d in dependencies), f"{path.name} must depend on mcp"
        assert "def register(" in path.read_text(), f"{path.name} missing register(mcp)"


def test_read_metadata_rejects_headerless_file(tmp_path):
    path = tmp_path / "bare.py"
    path.write_text("def register(mcp):\n    pass\n")
    with pytest.raises(ValueError):
        read_metadata(path)


# --- grouping: one env per distinct dependency declaration ---------------------

def test_identical_declarations_share_one_group(tmp_path):
    _write_skill(tmp_path, "a.py", ["mcp"])
    _write_skill(tmp_path, "b.py", ["mcp"])

    groups = group_skills(tmp_path, envs_dir=tmp_path / "envs")

    assert len(groups) == 1
    assert [f.name for f in groups[0].files] == ["a.py", "b.py"]


def test_changed_declaration_moves_skill_to_its_own_group(tmp_path):
    _write_skill(tmp_path, "a.py", ["mcp"])
    _write_skill(tmp_path, "b.py", ["mcp", "pandas==2.2"])

    groups = group_skills(tmp_path, envs_dir=tmp_path / "envs")

    assert len(groups) == 2
    # env path is derived from the declaration: a new declaration gets a fresh
    # env instead of mutating the shared one
    assert groups[0].env != groups[1].env


def test_skill_without_header_is_skipped_not_fatal(tmp_path):
    _write_skill(tmp_path, "good.py", ["mcp"])
    (tmp_path / "bad.py").write_text("def register(mcp):\n    pass\n")

    groups = group_skills(tmp_path, envs_dir=tmp_path / "envs")

    assert [f.name for g in groups for f in g.files] == ["good.py"]


# --- mounts: /workspace is the only writable surface ---------------------------

def _group(env: str) -> SkillGroup:
    return SkillGroup(
        files=(Path("/repo/src/MCP/skills/execution.py"),),
        requires_python=">=3.11",
        dependencies=("mcp",),
        env=Path(env),
    )


def test_workspace_is_the_only_writable_mount(monkeypatch):
    monkeypatch.setattr("src.modules.sandbox.python_dir", lambda: Path("/fake/uv/python"))

    mounts = _mounts(Path("workspace/abc"), [_group("/fake/envs/aaa")])

    writable = {spec["bind"] for spec in mounts.values() if spec["mode"] != "ro"}
    assert writable == {"/workspace"}
    ro_binds = {spec["bind"] for spec in mounts.values() if spec["mode"] == "ro"}
    assert {"/opt/mcp", "/fake/envs/aaa", "/fake/uv/python"} <= ro_binds


def test_group_envs_mount_at_their_host_paths(monkeypatch):
    # venvs reference their base interpreter by absolute host path, so the
    # container must see env and interpreters at the same locations as the host
    monkeypatch.setattr("src.modules.sandbox.python_dir", lambda: Path("/fake/uv/python"))

    mounts = _mounts(Path("workspace/abc"), [_group("/fake/envs/aaa")])

    assert mounts["/fake/envs/aaa"]["bind"] == "/fake/envs/aaa"
    assert mounts["/fake/uv/python"]["bind"] == "/fake/uv/python"
