# The fallback that turns tool calls a model wrote as markdown/tagged JSON
# into real tool_calls (src/agent/agent.py::_recover_tool_calls).

from src.agent.agent import _recover_tool_calls

NAMES = {"run_python", "run_shell"}


def test_two_fenced_calls_recovered():
    content = (
        'First:\n```json\n{"name": "run_python", "arguments": {"code": "print(1)"}}\n```\n'
        'then:\n```json\n{"name": "run_shell", "arguments": {"command": "ls"}}\n```'
    )
    calls = _recover_tool_calls(content, NAMES)
    assert [c["name"] for c in calls] == ["run_python", "run_shell"]
    assert calls[0]["args"] == {"code": "print(1)"}
    assert calls[0]["id"] != calls[1]["id"]


def test_json_array_and_qwen_tags():
    array = '```json\n[{"name": "run_shell", "args": {"command": "ls"}}]\n```'
    tagged = '<tool_call>{"name": "run_python", "arguments": {"code": "x"}}</tool_call>'
    assert len(_recover_tool_calls(array, NAMES)) == 1
    assert len(_recover_tool_calls(tagged, NAMES)) == 1


def test_ordinary_markdown_untouched():
    assert _recover_tool_calls("Here is code:\n```python\nprint(1)\n```", NAMES) == []
    assert _recover_tool_calls('```json\n{"name": "made_up_tool", "arguments": {}}\n```', NAMES) == []
    assert _recover_tool_calls("plain answer, no calls", NAMES) == []
