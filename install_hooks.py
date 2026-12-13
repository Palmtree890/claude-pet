#!/usr/bin/env python3
"""Add (or remove) Claude Pet hooks for Claude Code, Codex, Antigravity and Hermes.

    python3 install_hooks.py install   [claude] [codex] [antigravity] [hermes]
    python3 install_hooks.py uninstall [claude] [codex] [antigravity] [hermes]

With no agent names, every agent that is installed on this machine is used.
Each file is backed up to <file>.claude-pet.bak before it is changed.

Every hook just POSTs the hook's JSON to the pet. If the pet isn't running,
curl fails instantly, so the agents are never slowed down or blocked.
"""
import json
import os
import re
import shutil
import stat
import sys

PORT = os.environ.get("CLAUDE_PET_PORT", "47319")
MARK = "# claude-pet"
NAME = "claude-pet"          # Antigravity: hooks are grouped under a name


def curl(src):
    return (f"curl -s -m 1 -X POST -H 'Content-Type: application/json' --data-binary @- "
            f"'http://127.0.0.1:{PORT}/event?src={src}' >/dev/null 2>&1")


AGENTS = {
    "claude": {
        "file": "~/.claude/settings.json",
        "detect": ["~/.claude"],
        "label": "Claude Code",
    },
    "codex": {
        "file": "~/.codex/hooks.json",
        "detect": ["~/.codex"],
        "label": "Codex",
    },
    "antigravity": {
        "file": "~/.gemini/config/hooks.json",
        "detect": ["~/.gemini/config", "~/.gemini/antigravity-cli", "~/.gemini/antigravity"],
        "label": "Antigravity",
    },
    "hermes": {
        "file": "~/.hermes/config.yaml",
        "detect": ["~/.hermes/config.yaml"],
        "label": "Hermes",
    },
}

# Hermes runs hook commands without a shell, so it gets a tiny script to call.
HERMES_SCRIPT = "~/.hermes/agent-hooks/claude-pet.sh"
HERMES_EVENTS = ("on_session_start", "pre_llm_call", "pre_tool_call", "post_tool_call", "post_llm_call",
                 "on_session_end", "agent_loop_stopped", "on_human_input_request", "on_human_input_resolved")
BEGIN = "# >>> claude-pet hooks (managed by claude-pet/install_hooks.py) >>>"
END = "# <<< claude-pet hooks <<<"


def claude_hooks():
    entry = {"type": "command", "command": f"{curl('claude')} || true {MARK}", "timeout": 2}
    hooks = {ev: [{"matcher": "*", "hooks": [entry]}] for ev in ("PreToolUse", "PostToolUse")}
    for ev in ("UserPromptSubmit", "Notification", "Stop", "SessionStart", "SessionEnd"):
        hooks[ev] = [{"hooks": [entry]}]
    return hooks


def codex_hooks():
    # async: Codex doesn't wait for us, and our (empty) output is never read
    entry = {"type": "command", "command": f"{curl('codex')} || true {MARK}", "timeout": 3, "async": True}
    sync = {"type": "command", "command": f"{curl('codex')} || true {MARK}", "timeout": 2}
    hooks = {}
    for ev in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PermissionRequest",
               "PreCompact", "Stop"):
        hooks[ev] = [{"hooks": [entry]}]
    for ev in ("SessionEnd", "Interrupt"):
        hooks[ev] = [{"hooks": [sync]}]
    return hooks


def antigravity_hooks():
    # Antigravity reads a JSON answer from stdout, so always print {} (= "carry on").
    # No PreToolUse: its answer is a permission decision, and we don't want any say in that.
    h = {"type": "command", "command": f"{curl('antigravity')}; echo '{{}}'", "timeout": 3}
    return {
        "SessionStart": [h],
        "PreInvocation": [h],
        "PostToolUse": [{"matcher": "*", "hooks": [h]}],
        "Stop": [h],
    }


def load(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as fh:
        text = fh.read().strip()
    return json.loads(text) if text else {}


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        shutil.copy2(path, path + ".claude-pet.bak")
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def strip_marked(hooks):
    """Remove our entries from a Claude/Codex style hooks map, leaving others alone."""
    for event in list(hooks):
        groups = []
        for group in hooks[event]:
            kept = [h for h in group.get("hooks", []) if MARK not in h.get("command", "")]
            if kept:
                groups.append({**group, "hooks": kept})
        if groups:
            hooks[event] = groups
        else:
            del hooks[event]


def hermes_apply(path, install):
    """Hermes keeps its settings in a commented YAML file, so we edit it as text:
    our hooks live in a clearly marked block that we can find and remove again."""
    script = os.path.expanduser(HERMES_SCRIPT)
    with open(path) as fh:
        text = fh.read()
    text = re.sub(r"\n*" + re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", "\n", text, flags=re.S)
    if install:
        if re.search(r"^hooks:", text, flags=re.M):
            print(f"  Hermes       skipped: {path} already has a 'hooks:' section. Add these events to it,")
            print(f"               each with  command: \"{script}\" : {', '.join(HERMES_EVENTS)}")
            return False
        os.makedirs(os.path.dirname(script), exist_ok=True)
        with open(script, "w") as fh:
            fh.write("#!/bin/sh\n# Claude Pet: forward this Hermes hook event to the pet. Never blocks Hermes.\n"
                     f"{curl('hermes')}\nexit 0\n")
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        block = [BEGIN, "hooks:"]
        for ev in HERMES_EVENTS:
            block += [f"  {ev}:", f'    - command: "{script}"', "      timeout: 3"]
        block.append(END)
        text = text.rstrip("\n") + "\n\n" + "\n".join(block) + "\n"
    else:
        if os.path.exists(script):
            os.remove(script)
    shutil.copy2(path, path + ".claude-pet.bak")
    with open(path + ".tmp", "w") as fh:
        fh.write(text)
    os.replace(path + ".tmp", path)
    return True


def apply(agent, install):
    path = os.path.expanduser(AGENTS[agent]["file"])
    if not install and not os.path.exists(path):
        return
    if agent == "hermes":
        if hermes_apply(path, install):
            print(f"  Hermes       hooks {'installed in' if install else 'removed from'} {path}")
        return
    data = load(path)
    if agent == "antigravity":
        data.pop(NAME, None)
        if install:
            data[NAME] = antigravity_hooks()
    else:
        hooks = data.setdefault("hooks", {})
        strip_marked(hooks)
        if install:
            for ev, groups in (claude_hooks() if agent == "claude" else codex_hooks()).items():
                hooks.setdefault(ev, []).extend(groups)
        if not hooks:
            data.pop("hooks", None)
    save(path, data)
    verb = "installed in" if install else "removed from"
    print(f"  {AGENTS[agent]['label']:<12} hooks {verb} {path}")


def detected():
    return [a for a, info in AGENTS.items()
            if any(os.path.exists(os.path.expanduser(p)) for p in info["detect"])]


def main():
    args = sys.argv[1:] or ["install"]
    action, names = args[0], args[1:]
    if action not in ("install", "uninstall") or any(n not in AGENTS for n in names):
        sys.exit(f"usage: install_hooks.py [install|uninstall] [{'] ['.join(AGENTS)}]")
    targets = names or (detected() if action == "install" else list(AGENTS))
    if not targets:
        print("No supported agents found (Claude Code, Codex, Antigravity, Hermes).")
    for agent in targets:
        apply(agent, action == "install")
    if action == "install" and "codex" in targets:
        print("  Codex: open Codex and run /hooks once to review and trust the new hooks.")
    if action == "install" and "hermes" in targets:
        print("  Hermes: approve the hooks when `hermes chat` asks (once). The desktop app and gateway")
        print("          never ask, see the README.")


if __name__ == "__main__":
    main()
