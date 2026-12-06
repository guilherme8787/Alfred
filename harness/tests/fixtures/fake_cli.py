"""CLIs fake (claude/codex) controlados por arquivo de modo; registram cada chamada."""
import json
import stat
import sys
import textwrap
from pathlib import Path

SCRIPT = textwrap.dedent('''\
    #!{py}
    import json, os, sys, time
    state = {state!r}
    a = sys.argv[1:]
    if a == ["--version"]:
        print("{version}"); sys.exit(0)
    if a == ["auth", "status"]:
        print(json.dumps({{"loggedIn": os.environ.get("FAKE_LOGIN", "1") == "1", "authMethod": "fake"}}))
        sys.exit(0 if os.environ.get("FAKE_LOGIN", "1") == "1" else 1)
    if a == ["login", "status"]:
        if os.environ.get("FAKE_LOGIN", "1") == "1":
            print("Logged in using ChatGPT"); sys.exit(0)
        print("Not logged in"); sys.exit(1)
    if a in (["--help"], ["exec", "--help"]):
        print("  -p, --print\\n  --output-format <f>\\n  --tools <t>\\n  --no-session-persistence\\n"
              "  --strict-mcp-config\\n  --json\\n  -s, --sandbox <m>\\n  --skip-git-repo-check\\n  --ephemeral\\n"
              "  -m, --model <MODEL>")
        sys.exit(0)
    prompt = sys.stdin.read()
    with open(os.path.join(state, "calls.jsonl"), "a") as fh:
        fh.write(json.dumps({{"argv": a, "stdin": prompt, "pid": os.getpid()}}) + "\\n")
    queue = os.path.join(state, "queue.json")
    items = json.load(open(queue)) if os.path.exists(queue) else []
    item = items.pop(0) if items else {{"kind": "ok", "text": "{{}}"}}
    json.dump(items, open(queue, "w"))
    kind = item["kind"]
    if kind == "sleep":
        time.sleep(item.get("seconds", 30))
    if "{flavor}" == "claude":
        if kind == "ok":
            print(json.dumps({{"type": "result", "is_error": False, "result": item["text"], "stop_reason": "end_turn",
                              "total_cost_usd": item.get("cost", 0.001)}}))
        elif kind == "hard_refusal":
            print(json.dumps({{"type": "result", "is_error": False, "result": "", "stop_reason": "refusal"}}))
        elif kind == "auth":
            print(json.dumps({{"type": "result", "is_error": True, "result": "Invalid API key · Please run /login"}}))
            sys.exit(1)
        elif kind == "unavailable":
            sys.stderr.write("API Error: 503 Service Unavailable"); sys.exit(1)
        elif kind == "unknown_exit":
            sys.stderr.write("algo deu errado"); sys.exit(1)
        elif kind == "modelo_invalido":
            m = a[a.index("--model") + 1] if "--model" in a else "?"
            sys.stderr.write("API Error: 404 model not found: " + m); sys.exit(1)
        elif kind == "rate":
            sys.stderr.write("429 rate limit retry-after: 1"); sys.exit(1)
    else:
        if kind == "modelo_invalido":
            m = a[a.index("--model") + 1] if "--model" in a else "?"
            sys.stderr.write("error: model not found: " + m); sys.exit(1)
        def ev(o): print(json.dumps(o))
        ev({{"type": "turn.started"}})
        if kind == "ok":
            ev({{"type": "item.completed", "item": {{"type": "agent_message", "text": item["text"]}}}})
        elif kind == "tool":
            ev({{"type": "item.completed", "item": {{"type": "command_execution", "command": "ls"}}}})
            ev({{"type": "item.completed", "item": {{"type": "agent_message", "text": "feito"}}}})
        ev({{"type": "turn.completed", "usage": {{"output_tokens": 3}}}})
''')


class FakeCli:
    def __init__(self, root: Path, flavor: str) -> None:
        self.state = root / f"{flavor}-state"
        self.state.mkdir(parents=True, exist_ok=True)
        self.path = root / flavor
        version = "2.1.332 (Claude Code)" if flavor == "claude" else "codex-cli 0.164.0"
        self.path.write_text(SCRIPT.format(py=sys.executable, state=str(self.state), flavor=flavor, version=version))
        self.path.chmod(self.path.stat().st_mode | stat.S_IEXEC)

    def queue(self, *items: dict) -> None:
        (self.state / "queue.json").write_text(json.dumps(list(items)))

    def calls(self) -> list:
        f = self.state / "calls.jsonl"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []
