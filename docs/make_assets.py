#!/usr/bin/env python3
"""Render the website's images with the app's own drawing code.

    python3 docs/make_assets.py

For every agent it writes, into docs/assets/<agent>/, one sprite sheet per mood
(24 frames of 184×92 px, 100 ms each) and a picture of the expanded island.
site.js swaps between agents when you pick one on the page. Needs a display,
like the app itself.
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cairo  # noqa: E402
import claude_pet as cp  # noqa: E402

OUT = os.path.join(HERE, "assets")
SCALE = 4
FRAMES = 24          # each frame = 2 pet updates = 100 ms
FW, FH = cp.GW * SCALE, cp.GH * SCALE
AGENTS = ("claude", "codex", "antigravity", "hermes")

SHEETS = {           # file name -> how to pose the pet
    "idle": {},
    "thinking": {"state": "thinking"},
    "bash": {"state": "working", "tool": "bash"},
    "edit": {"state": "working", "tool": "edit"},
    "waiting": {"state": "waiting"},
    "happy": {"state": "happy"},
    "error": {"state": "error"},
    "sleeping": {"state": "sleeping", "warmup": 60},
    "walk": {"walk": True},
    "parachute": {"chute": True},    # drifting down (the roam picture slides it onto the window)
    "land": {"land": True},          # touching down: the canopy folds away
}

# the same little session, told in each agent's own tool names
CWD = "/home/you/Projects/my-app"
SESSION = {
    "claude": [("Read", {"file_path": CWD + "/src/cart.ts"}), ("Edit", {"file_path": CWD + "/src/cart.ts"}),
               ("Bash", {"command": "npm test"})],
    "codex": [("Bash", {"command": "rg -n total src/cart.ts"}),
              ("apply_patch", {"command": "*** Begin Patch\n*** Update File: src/cart.ts\n"}),
              ("Bash", {"command": "npm test"})],
    "antigravity": [("view_file", {"AbsolutePath": CWD + "/src/cart.ts"}),
                    ("replace_file_content", {"TargetFile": CWD + "/src/cart.ts"}),
                    ("run_command", {"CommandLine": "npm test"})],
    "hermes": [("read_file", {"path": CWD + "/src/cart.ts"}), ("patch", {"path": CWD + "/src/cart.ts"}),
               ("terminal", {"command": "npm test"})],
}


def sheet(agent, name, state="idle", tool=None, walk=False, warmup=40, chute=False, land=False):
    random.seed(f"{agent}-{name}")
    pet = cp.Pet()
    pet.agent = agent
    pet.set_state(state, tool)
    pet.until = None
    pet.hop = 0
    for _ in range(warmup):
        pet.update()
    if chute or land:
        pet.airborne, pet.chute, pet.fly = True, 1.0, (0, 1)
        pet.particles = []
    if land:
        pet.thud()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, FW * FRAMES, FH)
    cr = cairo.Context(surf)
    for i in range(FRAMES):
        for _ in range(2):
            pet.update()
            if walk:
                pet.walk_dir = 1
                pet.steps += 2
            if chute:
                pet.chute_t += 2         # the app sways it every 25 ms render tick
            if pet.chute_fold > 0:
                pet.chute_fold -= 0.12   # as App.physics folds it, two ticks per update
                if pet.chute_fold <= 0:
                    pet.stow_chute()
        frame = cairo.ImageSurface(cairo.FORMAT_ARGB32, FW, FH)
        cp.draw_pet(pet, cairo.Context(frame), SCALE)
        cr.set_source_surface(frame, i * FW, 0)
        cr.paint()
    surf.write_to_png(os.path.join(OUT, agent, f"pet-{name}.png"))


def expanded_island(app, agent):
    pet = cp.Pet()
    app.pet = pet
    events = [{"hook_event_name": "UserPromptSubmit", "prompt": "make the tests pass"}]
    for tool, args in SESSION[agent]:
        events += [{"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": args},
                   {"hook_event_name": "PostToolUse", "tool_name": tool}]
    events.pop()   # still running the last tool
    for ev in events:
        # Hermes events are already in the shared vocabulary here, so skip its translator
        pet.handle_event({**ev, "cwd": CWD, "session_id": "demo", "_hermes_done": True}, agent)
    random.seed(3)
    for _ in range(50):
        pet.update()
    pet.hop = 0
    pet.particles = [p for p in pet.particles if p["kind"] != "spark"]
    app.e = 1.0
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, cp.IW, cp.IH)
    app.draw_island(None, cairo.Context(surf))
    surf.write_to_png(os.path.join(OUT, agent, "island.png"))


def favicon():
    pet = cp.Pet()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 64, 64)
    cr = cairo.Context(surf)
    cr.translate(-7 * 2, -2 * 2 + 8)
    cp.draw_pet(pet, cr, 2, shadow=False)
    surf.write_to_png(os.path.join(OUT, "favicon.png"))


def main():
    cp.CONFIG_FILE = os.path.join(OUT, ".scratch-config.json")   # don't touch the user's config
    app = cp.App(cp.Pet())
    app.at_top = lambda: True
    for agent in AGENTS:
        os.makedirs(os.path.join(OUT, agent), exist_ok=True)
        for name, pose in SHEETS.items():
            sheet(agent, name, **pose)
        expanded_island(app, agent)
        print(f"wrote assets/{agent}/ ({len(SHEETS)} sheets + island.png)")
    favicon()
    print("wrote assets/favicon.png")
    try:
        os.remove(cp.CONFIG_FILE)
    except OSError:
        pass


if __name__ == "__main__":
    main()
