"""Only command events can report a request to read pinned instructions."""

import json

from code_factory.runs.rules.skill_reads import skill_requests

PIN = "abc1234:.claude/skills/orders/SKILL.md"


def test_command_records_from_both_runtimes() -> None:
    other = PIN.replace(".claude", ".agents")
    command = {"type": "tool_use", "name": "Bash", "input": {"command": f"git show {PIN}"}}
    claude = {"type": "assistant", "message": {"content": [command, command]}}
    item = {"type": "command_execution", "command": f"/bin/zsh -lc 'git show {other}'"}
    codex = {"type": "item.completed", "item": item}
    assert skill_requests(json.dumps(claude) + "\n" + json.dumps(codex)) == [PIN, other]


def test_unrelated_records_and_malformed_lines() -> None:
    message = f"git show {PIN}"
    records = [
        {"type": "user", "text": message},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": message}]}},
        {"type": "item.completed", "item": {"type": "agent_message", "command": message}},
        {
            "type": "item.completed",
            "item": {"type": "command_execution", "command": "echo " + message},
        },
    ]
    assert skill_requests(message + "\n" + "\n".join(map(json.dumps, records))) == []


def test_read_requests_cap_distinct_paths_and_ignore_non_shell_tools() -> None:
    command = "; ".join(f"git show {PIN.replace('orders', str(n))}" for n in range(70))
    blocks = [
        {"type": "tool_use", "name": "Write", "input": {"command": f"git show {PIN}"}},
        {"type": "tool_use", "name": "Bash", "input": {"command": command}},
    ]
    text = json.dumps({"type": "assistant", "message": {"content": blocks}})
    assert skill_requests(text) == [PIN.replace("orders", str(n)) for n in range(64)]
