import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.modules.skills import SKILLS_DIR
from src.tools import load_image as li


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


files = _load(SKILLS_DIR / "files.py")
pdf = _load(SKILLS_DIR / "pdf.py")
server = _load(SKILLS_DIR.parent / "server.py")


# --- containment: tool paths cannot leave /workspace ----------------------------

@pytest.mark.parametrize("skill", [files, pdf])
@pytest.mark.parametrize("bad", ["../etc/passwd", "/etc/passwd", "a/../../etc", "/workspace/../root"])
def test_resolve_rejects_escapes(skill, bad):
    with pytest.raises(ValueError):
        skill._resolve(bad)


@pytest.mark.parametrize("ok, resolved", [
    ("notes.txt", "/workspace/notes.txt"),
    ("/workspace/a/b.txt", "/workspace/a/b.txt"),
    ("a/./b.txt", "/workspace/a/b.txt"),
    (".", "/workspace"),
])
def test_resolve_accepts_workspace_paths(ok, resolved):
    assert str(files._resolve(ok)) == resolved


# --- files skill ----------------------------------------------------------------

def test_write_read_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "_BASE", tmp_path)
    files.write_file("sub/notes.txt", "hola\nadios")
    assert files.read_file("sub/notes.txt") == "hola\nadios"


def test_read_file_offset_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "_BASE", tmp_path)
    files.write_file("n.txt", "\n".join(f"line{i}" for i in range(10)))
    assert files.read_file("n.txt", offset=2, limit=2) == "line2\nline3"


def test_read_file_truncates_large_output(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "_BASE", tmp_path)
    files.write_file("big.txt", "x" * 20_000)
    out = files.read_file("big.txt")
    assert "truncated" in out
    assert len(out) < 20_000


def test_read_missing_file_is_error_message(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "_BASE", tmp_path)
    assert files.read_file("nope.txt").startswith("Error:")


def test_list_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "_BASE", tmp_path)
    files.write_file("a.txt", "x")
    (tmp_path / "sub").mkdir()
    out = files.list_dir(".")
    assert "a.txt (1 bytes)" in out
    assert "sub/" in out
    assert files.list_dir("sub") == "(empty)"


# --- pdf skill: error paths run host-side without pypdf --------------------------

def test_read_pdf_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "_BASE", tmp_path)
    assert pdf.read_pdf("nope.pdf").startswith("Error:")


# --- load_image: host-side, workspace-scoped, symlink-safe -----------------------

_PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def _activate(monkeypatch, workspace: Path):
    monkeypatch.setattr(li, "get_active", lambda: SimpleNamespace(workspace=workspace))


def test_load_image_returns_image_block(tmp_path, monkeypatch):
    _activate(monkeypatch, tmp_path)
    (tmp_path / "pic.png").write_bytes(_PNG)
    blocks = li.load_image.func("pic.png")
    assert blocks[0]["type"] == "text"
    assert blocks[1]["type"] == "image_url"
    assert blocks[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_load_image_accepts_workspace_prefixed_path(tmp_path, monkeypatch):
    _activate(monkeypatch, tmp_path)
    (tmp_path / "pic.png").write_bytes(_PNG)
    assert isinstance(li.load_image.func("/workspace/pic.png"), list)


def test_load_image_rejects_symlink_escape(tmp_path, monkeypatch):
    # the agent controls the workspace and this runs host-side: a planted
    # symlink must not let it read host files
    _activate(monkeypatch, tmp_path)
    (tmp_path / "sneaky.png").symlink_to("/etc/hostname")
    assert "escapes /workspace" in li.load_image.func("sneaky.png")


def test_load_image_rejects_non_image(tmp_path, monkeypatch):
    _activate(monkeypatch, tmp_path)
    (tmp_path / "doc.txt").write_text("x")
    assert "unsupported image type" in li.load_image.func("doc.txt")


def test_load_image_missing_file(tmp_path, monkeypatch):
    _activate(monkeypatch, tmp_path)
    assert "not found" in li.load_image.func("nope.png")


def test_vision_tools_gated_on_model_capability(monkeypatch):
    monkeypatch.setattr(li, "_supports_vision", lambda model, base_url: False)
    assert li.vision_tools() == []
    monkeypatch.setattr(li, "_supports_vision", lambda model, base_url: True)
    assert li.vision_tools() == [li.load_image]


# --- governance: content-block results reach the ToolMessage untouched -----------

def test_governance_passes_content_blocks_through():
    from src.classes import PolicyEngine, Tool, ToolCall, Verdict
    from src.modules.governance import Governance

    blocks = [{"type": "text", "text": "x"}]
    engine = PolicyEngine([Tool(name="img", fn=lambda **kw: blocks, default=Verdict.AUTO_ALLOW)])
    content = Governance(lambda: engine)._handle(
        engine, ToolCall(name="img", args={}), Verdict.AUTO_ALLOW, "", None
    )
    assert content == blocks


# --- server wiring: the real skills register their tools --------------------------

def test_group_server_loads_file_and_pdf_tools():
    mcp = server.FastMCP("test")
    server.load_skills(mcp, ["files.py", "pdf.py"], skills_dir=SKILLS_DIR)
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert {"read_file", "write_file", "list_dir", "read_pdf"} <= names
