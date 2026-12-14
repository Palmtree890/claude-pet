#!/usr/bin/env python3
"""Claude Pet for Linux — a tiny pixel Claude that lives in a fake "dynamic
island" at the top of your screen and reacts to Claude Code (via hooks).

  * hover the island to expand it (click to keep it open)
  * drag the island anywhere; drop it near the top to snap back into a notch
  * drag the pet out of the island to let it roam; drop it on the island to dock

Listens on http://127.0.0.1:47319:
  POST /event   Claude Code hook JSON, or {"pet_state": "...", "tool": "..."}
  GET  /state   current state as JSON
  GET  /health  "ok"
"""
import collections
import json
import math
import os
import random
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_foreign("cairo")
import cairo  # noqa: E402
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

try:  # lets the pet land on top of other windows
    gi.require_version("Wnck", "3.0")
    from gi.repository import Wnck  # noqa: E402
except (ValueError, ImportError):
    Wnck = None

PORT = int(os.environ.get("CLAUDE_PET_PORT", "47319"))
CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "claude-pet")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

GW, GH = 46, 23        # pet canvas in sprite pixels
S = 4.0                # current screen pixels per sprite pixel (set per draw)
FLOAT_S = 4            # scale of the free-roaming pet
FEET = 21 * FLOAT_S    # pet window y -> where its feet touch
MID = 16 * FLOAT_S     # pet window x -> middle of its body
GRAVITY, MAX_FALL = 1.5, 38   # px per tick
THROW_MAX = 60         # px per tick, the fastest the pet can be thrown
AIR_DRAG = 0.985       # horizontal speed kept per tick in the air
JET_SPEED = 14         # px per tick, top speed on the jetpack
JUMP_CHANCE = 0.0015   # per tick while idle on something: a jump every ~20 s on average
CHUTE_AFTER = 6        # ticks of free fall before the parachute opens
CHUTE_FALL = 3.0       # px per tick under an open parachute
TICK_MS = 25           # render tick; pet logic runs every other tick (50 ms)

SLEEP_AFTER = 60.0
STALE_AFTER = 180.0

# island geometry (logical px)
CW, CH = 330, 46       # compact
EW, EH = 460, 212      # expanded
FLARE = 9              # concave "ears" when docked as a notch
TW, TH = 60, 16        # hidden: a small tab with an arrow to bring the island back
IW, IH = EW + 2 * FLARE + 8, EH + 8   # island window

# palette
ORANGE = (0.851, 0.467, 0.341)
ORANGE_HI = (0.918, 0.580, 0.455)
ORANGE_DK = (0.690, 0.341, 0.235)
INK = (0.10, 0.08, 0.07)

# each agent gets its own pet: body, highlight, shade, eyes
PALETTES = {
    "claude": ((0.851, 0.467, 0.341), (0.918, 0.580, 0.455), (0.690, 0.341, 0.235), (0.10, 0.08, 0.07)),
    "codex": ((0.07, 0.07, 0.08), (0.20, 0.21, 0.24), (0.03, 0.03, 0.04), (0.93, 0.94, 0.96)),
    "antigravity": ((0.259, 0.522, 0.957), (0.45, 0.66, 0.98), (0.16, 0.38, 0.78), (0.07, 0.10, 0.20)),
    "hermes": ((0.08, 0.08, 0.09), (0.25, 0.25, 0.27), (0.04, 0.04, 0.05), (0.93, 0.94, 0.96)),
}
BODY, BODY_HI, BODY_DK, EYE = PALETTES["claude"]

# Codex, Antigravity and Hermes pets use the agents' real logos as their bodies.
# The logos ship with the app in images/. To use a different picture, put a
# <agent>.svg or .png in ~/.config/claude-pet/logos/. If no file is found, the pet
# falls back to a drawn body in the palette colours.
IMAGES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "images")
LOGO_SOURCES = {
    "codex": ["codex.svg", "codex.png"],
    "antigravity": ["antigravity.svg", "antigravity.png"],
    "hermes": ["hermes.svg", "hermes.png"],
}
CODEX_GLYPHS = (5.7, 7.9, 18.3, 16.1)     # where ">_" is cut out of the cloud (24-unit viewBox)
CODEX_CURSOR = (12.1, 14.6, 18.3, 16.1)   # the "_"
_logo_cache = {}


def logo_surface(name, size):
    """The agent's logo rendered to a size×size cairo surface, or None."""
    key = (name, size)
    if key not in _logo_cache:
        surf = None
        files = LOGO_SOURCES.get(name, [])
        candidates = [os.path.join(CONFIG_DIR, "logos", f) for f in files] + \
                     [os.path.join(IMAGES_DIR, f) for f in files]
        for path in candidates:
            if not os.path.exists(path):
                continue
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_size(path, size, size)
            except GLib.Error:
                continue
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
            c = cairo.Context(surf)
            Gdk.cairo_set_source_pixbuf(c, pb, (size - pb.get_width()) // 2, (size - pb.get_height()) // 2)
            c.paint()
            break
        _logo_cache[key] = surf
    return _logo_cache[key]
WHITE = (0.98, 0.96, 0.93)
BLUSH = (0.95, 0.45, 0.50)
SHADOW = (0, 0, 0, 0.22)
LAPTOP = (0.62, 0.63, 0.67)
LAPTOP_DK = (0.42, 0.43, 0.47)
SCREEN = (0.11, 0.11, 0.13)
RED = (0.95, 0.36, 0.33)
YELLOW = (0.98, 0.82, 0.30)
GREY = (0.60, 0.60, 0.64)

TOOL_COLORS = {
    "bash": (0.45, 0.85, 0.45),
    "edit": (0.96, 0.62, 0.40),
    "read": (0.98, 0.84, 0.38),
    "web": (0.40, 0.78, 0.95),
    "agent": (0.75, 0.55, 0.95),
    "other": (0.80, 0.80, 0.85),
}
TOOL_VERB = {"bash": "Running a command", "edit": "Editing", "read": "Reading", "web": "Browsing the web",
             "agent": "Delegating to an agent", "other": "Using a tool"}
STATE_LABEL = {"idle": "Resting", "thinking": "Thinking…", "waiting": "Needs you", "happy": "Done!",
               "error": "Hit an error", "sleeping": "Asleep"}
STATE_COLOR = {"idle": GREY, "thinking": ORANGE_HI, "waiting": YELLOW, "happy": (0.55, 0.9, 0.55),
               "error": RED, "sleeping": GREY}
LOG_COLOR = {"prompt": ORANGE_HI, "done": (0.55, 0.9, 0.55), "error": RED, "waiting": YELLOW, **TOOL_COLORS}

BITMAPS = {
    "?": ["111", "001", "011", "000", "010"],
    "!": ["1", "1", "1", "0", "1"],
    "z": ["111", "001", "010", "100", "111"],
    "heart": ["01010", "11111", "11111", "01110", "00100"],
    "spark": ["010", "111", "010"],
    "bash": ["10000", "01000", "00100", "01000", "10111"],
    "edit": ["00011", "00111", "01110", "11100", "11000"],
    "read": ["01110", "10001", "10001", "01110", "00011"],
    "web": ["01110", "10101", "11111", "10101", "01110"],
    "agent": ["11111", "10101", "11111", "01110", "01010"],
    "other": ["01010", "11111", "11011", "11111", "01010"],
}
CODE_GLYPHS = list("{}();=<>/*#$&[]+-_:")


AGENT_NAMES = {"claude": "Claude Code", "codex": "Codex", "antigravity": "Antigravity", "hermes": "Hermes"}


def tool_kind(name):
    """Claude Code (Bash, Edit…), Codex (Bash, apply_patch…) and Antigravity
    (run_command, view_file…) tool names -> bash/edit/read/web/agent/other."""
    n = (name or "").lower()
    if n.startswith("mcp__"):
        n = n.split("__")[-1]
    if n in ("bash", "bashoutput", "killshell", "shell", "local_shell", "exec_command", "unified_exec",
             "execute_code") \
            or "command" in n or "terminal" in n:
        return "bash"
    if n in ("task", "agent", "spawn_agent") or "agent" in n or "delegate" in n:
        return "agent"
    if n in ("edit", "write", "multiedit", "notebookedit", "apply_patch") \
            or any(k in n for k in ("write", "replace", "edit", "patch", "create_file", "delete_file")):
        return "edit"
    if n in ("webfetch", "websearch") or any(k in n for k in ("url", "web", "browser", "http", "fetch")):
        return "web"
    if n in ("read", "grep", "glob", "ls") \
            or any(k in n for k in ("view", "read", "grep", "find", "list", "search", "codebase")):
        return "read"
    return "other"


PATH_KEYS = ("file_path", "notebook_path", "TargetFile", "AbsolutePath", "path", "SearchPath",
             "DirectoryPath", "SearchDirectory")
DETAIL_KEYS = ("description", "command", "CommandLine", *PATH_KEYS, "Url", "url", "urls", "Query", "query",
               "pattern", "Pattern", "prompt", "Task", "goal")


def describe_tool(name, inp, cwd):
    inp = inp if isinstance(inp, dict) else {}

    def path(p):
        p = str(p)
        if cwd and p.startswith(cwd.rstrip("/") + "/"):
            return p[len(cwd.rstrip("/")) + 1:]
        return p.replace(os.path.expanduser("~"), "~", 1)

    if name == "apply_patch":   # Codex: list the files the patch touches
        files = [ln.split(":", 1)[1].strip() for ln in str(inp.get("command", "")).splitlines()
                 if ln.startswith(("*** Update File:", "*** Add File:", "*** Delete File:"))]
        return ", ".join(path(f) for f in files) or "patch"
    if name == "Grep":
        return f'"{inp.get("pattern", "")}"'
    if name == "WebFetch" or "Url" in inp:
        u = inp.get("url") or inp.get("Url") or ""
        return urlparse(u).netloc or u
    for k in DETAIL_KEYS:
        v = inp.get(k)
        if isinstance(v, list):       # Codex sometimes sends ["bash", "-lc", "cmd"]
            v = v[-1] if v else ""
        if v:
            return path(v) if k in PATH_KEYS else str(v)
    if name.startswith("mcp__"):
        return " · ".join(name.split("__")[1:])
    return ""


def text_of(msg):
    """A prompt may be a string or a list of multimodal content parts."""
    if isinstance(msg, list):
        return " ".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in msg)
    return str(msg or "")


def from_hermes(d):
    """Translate a Hermes shell-hook payload into Claude-style events."""
    ev = d.get("hook_event_name", "")
    extra = d.get("extra") or {}
    base = {"cwd": d.get("cwd") or "", "session_id": d.get("session_id") or extra.get("session_id")}
    tool = {"tool_name": d.get("tool_name") or extra.get("tool_name") or "",
            "tool_input": d.get("tool_input") or extra.get("args")}
    if ev == "on_session_start":
        return [{**base, "hook_event_name": "SessionStart"}]
    if ev == "pre_llm_call":       # once per user turn
        return [{**base, "hook_event_name": "UserPromptSubmit", "prompt": text_of(extra.get("user_message"))}]
    if ev == "pre_tool_call":
        return [{**base, "hook_event_name": "PreToolUse", **tool}]
    if ev == "post_tool_call":
        out = {**base, "hook_event_name": "PostToolUse", **tool}
        try:
            res = json.loads(extra.get("result") or "{}")
            if isinstance(res, dict) and (res.get("error") or res.get("success") is False):
                out["tool_response"] = {"is_error": True}
        except (TypeError, ValueError):
            pass
        return [out]
    if ev == "post_llm_call":      # only on a successful turn
        return [{**base, "hook_event_name": "Stop"}]
    if ev == "on_session_end":     # fires after every turn, however it ended
        if extra.get("interrupted"):
            return [{**base, "hook_event_name": "Interrupt"}]
        if not extra.get("completed", True):
            return [{**base, "hook_event_name": "_TurnError", "message": "Turn ended without an answer"}]
        return []
    if ev == "agent_loop_stopped":
        return [{**base, "hook_event_name": "Interrupt"}]
    if ev == "on_human_input_request":
        kind, prompt = extra.get("kind", ""), one_line(extra.get("prompt", ""))
        msg = {"approval": f"Approve? {prompt}", "clarify": f"Asks: {prompt}",
               "sudo": "Needs your sudo password"}.get(kind, prompt or "Waiting for you")
        return [{**base, "hook_event_name": "Notification", "message": msg}]
    if ev == "on_human_input_resolved":
        return [{**base, "hook_event_name": "_Resume"}]
    return []


def from_antigravity(d):
    """Translate an Antigravity hook payload (camelCase) into Claude-style events."""
    ev = d.get("hookEventName", "")
    cwd = d.get("cwd") or (d.get("workspacePaths") or [""])[0]
    base = {"cwd": cwd, "session_id": d.get("conversationId")}
    call = d.get("toolCall") or {}
    if ev == "SessionStart":
        return [{**base, "hook_event_name": "SessionStart"}]
    if ev == "PreInvocation":
        return [{**base, "hook_event_name": "_Invocation", "prompt": d.get("lastUserInput", "")}]
    if ev == "PreToolUse":
        return [{**base, "hook_event_name": "PreToolUse", "tool_name": call.get("name", ""),
                 "tool_input": call.get("args")}]
    if ev == "PostToolUse":
        # Antigravity's PreToolUse hook has to answer a permission decision, so we
        # only listen after each tool: show it, then mark it done (or failed).
        pre = {**base, "hook_event_name": "PreToolUse", "tool_name": call.get("name", ""),
               "tool_input": call.get("args")}
        post = {**base, "hook_event_name": "PostToolUse", "tool_name": call.get("name", ""), "_linger": 2.0}
        if d.get("error"):
            post["tool_response"] = {"is_error": True}
        return [pre, post]
    if ev == "Stop":
        why = d.get("terminationReason", "")
        if why == "USER_CANCELED":
            return [{**base, "hook_event_name": "Interrupt"}]
        if why == "ERROR" or d.get("error"):
            return [{**base, "hook_event_name": "_TurnError", "message": d.get("error") or "Stopped on an error"}]
        return [{**base, "hook_event_name": "Stop"}]
    return []


def pretty_name(folder):
    """Folder name -> display name: claude-pet -> Claude Pet, my_cool_app -> My Cool App.
    Words that already have capitals (iOS, README) are left as they are."""
    words = folder.replace("-", " ").replace("_", " ").split()
    return " ".join(w if any(c.isupper() for c in w) else w[:1].upper() + w[1:] for w in words) or folder


def fmt_dur(sec):
    sec = int(sec)
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m {sec % 60:02d}s"
    return f"{sec // 3600}h {sec % 3600 // 60:02d}m"


def one_line(s, n=200):
    return " ".join(str(s).split())[:n]


# ---- model -------------------------------------------------------------------
class Pet:
    def __init__(self):
        self.state = "idle"
        self.tool = "other"
        self.frame = 0
        self.state_since = time.monotonic()
        self.last_event = time.monotonic()
        self.pending = None
        self.until = None

        self.blink = 0
        self.look = (0, 0)
        self.look_until = 0
        self.hop = 0
        self.hop_len = 1
        self.particles = []
        self.hearts = []

        self.code = []
        self.typed = 0
        self.type_pause = 0
        self.arm_down = False
        self.airborne = False        # dangling from the cursor or falling
        self.walk_dir = 0            # -1 / +1 while strolling along a window top
        self.chute = 0.0             # parachute: 0 packed .. 1 fully open
        self.chute_fold = 0.0        # 1 -> 0 while it collapses after landing
        self.chute_t = 0             # ticks since it opened (for the sway)
        self.fly = (0, 1)            # where the eyes look while it flies through the air
        self.jumping = False         # mid-jump to another window (arms up, no flailing)
        self.crouch = 0              # ticks left of the crouch before a jump
        self.wobble = 0              # ticks since its window last jerked (arms out for balance)
        self.lean = 0.0              # radians it tips over on its feet (a spring, driven by its window)
        self.lean_v = 0.0
        self.bounce = 0.0            # sprite px its body sags (+) or lifts (-) when the window jolts
        self.bounce_v = 0.0
        self.surprise = 0            # ticks left of the "!" when its window vanished
        self.jet = 0.0               # jetpack: 0 stowed .. 1 firing
        self.steps = 0

        # what Claude is up to (for the island)
        self.project = ""
        self.detail = ""
        self.tool_name = ""
        self.turn_start = None
        self.turn_end = None
        self.tool_count = 0
        self.log = collections.deque(maxlen=12)   # (wall time, kind, text)
        self.sessions = {}                        # (agent, session_id) -> last seen
        self.agent = "claude"
        self.claude_busy_until = 0.0              # other agents can't take the pet over before this
        self.last_prompt = {}                     # Antigravity: last prompt per conversation
        self.peek_until = 0.0                     # island auto-expands until then
        self.listeners = []

    # ---- state ---------------------------------------------------------------
    def set_state(self, state, tool=None, duration=None, then="idle"):
        if tool:
            self.tool = tool
        if state != self.state:
            self.state = state
            self.state_since = time.monotonic()
            if state == "happy":
                self.start_hop(10)
            if state == "waiting":
                self.start_hop(8)
        self.until = (time.monotonic() + duration, then) if duration else None
        self.pending = None

    def add_log(self, kind, text):
        self.log.appendleft((time.time(), kind, one_line(text)))

    def handle_event(self, data, src="claude"):
        if "hookEventName" in data:
            for ev in from_antigravity(data):
                self.handle_event(ev, "antigravity")
            return False
        if src == "hermes" and not data.get("_hermes_done"):
            for ev in from_hermes(data):
                self.handle_event({**ev, "_hermes_done": True}, "hermes")
            return False
        self.last_event = time.monotonic()
        if "pet_state" in data:
            st = data["pet_state"]
            if st in ("idle", "thinking", "working", "error", "waiting", "happy", "sleeping"):
                tool = data.get("tool") if data.get("tool") in TOOL_COLORS else None
                dur = 2.5 if st in ("happy", "error") else None
                self.set_state(st, tool, dur, "idle")
                if st == "working":
                    self.detail = data.get("detail", "")
            return False

        ev = data.get("hook_event_name", "")
        src = src if src in AGENT_NAMES else "claude"
        now = time.monotonic()
        if src == "claude":
            if ev in ("Stop", "SessionEnd", "Interrupt", "_TurnError"):
                self.claude_busy_until = 0.0
            elif ev == "Notification":
                self.claude_busy_until = now + 30
            elif ev:
                self.claude_busy_until = now + STALE_AFTER
        elif ev and now < self.claude_busy_until:
            # Claude is busy: other agents still count as sessions but don't drive the pet
            sid = data.get("session_id")
            if sid:
                self.sessions[(src, sid)] = now
            return False
        if ev and src != self.agent:
            self.switch_agent(src)
        cwd = data.get("cwd") or ""
        if cwd:
            self.project = os.path.basename(cwd.rstrip("/")) or cwd
        sid = data.get("session_id")
        if sid:
            self.sessions[(src, sid)] = time.monotonic()
            if ev == "SessionEnd":
                self.sessions.pop((src, sid), None)

        if ev == "_Invocation":   # Antigravity is about to call the model
            prompt = one_line(data.get("prompt", ""))
            if prompt and self.last_prompt.get(sid) != prompt:
                self.last_prompt[sid] = prompt
                ev, data = "UserPromptSubmit", {**data, "prompt": prompt}
            else:
                if self.state not in ("working", "error"):
                    self.set_state("thinking")
                return False

        if ev == "UserPromptSubmit":
            self.set_state("thinking")
            self.turn_start, self.turn_end, self.tool_count = time.monotonic(), None, 0
            self.detail = one_line(data.get("prompt", ""))
            self.tool_name = ""
            self.add_log("prompt", f"You: {self.detail}")
        elif ev == "PreToolUse":
            name = data.get("tool_name", "")
            desc = describe_tool(name, data.get("tool_input"), cwd)
            self.tool_name, self.detail = name, one_line(desc)
            if self.turn_start is None or self.turn_end is not None:
                self.turn_start, self.turn_end, self.tool_count = time.monotonic(), None, 0
            self.tool_count += 1
            if name in ("AskUserQuestion", "ExitPlanMode"):
                self.set_state("waiting")
                self.peek_until = time.monotonic() + 5
                self.add_log("waiting", "Has a question for you")
            else:
                self.set_state("working", tool_kind(name))
                self.add_log(tool_kind(name), f"{name}  {desc}" if desc else name)
        elif ev == "PostToolUse":
            resp = data.get("tool_response")
            failed = isinstance(resp, dict) and (resp.get("is_error") or resp.get("interrupted"))
            if failed:
                self.fail(data.get("tool_name", "tool"))
            else:
                self.pending = (time.monotonic() + data.get("_linger", 1.2), "thinking")
        elif ev == "PostToolUseFailure":
            self.fail(data.get("tool_name", "tool"))
        elif ev == "PermissionRequest":
            name = data.get("tool_name", "")
            desc = describe_tool(name, data.get("tool_input"), cwd)
            self.set_state("waiting")
            self.detail = f"Approve {name}?" + (f"  {one_line(desc)}" if desc else "")
            self.peek_until = time.monotonic() + 5
            self.add_log("waiting", self.detail)
        elif ev in ("PreCompact",):
            self.set_state("thinking")
            self.detail = "Compacting the conversation"
        elif ev == "_Resume":
            if self.state == "waiting":
                self.set_state("thinking")
        elif ev == "Interrupt":
            self.set_state("idle")
            self.turn_end = self.turn_end or time.monotonic()
            self.detail = "Interrupted"
            self.add_log("error", "Interrupted")
        elif ev == "_TurnError":
            self.set_state("error", duration=2.5, then="idle")
            self.turn_end = self.turn_end or time.monotonic()
            self.detail = one_line(data.get("message", "Stopped on an error"))
            self.peek_until = time.monotonic() + 3.5
            self.add_log("error", self.detail)
        elif ev == "Notification":
            msg = one_line(data.get("message", "")) or "Waiting for you"
            self.set_state("waiting")
            self.detail = msg
            self.peek_until = time.monotonic() + 5
            self.add_log("waiting", msg)
        elif ev == "Stop":
            self.set_state("happy", duration=2.6, then="idle")
            if self.turn_start is not None and self.turn_end is None:
                self.turn_end = time.monotonic()
            took = fmt_dur(self.turn_end - self.turn_start) if self.turn_start else ""
            n = self.tool_count
            self.detail = f"Finished in {took}" + (f" · {n} tool{'s' if n != 1 else ''}" if n else "")
            self.peek_until = time.monotonic() + 3.5
            self.add_log("done", self.detail)
        elif ev == "SessionStart":
            if self.state == "sleeping":
                self.set_state("idle")
            self.start_hop(8)
            self.spawn_hearts(1)
        elif ev == "SessionEnd":
            self.set_state("idle")
        return False

    def switch_agent(self, agent):
        """A different agent took over: the pet changes outfit with a little poof."""
        self.agent = agent
        self.code = []
        self.start_hop(6)
        for _ in range(10):
            ang = random.uniform(0, 2 * math.pi)
            self.particles.append({"kind": "spark", "x": 15 + math.cos(ang) * 6, "y": 13 + math.sin(ang) * 4,
                                   "vx": math.cos(ang) * 0.25, "vy": math.sin(ang) * 0.2,
                                   "life": 10, "max": 10, "color": WHITE})

    def fail(self, name):
        self.set_state("error", duration=1.8, then="thinking")
        self.add_log("error", f"{name} failed")

    def active_sessions(self):
        now = time.monotonic()
        return sum(1 for t in self.sessions.values() if now - t < 600)

    def label(self):
        if self.state == "working":
            return TOOL_VERB.get(self.tool, "Working")
        return STATE_LABEL.get(self.state, self.state)

    def color(self):
        if self.state == "working":
            return TOOL_COLORS.get(self.tool, TOOL_COLORS["other"])
        return STATE_COLOR.get(self.state, GREY)

    def elapsed(self):
        if self.turn_start is None:
            return None
        end = self.turn_end if self.turn_end is not None else time.monotonic()
        return end - self.turn_start

    def to_dict(self):
        return {"pet_state": self.state, "tool": self.tool if self.state == "working" else None,
                "detail": self.detail, "project": self.project}

    # ---- animation -----------------------------------------------------------
    def start_hop(self, frames):
        self.hop = frames
        self.hop_len = frames

    def spawn_hearts(self, n):
        for _ in range(n):
            self.hearts.append({"x": 15 + random.uniform(-2, 3), "y": 8, "life": 24, "max": 24,
                                "vx": random.uniform(-0.05, 0.08)})

    def stow_chute(self):
        self.chute = self.chute_fold = 0.0
        self.chute_t = 0
        self.fly = (0, 1)
        self.jumping = False
        self.crouch = 0
        self.jet = 0.0

    def bump(self, sx, sy):
        """A little puff where the flying pet hits the edge of the screen."""
        x, y = 16 + sx * 9, 14 + sy * 6
        for i in range(4):
            self.particles.append({"kind": "spark", "x": x + random.uniform(-1, 1), "y": y + random.uniform(-1, 1),
                                   "vx": -sx * random.uniform(0.1, 0.3) + random.uniform(-0.1, 0.1),
                                   "vy": -sy * random.uniform(0.1, 0.3) + random.uniform(-0.1, 0.1),
                                   "life": 8, "max": 8, "color": (0.85, 0.85, 0.85)})

    def thud(self):
        self.airborne = False
        self.jumping = False
        if self.chute > 0:
            self.chute_fold = 1.0     # the canopy flops down behind the pet
        for i in range(6):
            side = -1 if i % 2 else 1
            self.particles.append({"kind": "spark", "x": 16 + side * random.uniform(4, 7), "y": 20,
                                   "vx": side * random.uniform(0.15, 0.3), "vy": -random.uniform(0.02, 0.1),
                                   "life": 9, "max": 9, "color": (0.85, 0.85, 0.85)})

    @property
    def groggy(self):
        """Woken by a jolt and about to doze off again."""
        return bool(self.until) and self.until[1] == "sleeping"

    def wake(self):
        """Picked up, dropped or launched: nobody sleeps through that."""
        if self.state == "sleeping" or self.groggy:
            self.set_state("idle")
            self.blink = 0

    def startle(self):
        """Its window got shaken: a sleeping pet wakes for a moment, then goes back to sleep."""
        if self.state == "sleeping" or self.groggy:
            self.set_state("idle", duration=2.5, then="sleeping")
            self.look_until = 0

    def poke(self):
        self.last_event = time.monotonic()
        if self.state == "sleeping":
            self.set_state("idle")
            self.look = (0, -1)
            self.look_until = self.frame + 20
        self.start_hop(8)
        self.spawn_hearts(2)

    def update(self):
        self.frame += 1
        now = time.monotonic()
        if self.until and now >= self.until[0]:
            self.set_state(self.until[1])
        if self.pending and now >= self.pending[0]:
            self.set_state(self.pending[1])
        if self.state in ("thinking", "working", "waiting") and now - self.last_event > STALE_AFTER:
            self.set_state("idle")
        if self.state == "idle" and now - max(self.state_since, self.last_event) > SLEEP_AFTER \
                and not self.airborne:       # never dozes off mid-air
            self.set_state("sleeping")

        if self.blink > 0:
            self.blink -= 1
        elif self.state not in ("sleeping", "happy", "error") and random.random() < 0.02:
            self.blink = 3
        if self.state == "idle" and self.frame > self.look_until and random.random() < 0.015:
            self.look = random.choice([(0, 0), (-1, 0), (1, 0), (0, -1), (1, -1)])
            self.look_until = self.frame + random.randint(20, 60)
        if self.state == "idle" and random.random() < 0.002:
            self.start_hop(8)

        if self.hop > 0:
            self.hop -= 1
        if self.state == "happy" and self.hop == 0:
            self.start_hop(10)
        if self.state == "waiting" and self.hop == 0 and self.frame % 30 == 0:
            self.start_hop(6)

        if self.state == "working":
            self.update_typing()
        if self.state == "happy" and self.frame % 3 == 0:
            self.particles.append({"kind": "spark", "x": random.uniform(6, 26), "y": random.uniform(3, 12),
                                   "vx": 0, "vy": -0.05, "life": 10, "max": 10, "color": YELLOW})
        if self.state == "sleeping" and self.frame % 28 == 0:
            self.particles.append({"kind": "z", "x": 21, "y": 9, "vx": 0.09, "vy": -0.12,
                                   "life": 50, "max": 50, "color": WHITE})

        for p in self.particles:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["life"] -= 1
        self.particles = [p for p in self.particles if p["life"] > 0]
        for h in self.hearts:
            h["y"] -= 0.18
            h["x"] += h["vx"]
            h["life"] -= 1
        self.hearts = [h for h in self.hearts if h["life"] > 0]

    def update_typing(self):
        if self.type_pause > 0:
            self.type_pause -= 1
            self.arm_down = False
            return
        if self.frame % 2:
            return
        self.arm_down = not self.arm_down
        if not self.arm_down:
            return
        color = TOOL_COLORS.get(self.tool, TOOL_COLORS["other"])
        if not self.code or self.typed >= sum(self.code[-1][1]) + len(self.code[-1][1]) - 1:
            indent = random.choice([0, 0, 2, 2, 4, 6]) if self.code else 0
            words, room = [], 14 - indent
            while room > 2:
                w = random.randint(1, min(6, room - 1))
                words.append(w)
                room -= w + 1
                if random.random() < 0.35:
                    break
            self.code.append([indent, words, color])
            self.code = self.code[-6:]
            self.typed = 0
        else:
            self.typed += 1
        if random.random() < 0.25:
            self.particles.append({"kind": "glyph", "ch": random.choice(CODE_GLYPHS),
                                   "x": random.uniform(27, 36), "y": 19, "vx": random.uniform(-0.08, 0.08),
                                   "vy": -0.22, "life": 22, "max": 22, "color": color})
        if random.random() < 0.04:
            self.type_pause = random.randint(6, 16)


# ---- pet drawing (sprite units; S = screen px per unit) ---------------------
def px(cr, x, y, w, h, color):
    if len(color) == 4:
        cr.set_source_rgba(*color)
    else:
        cr.set_source_rgb(*color)
    cr.rectangle(round(x * S), round(y * S), max(1, round(w * S)), max(1, round(h * S)))
    cr.fill()


def bitmap(cr, name, x, y, unit, color, alpha=1.0):
    """unit is in sprite units (1 = one sprite pixel)."""
    u = max(1, round(unit * S))
    cr.set_source_rgba(color[0], color[1], color[2], alpha)
    for j, row in enumerate(BITMAPS[name]):
        for i, c in enumerate(row):
            if c == "1":
                cr.rectangle(round(x * S) + i * u, round(y * S) + j * u, u, u)
    cr.fill()


def bubble(cr, x, y, w, h):
    px(cr, x, y + 0.5, w, h - 1, INK)
    px(cr, x + 0.5, y, w - 1, h, INK)
    px(cr, x + 0.5, y + 0.5, w - 1, h - 1, WHITE)


LEAN_FILTER = cairo.FILTER_BILINEAR


def draw_pet(pet, cr, scale, shadow=True):
    """Draw the pet; when it is tipping over on a moving window, draw it leaning on its feet."""
    if abs(pet.lean) < 0.01 or pet.airborne:
        return draw_pet_upright(pet, cr, scale, shadow)
    global S
    S = scale
    if shadow:
        px(cr, 10, 21, 12, 1, SHADOW)
    tmp = cairo.ImageSurface(cairo.FORMAT_ARGB32, math.ceil(GW * scale), math.ceil(GH * scale))
    draw_pet_upright(pet, cairo.Context(tmp), scale, shadow=False)
    # like a box on a moving floor it tips over the outer edge of one foot; the other foot lifts
    fx = (21 if pet.lean > 0 else 11) if pet.agent not in LOGO_SOURCES else (22 if pet.lean > 0 else 10)
    cr.save()
    cr.translate(fx * scale, 21 * scale)
    cr.rotate(pet.lean)
    cr.translate(-fx * scale, -21 * scale)
    cr.set_source_surface(tmp, 0, 0)
    cr.get_source().set_filter(LEAN_FILTER)
    cr.paint()
    cr.restore()


def draw_pet_upright(pet, cr, scale, shadow=True):
    global S, BODY, BODY_HI, BODY_DK, EYE
    S = scale
    BODY, BODY_HI, BODY_DK, EYE = PALETTES.get(pet.agent, PALETTES["claude"])
    st, f = pet.state, pet.frame
    jy = 0.0
    if pet.hop > 0:
        t = 1 - pet.hop / pet.hop_len
        jy = -round(math.sin(t * math.pi) * 3 * 2) / 2
    if pet.agent == "antigravity" and not pet.airborne:
        # Antigravity's pet floats, bobbing gently (lower while it types)
        lift = 0.5 if st == "working" else 1.5
        jy -= lift + (0.5 if (f // 10) % 2 else 0)
    dx = 0.0
    if st == "error":
        dx = 0.5 if f % 2 else -0.5
    elif st == "thinking":
        dx = 0.5 if (f // 12) % 2 else 0
    breathe = 0.5 if (st in ("idle", "sleeping") and (f // (22 if st == "sleeping" else 14)) % 2) else 0
    if pet.walk_dir:
        breathe = 0.5 * ((pet.steps // 4) % 2)     # bob with each step
    by = jy + breathe + (1.0 if pet.crouch else 0)  # crouch before a jump
    by += round(pet.bounce * 2) / 2                 # jolted up or down by its window

    if shadow and not pet.airborne:   # no ground under it in mid-air
        sw = 12 - abs(jy) * 1.5
        px(cr, 16 - sw / 2 + dx, 21, sw, 1, SHADOW)
    if pet.chute > 0:
        draw_chute(pet, cr, dx, by)
    if pet.jet > 0:
        draw_jetpack(pet, cr, dx, by)
    if st == "working":
        draw_laptop(pet, cr)
    logo = pet.agent in LOGO_SOURCES and logo_surface(pet.agent, max(1, round(12 * S))) is not None
    walking = pet.walk_dir != 0
    phase = (pet.steps // 4) % 2
    legs = () if logo else (11, 13, 18, 20)   # only the drawn pet has legs; logos stand on their own
    for i, lx in enumerate(legs):
        lift = 0.5 if walking and (i % 2) == phase else 0
        px(cr, lx + dx + (pet.walk_dir * 0.5 if lift else 0), 19 + jy - lift, 1, 2 - lift, BODY_DK)
    bx, top = 10 + dx, 10 + by
    if logo:
        draw_logo_body(pet, cr, dx, by)
    else:
        px(cr, bx, top, 12, 9 - breathe, BODY)
        px(cr, bx, top, 12, 0.5, BODY_HI)
        px(cr, bx, top + 8.5 - breathe, 12, 0.5, BODY_DK)
        draw_accessory(pet, cr, bx, top, breathe)
    draw_arms(pet, cr, dx, by)
    if not logo:
        draw_face(pet, cr, dx, by)

    if st == "thinking":
        px(cr, 22.5, 8.5, 1, 1, WHITE)
        px(cr, 24, 7, 1.5, 1.5, WHITE)
        bubble(cr, 25, 1, 10, 6)
        k = (f // 6) % 4
        for i in range(3):
            px(cr, 27 + i * 2.5, 3.5 - (0.5 if i == k else 0), 1, 1, INK)
    elif st == "waiting":
        bob = 0.5 if (f // 6) % 2 else 0
        bubble(cr, 24, 0.5 + bob, 6, 7)
        px(cr, 23.5, 6.5 + bob, 1, 1, INK)
        bitmap(cr, "?", 25.75, 1.5 + bob, 1, BODY_DK)
    elif st == "error":
        bubble(cr, 24, 1, 4, 7)
        bitmap(cr, "!", 25.5, 2, 1, RED)
    if pet.surprise and st != "error" and pet.chute < 0.5:
        bubble(cr, 24, 1, 4, 7)
        bitmap(cr, "!", 25.5, 2, 1, INK)

    for p in pet.particles:
        a = min(1.0, p["life"] / (p["max"] * 0.5))
        if p["kind"] == "glyph":
            c = p["color"]
            cr.set_source_rgba(c[0], c[1], c[2], a)
            cr.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(2.25 * S)
            cr.move_to(p["x"] * S, p["y"] * S)
            cr.show_text(p["ch"])
        elif p["kind"] == "z":
            unit = 0.5 if p["life"] > p["max"] * 0.5 else 0.75
            bitmap(cr, "z", p["x"], p["y"], unit, p["color"], a)
        elif p["kind"] == "spark":
            bitmap(cr, "spark", p["x"], p["y"], 0.5, p["color"], a)
    for h in pet.hearts:
        a = min(1.0, h["life"] / (h["max"] * 0.5))
        bitmap(cr, "heart", h["x"], h["y"], 0.5, BLUSH, a)


def draw_jetpack(pet, cr, dx, by):
    """Two little tanks behind the pet with flickering flames under them."""
    f, a = pet.frame, min(1.0, pet.jet)
    metal, shine, dark = (0.62, 0.64, 0.70), (0.85, 0.87, 0.91), (0.36, 0.37, 0.42)
    for tx in (7 + dx, 23 + dx):
        px(cr, tx, 11 + by, 2, 6, metal)
        px(cr, tx, 11 + by, 0.5, 6, shine)
        px(cr, tx, 10.5 + by, 2, 0.5, dark)
        px(cr, tx + 0.25, 17 + by, 1.5, 1, dark)            # nozzle
        n = 2.5 + 1.5 * a + (0.5 if (f + (tx > 16)) % 2 else 0)
        y0 = 18 + by
        px(cr, tx + 0.25, y0, 1.5, n * 0.6, (1.0, 0.55, 0.15, 0.95))   # flame: orange outside,
        px(cr, tx + 0.5, y0, 1, n, (1.0, 0.80, 0.25, 0.9))              # yellow core
        px(cr, tx + 0.75, y0, 0.5, n * 0.5, (1.0, 0.97, 0.80, 0.95))    # white-hot centre


def draw_chute(pet, cr, dx, by):
    """A striped parachute over the pet: it pops open in mid-air, sways while the pet
    drifts down, and flops over to one side once it lands."""
    o = min(1.0, pet.chute)
    ease = 1 - (1 - o) ** 3
    k = pet.chute_fold if pet.chute_fold > 0 else 1.0    # 1 open .. 0 gone
    hands = ((8.5 + dx, 11 + by), (23.5 + dx, 11 + by))
    sway = math.sin(pet.chute_t * 0.11) * 1.0 * ease if pet.chute_fold == 0 else 0
    hw = 1.5 + 8.5 * ease                    # canopy half width
    h = (1 + 3 * ease) * k                   # canopy height
    bottom = 9 - 4.5 * ease                  # canopy rim: from a bundle at the hands up to y=4.5
    cx = 16 + dx + sway
    alpha = 1.0
    if pet.chute_fold > 0:                   # collapsing: sinks and slides off to the side
        bottom += (1 - k) * 14
        cx += (1 - k) * 7
        hw *= 1 + 0.25 * (1 - k)
        alpha = min(1.0, k * 2)
    if h < 0.25 or alpha <= 0:
        return
    top = bottom - h
    line = (0.35, 0.33, 0.32, 0.9 * alpha)
    rim_l, rim_r = cx - hw + 0.25, cx + hw - 0.25
    cr.set_source_rgba(*line)
    cr.set_line_width(max(1, round(0.25 * S)))
    for (hx, hy), (ax, ay) in zip(hands, ((rim_l, bottom), (rim_r, bottom))):
        cr.move_to(round(hx * S), round(hy * S))
        cr.line_to(round(ax * S), round(ay * S))
    for hx, hy in hands:   # two inner lines to the middle of the rim
        cr.move_to(round(hx * S), round(hy * S))
        cr.line_to(round((cx + (hx - 16 - dx) * 0.25) * S), round(bottom * S))
    cr.stroke()

    stripe = BODY + (alpha,)
    light = WHITE + (alpha,)
    dark = BODY_DK + (alpha,)
    panels = 5
    rows = max(1, int(round(h / 0.5)))
    for r in range(rows):
        yy = top + r * 0.5
        f = (r + 1) / rows                               # dome profile
        rw = hw * math.sqrt(max(0.0, 1 - (1 - f) ** 2)) if rows > 1 else hw
        x = cx - rw
        while x < cx + rw - 0.01:
            w = min(0.5, cx + rw - x)
            panel = int((x + w / 2 - (cx - hw)) / (2 * hw / panels))
            px(cr, x, yy, w, 0.5, stripe if panel % 2 == 0 else light)
            x += 0.5
    px(cr, cx - hw, bottom - 0.5, 2 * hw, 0.5, dark)   # shaded rim


def draw_logo_body(pet, cr, dx, by):
    """The pet's body made of the agent's logo, standing on the ground without legs."""
    if pet.agent == "antigravity":   # the arch stands on its own feet, so it's a bit bigger
        size = max(1, round(16 * S))
        x, y = round((8 + dx) * S), round((5.5 + by) * S)
    else:   # no legs, so the logo sits right on the ground
        size = max(1, round(12 * S))
        x, y = round((10 + dx) * S), round((9 + by) * S)
    surf = logo_surface(pet.agent, size)
    alpha = 0.8 if pet.state == "sleeping" else 1.0
    busy = pet.state in ("working", "thinking", "waiting")

    def box(r):   # viewBox rect -> screen rect
        k = size / 24
        return x + r[0] * k, y + r[1] * k, (r[2] - r[0]) * k, (r[3] - r[1]) * k

    if pet.agent == "codex":
        # a thin white rim so the black cloud shows up on dark backgrounds,
        # and white behind the cut-out ">_" so it reads like the real logo
        cr.set_source_rgba(1, 1, 1, alpha)
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            cr.mask_surface(surf, x + ox, y + oy)
        cr.rectangle(*box(CODEX_GLYPHS))
        cr.fill()
    cr.set_source_surface(surf, x, y)
    cr.paint_with_alpha(alpha)

    if pet.agent == "codex":
        # the "_" is a terminal cursor: it blinks, faster while Codex works, and is off asleep
        on = pet.state != "sleeping" and (pet.frame // (5 if busy else 12)) % 2 == 0 and pet.blink == 0
        if not on:
            cr.set_source_rgba(0.0, 0.0, 0.0, alpha)
            bx_, by_, bw, bh = box(CODEX_CURSOR)
            cr.rectangle(bx_ - 0.5, by_ - 0.5, bw + 1, bh + 1)
            cr.fill()
    if (pet.state == "happy" or pet.hearts) and pet.agent != "antigravity":
        k = size / 24
        cr.set_source_rgba(*BLUSH, 0.85)
        cr.rectangle(x + 3 * k, y + 17.5 * k, 3 * k, 1.2 * k)
        cr.rectangle(x + 18 * k, y + 17.5 * k, 3 * k, 1.2 * k)
        cr.fill()


def draw_accessory(pet, cr, bx, top, breathe):
    f, busy = pet.frame, pet.state in ("working", "thinking", "happy", "waiting")
    if pet.agent == "codex":
        # little antenna with a blinking status light
        px(cr, bx + 5.5, top - 2, 1, 2, BODY_DK)
        on = (f // (4 if busy else 12)) % 2 == 0
        px(cr, bx + 5.25, top - 3, 1.5, 1.5, (0.45, 0.95, 0.55) if on else (0.20, 0.45, 0.28))
    elif pet.agent == "antigravity":
        # four-colour belt
        for i, c in enumerate(((0.92, 0.26, 0.21), (0.98, 0.74, 0.02), (0.20, 0.66, 0.33), (0.75, 0.85, 1.0))):
            px(cr, bx + i * 3, top + 6.5 - breathe, 3, 1, c)
    elif pet.agent == "hermes":
        # tiny messenger wings that flap faster when busy
        up = (f // (2 if busy else 7)) % 2
        wy = top + 1 - (0.5 if up else 0)
        for side in (-1, 1):
            x0 = bx - 2.5 if side < 0 else bx + 12
            px(cr, x0, wy + (0 if up else 0.5), 2.5, 1, WHITE)
            px(cr, x0 + (-1 if side < 0 else 1.5), wy - (0.5 if up else -1), 2, 1, (0.88, 0.88, 0.92))


def draw_face(pet, cr, dx, by):
    st, f = pet.state, pet.frame
    ex1, ex2, ey = 13 + dx, 18 + dx, 12 + by
    lx, ly = pet.look
    if pet.airborne:
        lx, ly = pet.fly
    elif pet.walk_dir:
        lx, ly = pet.walk_dir, 0
    elif st == "working":
        lx, ly = 1, 0.5
    elif st == "thinking":
        lx, ly = 1, -1
    elif st == "waiting":
        lx, ly = 0.5, -0.5
    lx, ly = lx * 0.5, ly * 0.5
    alarmed = pet.surprise or (abs(pet.lean) > 0.18 and st != "sleeping")
    if alarmed:
        lx, ly = (0, -0.5) if pet.surprise else (-1 if pet.lean > 0 else 1, 0)   # looks where it's tipping from
    for ex in (ex1, ex2):
        x, y = ex + lx, ey + ly
        if alarmed:                      # wide-eyed
            px(cr, x - 0.25, y - 0.5, 1.5, 2.5, EYE)
        elif st == "sleeping":
            px(cr, ex - 0.5, ey + 1.5, 2, 0.5, EYE)
        elif st == "happy":
            px(cr, ex - 0.5, ey + 1, 0.5, 0.5, EYE)
            px(cr, ex, ey + 0.5, 1, 0.5, EYE)
            px(cr, ex + 1, ey + 1, 0.5, 0.5, EYE)
        elif st == "error":
            for (ox, oy) in ((-0.5, 0.5), (1, 0.5), (-0.5, 2), (1, 2)):
                px(cr, ex + ox, ey + oy, 0.5, 0.5, EYE)
            px(cr, ex, ey + 1, 1, 1, EYE)
        elif pet.blink > 0:
            px(cr, x, y + 1.5, 1, 0.5, EYE)
        elif st == "waiting":
            px(cr, x - 0.25, y - 0.25, 1.5, 2.5, EYE)
        else:
            px(cr, x, y, 1, 2, EYE)
    if st == "happy" or pet.hearts:
        px(cr, ex1 - 1, ey + 2.5, 1.5, 0.5, BLUSH)
        px(cr, ex2 + 0.5, ey + 2.5, 1.5, 0.5, BLUSH)
    if st == "sleeping" and (f // 22) % 2:
        px(cr, 15.5 + dx, ey + 3.5, 1, 1, BODY_DK)


def draw_arms(pet, cr, dx, by):
    st, f = pet.state, pet.frame
    y = 14 + by
    L, R = 8 + dx, 22 + dx
    if pet.wobble and not pet.airborne:    # arms out for balance, windmilling when it tips hard
        spin = abs(pet.lean) > 0.14 and (f // 2) % 2
        up_l = 1.0 if (pet.lean > 0) != bool(spin) else -0.5
        px(cr, L - 1.5, y - 1 - up_l, 3, 1, BODY)
        px(cr, L - 1.5, y - 1 - up_l * 0.5, 1, 1, BODY)
        px(cr, R + 0.5, y - 1 + up_l, 3, 1, BODY)
        px(cr, R + 2.5, y - 1 + up_l * 0.5, 1, 1, BODY)
    elif pet.airborne and (pet.chute >= 0.5 or pet.jumping):   # hanging on to the lines, or leaping
        px(cr, L + 1, y - 1, 1, 1, BODY)
        px(cr, L, y - 3, 1, 2.5, BODY)
        px(cr, R, y - 1, 1, 1, BODY)
        px(cr, R + 1, y - 3, 1, 2.5, BODY)
    elif pet.jet > 0:                    # holding on to the jetpack straps
        px(cr, L + 0.5, y - 0.5, 1.5, 1.5, BODY)
        px(cr, R, y - 0.5, 1.5, 1.5, BODY)
    elif pet.airborne or pet.surprise:   # flailing
        flap = 0.5 if (f // 2) % 2 else 0
        px(cr, L + 1, y - 1, 1, 1, BODY)
        px(cr, L - flap, y - 3, 1, 2.5, BODY)
        px(cr, R, y - 1, 1, 1, BODY)
        px(cr, R + 1 + flap, y - 3, 1, 2.5, BODY)
    elif st == "working":
        tap = 0.5 if pet.arm_down else 0
        px(cr, R, y, 1.5, 1.5, BODY)
        px(cr, R + 1, y + 1.5, 1.5, 1.5, BODY)
        px(cr, R + 2, y + 3 + tap, 1.5, 1.5, BODY)
        px(cr, L, y - (0.5 if (f // 2) % 2 else 0), 2, 1.5, BODY)
    elif st == "waiting":
        wave = (f // 5) % 2
        px(cr, R, y - 1, 1, 1, BODY)
        px(cr, R + 1 - wave * 0.5, y - 3, 1, 2.5, BODY)
        px(cr, L, y, 2, 1.5, BODY)
    elif st == "happy":
        px(cr, L + 1, y - 1, 1, 1, BODY)
        px(cr, L, y - 3, 1, 2.5, BODY)
        px(cr, R, y - 1, 1, 1, BODY)
        px(cr, R + 1, y - 3, 1, 2.5, BODY)
    elif st == "thinking":
        px(cr, L, y, 2, 1.5, BODY)
        px(cr, R, y - 0.5, 1.5, 1.5, BODY)
    else:
        droop = 0.5 if st == "sleeping" else 0
        px(cr, L, y + droop, 2, 1.5, BODY)
        px(cr, R, y + droop, 2, 1.5, BODY)


def draw_laptop(pet, cr):
    color = TOOL_COLORS.get(pet.tool, TOOL_COLORS["other"])
    px(cr, 26, 6.5, 5, 3.5, LAPTOP_DK)
    bitmap(cr, pet.tool if pet.tool in BITMAPS else "other", 26.75, 7, 0.5, color)
    px(cr, 26, 9.5, 12, 10, LAPTOP)
    px(cr, 27, 10.5, 10, 8, SCREEN)
    px(cr, 24, 19.5, 16, 1.5, LAPTOP)
    px(cr, 24, 20.5, 16, 0.5, LAPTOP_DK)
    if pet.arm_down:
        px(cr, 25.5, 19.75, 1, 0.5, color)
    # code being typed: half a sprite pixel per character
    u = S / 2
    x0, y0 = 27 * S + u, 10.5 * S + u
    for row, (indent, words, c) in enumerate(pet.code):
        last = row == len(pet.code) - 1
        budget = pet.typed if last else 10 ** 6
        x = x0 + indent * u
        ry = y0 + row * 1.25 * S
        for wi, wl in enumerate(words):
            n = min(wl, budget)
            if n <= 0:
                break
            cr.set_source_rgba(c[0], c[1], c[2], 0.65 if wi == 0 else 1)
            cr.rectangle(round(x), round(ry), max(1, round(n * u)), max(1, round(u)))
            cr.fill()
            x += (wl + 1) * u
            budget -= wl + 1
        if last and (pet.frame // 5) % 2 == 0:
            cx = x0 + (indent + min(pet.typed, sum(words) + len(words))) * u
            cr.set_source_rgb(*WHITE)
            cr.rectangle(round(cx), round(ry - u / 2), max(1, round(u)), max(1, round(S)))
            cr.fill()


# ---- text helpers -----------------------------------------------------------
def text(cr, s, x, y, size, color, alpha=1.0, bold=False, maxw=None, align="left"):
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL,
                        cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    if maxw is not None and cr.text_extents(s).x_advance > maxw:
        while s and cr.text_extents(s + "…").x_advance > maxw:
            s = s[:-1]
        s += "…"
    w = cr.text_extents(s).x_advance
    if align == "right":
        x -= w
    cr.set_source_rgba(color[0], color[1], color[2], alpha)
    cr.move_to(x, y)
    cr.show_text(s)
    return w


def rel_time(t):
    d = max(0, int(time.time() - t))
    if d < 5:
        return "now"
    if d < 60:
        return f"{d}s"
    if d < 3600:
        return f"{d // 60}m"
    return f"{d // 3600}h"


def ease(t):
    return 1 - (1 - t) ** 3


# ---- config -----------------------------------------------------------------
def load_config():
    try:
        with open(CONFIG_FILE) as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w") as fh:
        json.dump(cfg, fh)


AUTOSTART_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                              "autostart", "claude-pet.desktop")
PET_SIZES = (("Small", 3), ("Normal", 4), ("Large", 5), ("Huge", 6))


def autostart_enabled():
    return os.path.exists(AUTOSTART_FILE)


def set_autostart(on):
    """Write or remove the same login entry that install.sh makes."""
    if not on:
        try:
            os.remove(AUTOSTART_FILE)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
    with open(AUTOSTART_FILE, "w") as fh:
        fh.write("[Desktop Entry]\nType=Application\nName=Claude Pet\n"
                 "Comment=A tiny Claude that reacts to Claude Code\n"
                 f"Exec=/usr/bin/env python3 {os.path.abspath(__file__)}\n"
                 "Icon=applications-games\nTerminal=false\nCategories=Utility;\n"
                 "X-GNOME-Autostart-enabled=true\n")


def p_mode(p):
    return p["mode"] if p else None


def workarea_for(x, y):
    display = Gdk.Display.get_default()
    mon = display.get_monitor_at_point(int(x), int(y)) or display.get_primary_monitor() or display.get_monitor(0)
    return mon.get_workarea()


def make_overlay_window(w, h):
    win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
    win.set_decorated(False)
    win.set_resizable(False)
    win.set_skip_taskbar_hint(True)
    win.set_skip_pager_hint(True)
    win.set_keep_above(True)
    win.set_accept_focus(False)
    win.set_type_hint(Gdk.WindowTypeHint.DOCK)
    win.set_app_paintable(True)
    win.set_default_size(w, h)
    win.set_size_request(w, h)
    win.stick()
    visual = win.get_screen().get_rgba_visual()
    if visual is not None:
        win.set_visual(visual)
    else:
        print("claude-pet: no compositor; transparency won't work", file=sys.stderr)
    win.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                   | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.ENTER_NOTIFY_MASK
                   | Gdk.EventMask.LEAVE_NOTIFY_MASK)
    return win


def clear(cr):
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, 0)
    cr.paint()
    cr.set_operator(cairo.OPERATOR_OVER)


# ---- the app ----------------------------------------------------------------
class App:
    def __init__(self, pet):
        global FLOAT_S, FEET, MID
        self.pet = pet
        self.cfg = load_config()
        self.restart = False   # main() re-runs the program after Gtk.main() returns
        size = self.cfg.get("pet_size", 4)
        FLOAT_S = size if size in dict((v, k) for k, v in PET_SIZES) else 4
        FEET, MID = 21 * FLOAT_S, 16 * FLOAT_S
        self.docked = not self.cfg.get("pet_floating", False)

        # island
        self.island = make_overlay_window(IW, IH)
        self.island.set_title("Claude Pet Island")
        self.island.connect("draw", self.draw_island)
        self.island.connect("button-press-event", self.island_press)
        self.island.connect("motion-notify-event", self.island_motion)
        self.island.connect("button-release-event", self.island_release)
        self.island.connect("enter-notify-event", self.island_enter)
        self.island.connect("leave-notify-event", self.island_leave)
        self.island.connect("destroy", Gtk.main_quit)
        self.e = 0.0               # expansion 0..1 (eased below)
        self.raw = 0.0
        self.hover = False
        self.hover_since = 0.0
        self.left_at = 0.0
        self.pinned = False
        self.drag = None
        self.last_shape = None
        self.hidden = bool(self.cfg.get("island_hidden", False))
        self.hh = 1.0 if self.hidden else 0.0   # hide amount 0..1 (island -> tab)
        self.mx = self.my = -1.0                # pointer inside the island window
        pos = self.cfg.get("island")
        self.island.move(*(pos if pos else self.island_default()))

        # free-roaming pet
        self.petwin = make_overlay_window(GW * FLOAT_S, GH * FLOAT_S)
        self.petwin.set_title("Claude Pet")
        self.petwin.connect("draw", self.draw_float)
        self.petwin.connect("button-press-event", self.pet_press)
        self.petwin.connect("motion-notify-event", self.pet_motion)
        self.petwin.connect("button-release-event", self.pet_release)
        self.petwin.connect("realize", lambda w: w.input_shape_combine_region(cairo.Region(
            cairo.RectangleInt(7 * FLOAT_S, 5 * FLOAT_S, 17 * FLOAT_S, 17 * FLOAT_S))))
        self.petwin.connect("delete-event", lambda *a: True)
        if self.cfg.get("pet"):
            self.petwin.move(*self.cfg["pet"])

        self.phys = None   # free pet: {"mode": fall|perch|ground, "x", "y", "vy", "xid", "rel"}
        self.wnck = None
        if Wnck is not None:
            try:
                self.wnck = Wnck.Screen.get_default()
                self.wnck.force_update()
            except Exception:
                self.wnck = None
        self.ticks = 0
        GLib.timeout_add(TICK_MS, self.tick)

    # ---- geometry ----------------------------------------------------------
    def island_default(self):
        display = Gdk.Display.get_default()
        mon = display.get_primary_monitor() or display.get_monitor(0)
        g = mon.get_workarea()
        return g.x + (g.width - IW) // 2, g.y

    def at_top(self):
        x, y = self.island.get_position()
        g = workarea_for(x + IW // 2, y + 2)
        return y <= g.y + 1

    def island_rect(self):
        """Current island rectangle in island-window coordinates."""
        e = self.e
        w = CW + (EW - CW) * e
        h = CH + (EH - CH) * e
        k = self.hh
        if k:   # shrinking into (or growing out of) the hidden tab
            w += (TW - w) * k
            h += (TH - h) * k
        return (IW - w) / 2, 0.0, w, h

    def chevron_rect(self):
        """The hide arrow at the bottom middle of the expanded island."""
        x, y, w, h = self.island_rect()
        return x + w / 2 - 18, y + h - 20, 36, 20

    def chevron_hit(self, ex, ey):
        if self.hidden or self.e < 0.8:
            return False
        cx, cy, cw, ch = self.chevron_rect()
        return cx <= ex <= cx + cw and cy <= ey <= cy + ch

    def set_hidden(self, hidden):
        """Tuck the island away into a small tab at the top of the screen, or bring it back."""
        self.hidden = hidden
        self.pinned = False
        self.drag = None
        if hidden:
            self.pet.peek_until = 0
        self.cfg["island_hidden"] = hidden
        save_config(self.cfg)

    def pet_place(self):
        """(x, y, scale) for the docked pet inside the island window."""
        x, y, w, h = self.island_rect()
        e = self.e
        scale = 2 + e
        return x + 4 + 6 * e, y - 1 + 8 * e, scale

    def pet_hit(self, ex, ey):
        if not self.docked:
            return False
        x, y, s = self.pet_place()
        return x + 7 * s <= ex <= x + 25 * s and y + 4 * s <= ey <= y + 22 * s

    # ---- tick --------------------------------------------------------------
    def tick(self):
        self.ticks += 1
        if self.ticks % 2 == 0:
            self.pet.update()
        now = time.monotonic()
        peek = now < self.pet.peek_until and self.cfg.get("peek", True)
        want = self.pinned or (self.hover and now - self.hover_since > 0.25) or peek \
            or (self.drag is not None and self.drag.get("expanded"))
        if self.hover and not want and now - self.left_at < 0.35:
            want = True
        if self.hidden:
            want = False
        ht = 1.0 if self.hidden else 0.0
        self.hh += (ht - self.hh) * 0.25
        if abs(ht - self.hh) < 0.004:
            self.hh = ht
        target = 1.0 if want else 0.0
        if self.drag and self.drag.get("mode") == "pet-out":
            target = self.raw
        self.raw += (target - self.raw) * 0.22
        if abs(target - self.raw) < 0.002:
            self.raw = target
        self.e = self.raw

        self.update_shape()
        self.island.queue_draw()
        self.physics()
        if self.petwin.get_visible():
            self.petwin.queue_draw()
        return True

    def update_shape(self):
        x, y, w, h = self.island_rect()
        flare = FLARE if self.at_top() else 0
        rect = (int(x - flare), 0, int(math.ceil(w + 2 * flare)), int(math.ceil(h)) + 1)
        if rect != self.last_shape and self.island.get_window() is not None:
            self.last_shape = rect
            self.island.input_shape_combine_region(cairo.Region(cairo.RectangleInt(*rect)))

    # ---- drawing -----------------------------------------------------------
    def island_path(self, cr, x, y, w, h, notch):
        r = min(h / 2, 14 + 10 * self.e)
        if notch:
            f = min(FLARE, max(0.0, h - r))
            cr.move_to(x - f, y)
            cr.line_to(x + w + f, y)
            cr.curve_to(x + w, y, x + w, y, x + w, y + f)
            cr.line_to(x + w, y + h - r)
            cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
            cr.line_to(x + r, y + h)
            cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
            cr.line_to(x, y + f)
            cr.curve_to(x, y, x, y, x - f, y)
            cr.close_path()
        else:
            cr.new_sub_path()
            cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
            cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
            cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
            cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
            cr.close_path()

    def draw_island(self, _w, cr):
        clear(cr)
        pet, e = self.pet, self.e
        x, y, w, h = self.island_rect()
        notch = self.at_top()

        self.island_path(cr, x, y, w, h, notch)
        cr.set_source_rgb(0.02, 0.02, 0.025)
        cr.fill_preserve()
        if not notch:
            cr.set_source_rgba(1, 1, 1, 0.10)
            cr.set_line_width(1)
            cr.stroke()
        else:
            cr.new_path()

        cr.save()
        self.island_path(cr, x, y, w, h, notch)
        cr.clip()

        if self.hh > 0.5:
            self.draw_tab(cr, x, y, w, h, (self.hh - 0.5) * 2)
        fade = 1 - min(1.0, self.hh * 2.5)
        if fade <= 0:
            cr.restore()
            return
        cr.push_group()

        # pet (or its empty bed when it's out roaming)
        if self.docked:
            ppx, ppy, ps = self.pet_place()
            cr.save()
            cr.translate(round(ppx), round(ppy))
            draw_pet(pet, cr, ps, shadow=False)
            cr.restore()
        else:
            bx, by = x + 22 + 6 * e, y + h / 2 - 3 if e < 0.5 else y + 40
            cr.set_source_rgba(*PALETTES.get(pet.agent, PALETTES["claude"])[0], 0.35 + 0.25 * math.sin(time.monotonic() * 3))
            cr.rectangle(bx, by, 24, 6)
            cr.fill()

        col = pet.color()
        busy = pet.state in ("thinking", "working", "waiting")
        el = pet.elapsed()

        # compact content
        a = max(0.0, 1 - e * 2.2)
        if a > 0:
            tx = x + 96
            right = x + w - 16
            tw = 0
            if el is not None and (busy or pet.state == "happy"):
                tw = text(cr, fmt_dur(el), right, y + 28, 11, GREY, a, align="right") + 10
            text(cr, pet.label(), tx, y + 20, 12.5, col, a, bold=True, maxw=right - tx - tw)
            sub = pet.detail if pet.state not in ("idle", "sleeping") else \
                (pretty_name(pet.project) if pet.project else AGENT_NAMES.get(pet.agent, "Claude Code"))
            text(cr, sub, tx, y + 36, 11, WHITE, a * 0.6, maxw=right - tx - tw)

        # expanded content
        a = max(0.0, (e - 0.45) / 0.55)
        if a > 0:
            tx = x + 160
            right = x + w - 18
            agent = AGENT_NAMES.get(pet.agent, "Claude Code")
            title = f"{pretty_name(pet.project)}  ·  {agent}" if pet.project else agent
            n = pet.active_sessions()
            if n > 1:
                title += f"  ·  {n} sessions"
            tw = 0
            if el is not None:
                tw = text(cr, fmt_dur(el), right, y + 28, 12, GREY, a, align="right") + 12
            text(cr, title, tx, y + 28, 15, WHITE, a, bold=True, maxw=right - tx - tw)
            # state pill
            cr.set_source_rgba(*col, a)
            cr.arc(tx + 4, y + 47, 4, 0, 2 * math.pi)
            cr.fill()
            text(cr, pet.label(), tx + 14, y + 52, 13, col, a, bold=True, maxw=right - tx - 14)
            extra = ""
            if pet.tool_count and pet.state not in ("idle", "sleeping"):
                extra = f"{pet.tool_count} tool call{'s' if pet.tool_count != 1 else ''} this turn"
            text(cr, pet.detail or "Nothing going on", tx, y + 71, 11.5, WHITE, a * 0.75, maxw=right - tx)
            if extra:
                text(cr, extra, tx, y + 88, 10.5, GREY, a)

            cr.set_source_rgba(1, 1, 1, 0.08 * a)
            cr.rectangle(x + 18, y + 102, w - 36, 1)
            cr.fill()

            ly = y + 122
            if not pet.log:
                text(cr, "No activity yet. Start Claude Code and say hi!", x + 20, ly, 11.5, GREY, a)
            for (t, kind, msg) in list(pet.log)[:5]:
                c = LOG_COLOR.get(kind, GREY)
                cr.set_source_rgba(*c, a)
                cr.rectangle(x + 22, ly - 7, 6, 6)
                cr.fill()
                rw = text(cr, rel_time(t), right, ly, 10.5, GREY, a, align="right")
                text(cr, msg, x + 36, ly, 11.5, WHITE, a * 0.85, maxw=right - rw - 12 - (x + 36))
                ly += 18

            # hide arrow
            ca = a * (0.95 if self.chevron_hit(self.mx, self.my) else 0.4)
            cx, cy, cw, ch = self.chevron_rect()
            mx, my = cx + cw / 2, cy + ch / 2 + 1
            cr.set_source_rgba(*WHITE, ca)
            cr.set_line_width(2)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.move_to(mx - 6, my + 2.5)
            cr.line_to(mx, my - 2.5)
            cr.line_to(mx + 6, my + 2.5)
            cr.stroke()
        cr.pop_group_to_source()
        cr.paint_with_alpha(fade)
        cr.restore()

    def draw_tab(self, cr, x, y, w, h, a):
        """The hidden island: a down arrow, plus a status line while an agent is busy."""
        pet = self.pet
        mx, my = x + w / 2, y + 6
        cr.set_source_rgba(*WHITE, a * (0.95 if self.hover else 0.6))
        cr.set_line_width(1.6)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.move_to(mx - 4.5, my - 1.5)
        cr.line_to(mx, my + 2)
        cr.line_to(mx + 4.5, my - 1.5)
        cr.stroke()
        if pet.state in ("thinking", "working", "waiting", "happy", "error"):
            la = a
            if pet.state == "waiting":   # nag until someone looks
                la *= 0.45 + 0.55 * (0.5 + 0.5 * math.sin(time.monotonic() * 5))
            cr.set_source_rgba(*pet.color(), la)
            cr.rectangle(mx - 12, y + h - 4.5, 24, 2)
            cr.fill()

    def draw_float(self, _w, cr):
        clear(cr)
        draw_pet(self.pet, cr, FLOAT_S)

    # ---- island mouse ------------------------------------------------------
    def island_enter(self, _w, ev):
        if not self.hover:
            self.hover = True
            self.hover_since = time.monotonic()

    def island_leave(self, _w, ev):
        if ev.detail == Gdk.NotifyType.INFERIOR:
            return
        self.hover = False
        self.left_at = time.monotonic()
        self.mx = self.my = -1.0

    def island_press(self, _w, ev):
        if ev.button == 3:
            self.show_menu(ev)
            return True
        if ev.button != 1:
            return False
        if self.hidden:
            self.drag = {"mode": "tab", "moved": False}
            return True
        if self.chevron_hit(ev.x, ev.y):
            self.drag = {"mode": "chevron", "moved": False}
            return True
        wx, wy = self.island.get_position()
        self.drag = {"sx": ev.x_root, "sy": ev.y_root, "wx": wx, "wy": wy, "moved": False,
                     "mode": "pet" if self.pet_hit(ev.x, ev.y) else "island",
                     "expanded": self.raw > 0.5}
        return True

    def island_motion(self, _w, ev):
        self.mx, self.my = ev.x, ev.y
        d = self.drag
        if d is None or d["mode"] in ("tab", "chevron"):
            return False
        ddx, ddy = ev.x_root - d["sx"], ev.y_root - d["sy"]
        if not d["moved"] and abs(ddx) + abs(ddy) <= 5:
            return True
        d["moved"] = True
        if d["mode"] == "pet":
            # pull the pet out of the island
            d["mode"] = "pet-out"
            self.docked = False
            self.phys = None
            self.pet.airborne = True
            self.pet.wake()
            self.petwin.show_all()
        if d["mode"] == "pet-out":
            self.track(d, ev)
            self.petwin.move(int(ev.x_root - 16 * FLOAT_S), int(ev.y_root - 14 * FLOAT_S))
        else:
            nx, ny = int(d["wx"] + ddx), int(d["wy"] + ddy)
            g = workarea_for(ev.x_root, ev.y_root)
            if ny < g.y + 24:        # magnet to the top edge
                ny = g.y
            if abs(nx + IW // 2 - (g.x + g.width // 2)) < 30 and ny == g.y:
                nx = g.x + (g.width - IW) // 2
            self.island.move(nx, ny)
        return True

    def island_release(self, _w, ev):
        d, self.drag = self.drag, None
        if d is None or ev.button != 1:
            return True
        if d["mode"] == "tab":
            self.set_hidden(False)
        elif d["mode"] == "chevron":
            if self.chevron_hit(ev.x, ev.y):
                self.set_hidden(True)
        elif not d["moved"]:
            if d["mode"] == "pet":
                self.pet.poke()
            else:
                self.pinned = not self.pinned
        elif d["mode"] == "pet-out":
            if self.over_island(ev.x_root, ev.y_root):
                self.dock()
            else:
                self.cfg["pet_floating"] = True
                self.drop(*self.throw_velocity(d, ev))
        else:
            self.cfg["island"] = list(self.island.get_position())
            save_config(self.cfg)
        return True

    # ---- floating pet mouse ------------------------------------------------
    def pet_press(self, _w, ev):
        if ev.button == 3:
            self.show_menu(ev)
            return True
        if ev.button == 1:
            wx, wy = self.petwin.get_position()
            self.drag = {"sx": ev.x_root, "sy": ev.y_root, "wx": wx, "wy": wy, "moved": False, "mode": "float",
                         "phys": self.phys}
        return True

    def pet_motion(self, _w, ev):
        d = self.drag
        if d is None or d["mode"] != "float":
            return False
        ddx, ddy = ev.x_root - d["sx"], ev.y_root - d["sy"]
        if d["moved"] or abs(ddx) + abs(ddy) > 5:
            d["moved"] = True
            self.phys = None
            self.pet.airborne = True
            self.pet.walk_dir = 0
            self.pet.stow_chute()
            self.pet.wake()
            self.track(d, ev)
            self.petwin.move(int(d["wx"] + ddx), int(d["wy"] + ddy))
            self.hover = self.over_island(ev.x_root, ev.y_root)   # island lights up as a drop target
        return True

    def pet_release(self, _w, ev):
        d, self.drag = self.drag, None
        if d is None or ev.button != 1:
            return True
        if not d["moved"]:
            self.pet.poke()
        elif self.over_island(ev.x_root, ev.y_root):
            self.dock()
        else:
            self.drop(*self.throw_velocity(d, ev))
        self.hover = False
        return True

    def over_island(self, rx, ry):
        ix, iy = self.island.get_position()
        x, y, w, h = self.island_rect()
        m = 24
        return ix + x - m <= rx <= ix + x + w + m and iy + y - m <= ry <= iy + y + h + m

    def dock(self):
        if self.hidden:
            self.set_hidden(False)   # coming home brings the island back
        self.docked = True
        self.phys = None
        self.pet.airborne = False
        self.pet.walk_dir = 0
        self.pet.stow_chute()
        self.pet.lean = self.pet.lean_v = self.pet.bounce = self.pet.bounce_v = 0.0
        self.pet.wobble = 0
        self.petwin.hide()
        self.pet.start_hop(8)
        self.pet.spawn_hearts(1)
        self.cfg["pet_floating"] = False
        save_config(self.cfg)

    def undock(self):
        if not self.docked:
            return
        self.docked = False
        ix, iy = self.island.get_position()
        self.petwin.move(ix + IW // 2 - GW * FLOAT_S // 2, iy + CH + 30)
        self.petwin.show_all()
        self.cfg["pet_floating"] = True
        self.drop()

    # ---- menu --------------------------------------------------------------
    def show_menu(self, ev):
        menu = Gtk.Menu()

        def item(label, cb, parent=menu):
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda *_: cb())
            parent.append(mi)

        demo = Gtk.Menu()
        for label, st, tool in [("Idle", "idle", None), ("Thinking", "thinking", None),
                                ("Typing: bash", "working", "bash"), ("Typing: edit", "working", "edit"),
                                ("Typing: read", "working", "read"), ("Typing: web", "working", "web"),
                                ("Typing: agent", "working", "agent"), ("Waiting for you", "waiting", None),
                                ("Happy", "happy", None), ("Error", "error", None), ("Sleeping", "sleeping", None)]:
            item(label, lambda st=st, tool=tool: self.pet.handle_event({"pet_state": st, "tool": tool}), demo)
        looks = Gtk.Menu()
        for key, name in AGENT_NAMES.items():
            item(name, lambda key=key: self.pet.switch_agent(key), looks)
        lm = Gtk.MenuItem(label="Try on a look")
        lm.set_submenu(looks)
        menu.append(lm)
        dm = Gtk.MenuItem(label="Play animation")
        dm.set_submenu(demo)
        menu.append(dm)
        if self.docked:
            item("Let the pet roam", self.undock)
        else:
            item("Put the pet back in the island", self.fly_home)
        if self.hidden:
            item("Show island", lambda: self.set_hidden(False))
        else:
            item("Keep island open" if not self.pinned else "Collapse island",
                 lambda: setattr(self, "pinned", not self.pinned))
            item("Hide island", lambda: self.set_hidden(True))
        item("Move island back to top center", self.reset_island)
        sm = Gtk.MenuItem(label="Settings")
        sm.set_submenu(self.settings_menu())
        menu.append(sm)
        menu.append(Gtk.SeparatorMenuItem())
        item("Restart Claude Pet", self.do_restart)
        item("Quit Claude Pet", Gtk.main_quit)
        menu.show_all()
        menu.popup_at_pointer(ev)

    def settings_menu(self):
        menu = Gtk.Menu()

        def check(label, active, cb):
            mi = Gtk.CheckMenuItem(label=label)
            mi.set_active(active)
            mi.connect("toggled", lambda w: cb(w.get_active()))
            menu.append(mi)

        def option(key, default=True):
            def set_(on):
                self.cfg[key] = on
                save_config(self.cfg)
                if key == "walk" and not on:
                    self.pet.walk_dir = 0
            return self.cfg.get(key, default), set_

        check("Start at login", autostart_enabled(), set_autostart)
        check("Open the island when an agent needs you", *option("peek"))
        check("Pet strolls around", *option("walk"))
        check("Pet jumps between windows", *option("jump"))
        check("Parachute when falling", *option("parachute"))
        check("Jetpack", *option("jetpack"))

        sizes = Gtk.Menu()
        group = None
        for name, val in PET_SIZES:
            mi = Gtk.RadioMenuItem.new_with_label_from_widget(group, name)
            group = group or mi
            mi.set_active(val == FLOAT_S)
            mi.connect("toggled", lambda w, val=val: w.get_active() and val != FLOAT_S and self.set_pet_size(val))
            sizes.append(mi)
        zm = Gtk.MenuItem(label="Roaming pet size (restarts)")
        zm.set_submenu(sizes)
        menu.append(zm)

        menu.append(Gtk.SeparatorMenuItem())
        mi = Gtk.MenuItem(label="Open settings folder")
        mi.connect("activate", lambda *_: (os.makedirs(CONFIG_DIR, exist_ok=True),
                                           Gtk.show_uri_on_window(None, "file://" + CONFIG_DIR, Gdk.CURRENT_TIME)))
        menu.append(mi)
        return menu

    def set_pet_size(self, val):
        self.cfg["pet_size"] = val
        save_config(self.cfg)
        GLib.idle_add(self.do_restart)   # after the menu has closed

    def do_restart(self):
        if self.phys is not None and not self.docked:
            self.cfg["pet"] = [int(self.phys["x"]), int(self.phys["y"])]
        save_config(self.cfg)
        self.restart = True
        Gtk.main_quit()
        return False

    def reset_island(self):
        self.island.move(*self.island_default())
        self.cfg.pop("island", None)
        save_config(self.cfg)

    def show(self):
        self.island.show_all()
        if not self.docked:
            self.petwin.show_all()
            self.drop()

    # ---- gravity: the free pet falls and lands on top of windows -------------
    def walk(self, p, lo, hi):
        """Stroll back and forth along whatever the pet is standing on, when idle."""
        pet = self.pet
        cur = p["x"]
        if pet.state != "idle" or pet.hop > 0 or hi - lo < 4 or not self.cfg.get("walk", True) or pet.groggy:
            pet.walk_dir = 0
            return
        if not pet.walk_dir:
            if random.random() < 0.006:           # every few seconds, on average
                pet.walk_dir = random.choice((-1, 1))
                if cur - lo < 30:
                    pet.walk_dir = 1
                elif hi - cur < 30:
                    pet.walk_dir = -1
                p["walk_left"] = random.uniform(40, 260)
            return
        step = 1.0 * pet.walk_dir
        nxt = cur + step
        if nxt <= lo or nxt >= hi:                # reached the edge: turn around and stop
            pet.walk_dir = 0
            pet.look = (-1 if nxt >= hi else 1, 0)
            pet.look_until = pet.frame + 20
            return
        pet.steps += 1
        p["x"] = nxt
        if "rel" in p:
            p["rel"] += step
        p["walk_left"] = p.get("walk_left", 0) - abs(step)
        if p["walk_left"] <= 0:
            pet.walk_dir = 0
            pet.look = (0, 0)
        if pet.steps % 120 == 0:
            self.cfg["pet"] = [int(p["x"]), int(p["y"])]

    @staticmethod
    def track(d, ev):
        """Remember the last moments of a drag, to throw the pet when it is let go."""
        trail = d.setdefault("trail", collections.deque(maxlen=12))
        trail.append((ev.time, ev.x_root, ev.y_root))

    @staticmethod
    def throw_velocity(d, ev):
        """Pointer speed over the last ~80 ms of the drag, in px per tick."""
        trail = [s for s in d.get("trail", ()) if ev.time - s[0] <= 80]
        if not trail:                      # held still before letting go: just drop
            return 0.0, 0.0
        t0, x0, y0 = trail[0]
        dt = max(ev.time - t0, 16)
        vx = (ev.x_root - x0) / dt * TICK_MS
        vy = (ev.y_root - y0) / dt * TICK_MS
        sp = math.hypot(vx, vy)
        if sp < 4:                         # a gentle let-go isn't a throw
            return 0.0, 0.0
        if sp > THROW_MAX:
            vx, vy = vx * THROW_MAX / sp, vy * THROW_MAX / sp
        return vx, vy

    def drop(self, vx=0.0, vy=0.0):
        self.pet.walk_dir = 0
        x, y = self.petwin.get_position()
        self.phys = {"mode": "fall", "x": float(x), "y": float(y), "vx": vx, "vy": vy, "t": 0}
        self.pet.airborne = True
        self.pet.stow_chute()
        self.pet.wake()

    def surfaces(self):
        """Visible app windows on this workspace, bottom to top, in logical px."""
        if self.wnck is None:
            return []
        sf = self.petwin.get_scale_factor() or 1
        ws = self.wnck.get_active_workspace()
        out = []
        for w in self.wnck.get_windows_stacked():
            try:
                if w.get_window_type() not in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG):
                    continue
                if w.is_minimized() or (ws is not None and not w.is_visible_on_workspace(ws)):
                    continue
                x, y, ww, hh = w.get_geometry()
            except Exception:
                continue
            out.append((w.get_xid(), x / sf, y / sf, ww / sf, hh / sf))
        return out

    def physics(self):
        pet = self.pet
        if pet.chute_fold > 0:                 # the parachute collapsing after a landing
            pet.chute_fold -= 0.06
            if pet.chute_fold <= 0:
                pet.stow_chute()
        pet.wobble = max(0, pet.wobble - 1)
        pet.surprise = max(0, pet.surprise - 1)
        if p_mode(self.phys) != "perch":          # off the window: straighten up
            pet.lean = pet.lean_v = pet.bounce = pet.bounce_v = 0.0
        p = self.phys
        if p is None or self.docked or (self.drag and self.drag.get("mode") in ("float", "pet-out")):
            return
        fx = p["x"] + MID
        g = workarea_for(fx, p["y"] + FEET - 1)
        floor = g.y + g.height
        wins = self.surfaces()

        if p["mode"] == "jet":
            self.jet_step(p, wins)
            return
        if p["mode"] == "hang":                # its window just vanished: a cartoon pause, then down
            p["hang"] -= 1
            if p["hang"] <= 0:
                self.drop()
                pet.surprise = 16
            return
        if p["mode"] == "perch":
            win = next((w for w in wins if w[0] == p["xid"]), None)
            if win is None or win[2] < g.y + FEET * 0.6:     # closed, minimized, or too high up
                p.update(mode="hang", hang=12)
                pet.wake()
                pet.surprise, pet.walk_dir, pet.crouch = 24, 0, 0
                p.pop("jump_to", None)
                return
            _, x, y, w, h = win
            self.sway(p, x, y)
            if not pet.wobble and not pet.groggy and self.maybe_jump(p, wins, g):
                return
            self.walk(p, x + 8 - MID, x + w - 8 - MID)
            nx = min(max(x + p["rel"], x + 8 - MID), x + w - 8 - MID)
            p["x"], p["y"] = nx, y - FEET
        elif p["mode"] == "ground":
            if self.maybe_jump(p, wins, g):
                return
            self.walk(p, g.x - 7 * FLOAT_S, g.x + g.width - 25 * FLOAT_S)
            p["x"] = min(max(p["x"], g.x - 7 * FLOAT_S), g.x + g.width - 25 * FLOAT_S)
            p["y"] = floor - FEET
        else:
            if p["vy"] > 0:
                p["t"] = p.get("t", 0) + 1     # counts only the way down, so a throw opens it after the top
            if p["t"] > CHUTE_AFTER and self.cfg.get("parachute", True) and not p.get("jump"):   # long enough a drop: pop the parachute
                pet.chute = min(1.0, pet.chute + 0.12)
                pet.chute_t += 1
            p["vy"] = min(p["vy"] + GRAVITY, MAX_FALL)
            if pet.chute > 0:                  # the canopy brakes the fall to a gentle drift
                limit = MAX_FALL + (CHUTE_FALL - MAX_FALL) * pet.chute
                if p["vy"] > limit:
                    p["vy"] += (limit - p["vy"]) * 0.3
            self.fly_sideways(p)
            fx = p["x"] + MID
            if p["vy"] < 0:                    # thrown upwards: bonk off the top of the screen
                top = self.screen_top(fx)
                if p["y"] + p["vy"] + 6 * FLOAT_S < top:
                    p["y"] = top - 6 * FLOAT_S
                    p["vy"] = -p["vy"] * 0.4
                    pet.bump(0, -1)
            vx = p.get("vx", 0.0)
            pet.fly = (max(-1, min(1, round(vx / 8))), 1 if p["vy"] > 3 else (-1 if p["vy"] < -3 else 0))
            feet0, feet1 = p["y"] + FEET, p["y"] + FEET + p["vy"]
            land = None
            for i, (xid, x, y, w, h) in enumerate(wins):
                if not (feet0 < y <= feet1 and x + 8 <= fx <= x + w - 8 and y > g.y + FEET * 0.6) \
                        or xid == p.get("from"):
                    continue
                covered = any(ox <= fx <= ox + ow and oy <= y + 2 <= oy + oh
                              for (_, ox, oy, ow, oh) in wins[i + 1:])
                if not covered and (land is None or y < land[2]):
                    land = (xid, x, y)
            if land is not None:
                xid, x, y = land
                p.update(mode="perch", xid=xid, rel=p["x"] - x, y=y - FEET, vy=0)
                self.landed()
            elif feet1 >= floor:
                p.update(mode="ground", y=floor - FEET, vy=0)
                self.landed()
            else:
                p["y"] += p["vy"]

        pos = (int(round(p["x"])), int(round(p["y"])))
        if pos != tuple(self.petwin.get_position()):
            self.petwin.move(*pos)

    def fly_sideways(self, p):
        """Carry a thrown pet sideways; it bounces off the outer edges of the screens."""
        vx = p.get("vx", 0.0)
        if abs(vx) < 0.05:
            p["vx"] = 0.0
            return
        if not p.get("jump"):                  # a jump is aimed, so it keeps its speed
            vx *= AIR_DRAG * (0.9 if self.pet.chute > 0.5 else 1.0)   # the canopy catches the air
        nx = p["x"] + vx
        edge = nx + (24 if vx > 0 else 8) * FLOAT_S            # leading side of the body
        if not self.on_a_screen(edge, p["y"] + 14 * FLOAT_S):
            vx = -vx * 0.55
            self.pet.bump(1 if vx < 0 else -1, 0)
            nx = p["x"]
        p["x"], p["vx"] = nx, vx

    def sway(self, p, x, y):
        """The pet rides its window like a body on a moving platform: when the window speeds up
        it tips back, when it stops it tips forward, then it sways and settles (a damped spring)."""
        pet = self.pet
        last = p.get("last", (x, y))
        p["last"] = (x, y)
        ox, oy = p.get("wv", (0.0, 0.0))              # smoothed window speed, px per tick
        vx = ox + (x - last[0] - ox) * 0.5
        vy = oy + (y - last[1] - oy) * 0.5
        p["wv"] = (vx, vy)
        ax, ay = vx - ox, vy - oy                     # ... and how hard it is speeding up
        pet.lean_v += -0.09 * pet.lean - 0.16 * pet.lean_v - 0.009 * ax
        pet.lean = max(-0.4, min(0.4, pet.lean + pet.lean_v))
        pet.bounce_v += -0.15 * pet.bounce - 0.25 * pet.bounce_v - 0.04 * ay
        pet.bounce = max(-1.5, min(1.5, pet.bounce + pet.bounce_v))
        if abs(pet.lean) < 0.004 and abs(pet.lean_v) < 0.002:
            pet.lean = pet.lean_v = 0.0
        if abs(pet.bounce) < 0.05 and abs(pet.bounce_v) < 0.02:
            pet.bounce = pet.bounce_v = 0.0
        if math.hypot(ax, ay) > 1.0 or math.hypot(vx, vy) > 3:   # being shaken about
            if not pet.wobble:
                pet.startle()
            pet.wobble, pet.walk_dir = 16, 0
        elif abs(pet.lean) > 0.05:
            pet.wobble = max(pet.wobble, 4)

    def maybe_jump(self, p, wins, g):
        """Now and then, an idle pet crouches and leaps to another window top (or the floor).
        Returns True while it is busy crouching or has just taken off."""
        pet = self.pet
        if "jump_to" not in p:
            if (pet.walk_dir or pet.state != "idle" or pet.hop > 0 or not self.cfg.get("jump", True) or pet.groggy
                    or random.random() >= JUMP_CHANCE):
                return False
            target = self.pick_jump(p, wins, g)
            if target is None:
                return False
            p["jump_to"] = target
            pet.crouch = 8
            return True
        if pet.state != "idle":                # got busy: forget the jump
            p.pop("jump_to")
            pet.crouch = 0
            return False
        pet.crouch -= 1
        if pet.crouch > 0:
            return True
        tx, ty, txid = p.pop("jump_to")
        if txid is not None and p["y"] + FEET - ty > 220:   # too high to jump: fire up the jetpack
            self.take_off(txid, tx)
            pet.crouch = 0
            return True
        origin = p.get("xid") if p["mode"] == "perch" else None
        fx, feet = p["x"] + MID, p["y"] + FEET
        apex = min(feet, ty) - 50
        t_up = math.sqrt(2 * (feet - apex) / GRAVITY)
        t_down = math.sqrt(2 * (ty - apex) / GRAVITY)
        self.drop((tx - fx) / (t_up + t_down), -GRAVITY * t_up)
        self.phys["jump"] = True
        self.phys["from"] = origin             # don't land straight back on the window it left
        pet.jumping = True
        pet.crouch = 0
        return True

    def pick_jump(self, p, wins, g):
        """A spot to land on: the visible top of another window within reach, or the floor."""
        fx, feet = p["x"] + MID, p["y"] + FEET
        floor = g.y + g.height
        options = []
        for i, (xid, x, y, w, h) in enumerate(wins):
            if xid == p.get("xid") or w < 140 or not (g.y + FEET * 0.6 < y < floor - 40):
                continue
            tx = min(max(fx, x + 40), x + w - 40)
            dist, rise = abs(tx - fx), feet - y
            if not (60 <= dist <= 450 and -500 <= rise <= (650 if self.cfg.get("jetpack", True) else 220)):
                continue
            if any(ox <= tx <= ox + ow and oy <= y + 2 <= oy + oh for (_, ox, oy, ow, oh) in wins[i + 1:]):
                continue                       # that spot is hidden under another window
            options.append((tx, y, xid))
        if p["mode"] == "perch" and feet < floor - 120:   # hop down to the floor beside the window
            win = next((w for w in wins if w[0] == p.get("xid")), None)
            if win is not None:
                for tx in (win[1] - 70, win[1] + win[3] + 70):
                    if g.x + 40 < tx < g.x + g.width - 40 and abs(tx - fx) <= 450:
                        options.append((tx, floor, None))
        return random.choice(options) if options else None

    def take_off(self, xid=None, tx=None, home=False):
        """Fly with the jetpack, to a window top (xid, landing x tx) or home to the island."""
        p = self.phys
        if p is None:
            return
        win = next((w for w in self.surfaces() if w[0] == xid), None)
        self.phys = {"mode": "jet", "x": p["x"], "y": p["y"], "vx": 0.0, "vy": -3.0, "home": home,
                     "xid": xid, "rel": (tx - win[1]) if win else 0.0}
        pet = self.pet
        pet.walk_dir, pet.crouch = 0, 0
        pet.airborne = True
        pet.stow_chute()
        pet.wake()
        pet.jet = 0.2

    def fly_home(self):
        """Put the pet back in the island: by jetpack, when it's out and the jetpack is on."""
        if self.docked or self.phys is None or not self.cfg.get("jetpack", True):
            self.dock()
            return
        if self.hidden:
            self.set_hidden(False)
        self.take_off(home=True)

    def jet_target(self, p, wins):
        """Where the jetpack is headed, as a pet window position; None if the window went away."""
        if p["home"]:
            ix, iy = self.island.get_position()
            x, y, s = self.pet_place()
            return ix + x + 16 * s - 16 * FLOAT_S, iy + y + 14 * s - 14 * FLOAT_S
        win = next((w for w in wins if w[0] == p["xid"]), None)
        if win is None:
            return None
        _, x, y, w, h = win
        return min(max(x + p["rel"], x + 8 - MID), x + w - 8 - MID), y - FEET - 1

    def jet_step(self, p, wins):
        pet = self.pet
        pet.jet = min(1.0, pet.jet + 0.15)
        target = self.jet_target(p, wins)
        if target is None:                    # its window went away mid-flight: just fall
            vx, vy = p["vx"], p["vy"]
            self.drop(vx, vy)
            pet.jet = 0.0
            return
        tx, ty = target
        if not p["home"] and not p.get("over"):   # first get above the window, then settle onto it
            if math.hypot(tx - p["x"], ty - 50 - p["y"]) < 14:
                p["over"] = True
            else:
                ty -= 50
        ddx, ddy = tx - p["x"], ty - p["y"]
        dist = math.hypot(ddx, ddy)
        if dist < 4 and (p["home"] or p.get("over")):   # arrived
            pet.jet = 0.0
            if p["home"]:
                self.dock()
                return
            p.update(x=tx, y=ty)
            self.drop(0.0, 1.0)               # settles onto the window top next tick
            return
        speed = min(JET_SPEED, dist * 0.12 + 1)
        p["vx"] += (ddx / dist * speed - p["vx"]) * 0.18
        p["vy"] += (ddy / dist * speed - p["vy"]) * 0.18
        p["x"] += p["vx"]
        p["y"] += p["vy"]
        pet.fly = (max(-1, min(1, round(p["vx"] / 6))), 1 if p["vy"] > 3 else (-1 if p["vy"] < -3 else 0))
        pos = (int(round(p["x"])), int(round(p["y"])))
        if pos != tuple(self.petwin.get_position()):
            self.petwin.move(*pos)

    @staticmethod
    def on_a_screen(x, y):
        display = Gdk.Display.get_default()
        for i in range(display.get_n_monitors()):
            r = display.get_monitor(i).get_geometry()
            if r.x <= x < r.x + r.width and r.y <= y < r.y + r.height:
                return True
        return False

    @staticmethod
    def screen_top(x):
        return workarea_for(x, 0).y

    def landed(self):
        self.phys["vx"] = 0.0
        self.pet.thud()
        self.cfg["pet"] = [int(self.phys["x"]), int(self.phys["y"])]
        save_config(self.cfg)


# ---- local API --------------------------------------------------------------
def make_handler(pet):
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code, body, ctype="application/json"):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            route = urlparse(self.path)
            src = (parse_qs(route.query).get("src") or ["claude"])[0]
            if route.path.rstrip("/") != "/event":
                return self._reply(404, '{"error":"not found"}')
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n > 0 else b""
            try:
                data = json.loads(raw or b"{}")
                if not isinstance(data, dict):
                    raise ValueError
            except ValueError:
                return self._reply(400, '{"error":"bad json"}')
            GLib.idle_add(pet.handle_event, data, src)
            self._reply(200, '{"ok":true}')

        def do_GET(self):
            p = self.path.rstrip("/")
            if p == "/state":
                return self._reply(200, json.dumps(pet.to_dict()))
            if p == "/health":
                return self._reply(200, "ok", "text/plain")
            self._reply(404, '{"error":"not found"}')

        def log_message(self, *a):
            pass

    return Handler


def main():
    pet = Pet()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(pet))
    except OSError:
        print(f"claude-pet: port {PORT} is busy — is Claude Pet already running?", file=sys.stderr)
        sys.exit(1)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    app = App(pet)
    app.show()
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
    pet.start_hop(10)
    pet.spawn_hearts(1)
    pet.peek_until = time.monotonic() + 2.5     # say hello
    Gtk.main()
    server.shutdown()
    server.server_close()   # free the port for the restarted copy
    if app.restart:
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)] + sys.argv[1:])


if __name__ == "__main__":
    main()
