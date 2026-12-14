# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Linux (X11) desktop pet: a pixel creature in a fake "dynamic island" at the top of the screen. It reacts to coding agents (Claude Code, Codex, Google Antigravity, Hermes Agent) through their hook systems. It uses Python 3, GTK 3 via PyGObject, cairo and the optional Wnck. There are no third-party pip packages, no build step and no test suite.

## Commands

```bash
python3 claude_pet.py &                    # run (one instance; it owns 127.0.0.1:47319)
kill $(pgrep -f "^(/usr/bin/)?python3 (.*/)?claude_pet.py$")  # stop it, however it was started (a menu restart runs /usr/bin/python3 /full/path); don't use `pkill -f claude_pet.py`, which matches your own shell
python3 -m py_compile claude_pet.py install_hooks.py   # quick syntax check

./install.sh [--no-autostart|--uninstall]  # hooks + app-menu entry + ~/.config/autostart
python3 install_hooks.py install|uninstall [claude] [codex] [antigravity] [hermes]

# drive the pet without an agent
curl -d '{"pet_state":"working","tool":"edit"}' localhost:47319/event
echo '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"ls"}}' \
  | curl -s --data-binary @- 'localhost:47319/event?src=codex'
curl localhost:47319/state
```

To try installer changes safely, run them with `HOME=<scratch dir>` against copies of the real config files. They edit the user's global agent configs.

Visual changes are checked by rendering offscreen and looking at the PNG. `draw_pet(pet, cairo.Context(surface), scale)` and `App.draw_island(None, ctx)` both draw onto a `cairo.ImageSurface` without showing a window. Physics and walking can be tested by creating an `App`, calling `drop()`, and running `Gtk.main()` under a `GLib.timeout_add` that quits.

## Architecture (claude_pet.py)

**Event flow:** agent hook → `curl POST /event?src=<agent>` → `ThreadingHTTPServer` thread → `GLib.idle_add(pet.handle_event, data, src)` → GTK main thread. All model and UI state is touched only on the GTK thread.

**Normalisation:** `Pet.handle_event` speaks Claude Code's hook vocabulary (`UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Notification`, `Stop`, …). Codex payloads already match it. Other agents are translated first:
- `from_antigravity()`: camelCase `hookEventName` payloads, detected by key.
- `from_hermes()`: lowercase events such as `pre_tool_call`, selected by `src=hermes`.

Each returns a list of Claude-style events, some of them internal: `_Invocation`, `_TurnError`, `_Resume`, `Interrupt`. Those are fed back through `handle_event`. `tool_kind()` and `describe_tool()` map every agent's tool names and arg shapes onto `bash/edit/read/web/agent/other` and a one-line detail.

**Agent priority:** `claude_busy_until` blocks other agents from changing the pet while Claude Code is mid-turn. `pet.agent` selects the palette and accessory, and changing it goes through `switch_agent()`.

**Model vs. rendering:**
- `Pet` holds the state machine and the animation counters. `update()` runs every 50 ms (every other 25 ms render tick).
- Drawing is module-level functions in "sprite units". The global `S` (screen px per sprite px) is set at the start of `draw_pet` along with the agent palette globals `BODY/BODY_HI/BODY_DK/EYE`, so the same sprite draws at 2–3× in the island and 4× when floating.
- The canvas is `GW×GH` = 46×23 sprite px. Feet are at y=21, and the body spans x≈8–24.

**Logo bodies:** Codex, Antigravity and Hermes draw their real logo as the body through `draw_logo_body`/`logo_surface`, in place of the drawn body and face. Only the drawn Claude pet has legs. Logo pets sit on the ground (12 units; Antigravity's arch is 16). Logos ship in `images/`, and `~/.config/claude-pet/logos/` overrides them. The web installer and the Pages workflow both ship `images/` with the app. Keep the logos out of the website's own imagery (`docs/assets`). The Codex glyphs are cut-out holes, so it is drawn with a white rim plus white behind `CODEX_GLYPHS`, and the cursor blinks by covering `CODEX_CURSOR`.

**Windows (`App`):** two `DOCK`-type, RGBA, keep-above windows.
- **Island** (`IW×IH`): animates between compact and expanded through `self.e`. Its input shape is reset every tick to the visible pill, so the rest of the window is click-through. It draws as a notch, with concave "flares", when its window sits at the top of the work area. `self.hidden` (saved as `island_hidden`) shrinks it, through `self.hh`, into a `TW×TH` tab drawn by `draw_tab`; the hide arrow is `chevron_rect`, shown only when expanded. While hidden, `want` is forced false, so peeks don't open it.
- **Floating pet** (`petwin`): shown when the pet is undocked. Dragging the pet out of the island is handled by the island's motion events, because the island holds the implicit grab, and those events move `petwin`.

**Physics (`App.physics`/`walk`):** the floating pet is in `fall`, `perch` (on a window xid, at an x offset `rel`) or `ground` mode. Wnck's `get_geometry()` is the visible frame, without CSD shadows, in device pixels, so it is divided by the scale factor. The pet lands only on visible top edges of `NORMAL/DIALOG` windows on the active workspace. After `CHUTE_AFTER` ticks of free fall a parachute opens (`pet.chute`, drawn by `draw_chute`) and slows the fall to about `CHUTE_FALL`. On landing it folds away through `pet.chute_fold`. **Throwing:** while the pet is dragged, `track()` records the pointer, and on release `throw_velocity()` turns the last ~80 ms into `vx/vy` (px per tick, capped at `THROW_MAX`) for `drop()`. In the air, `fly_sideways()` carries it sideways with `AIR_DRAG` and bounces it off the outer edges of the screens; it also bonks off the top of the work area. The parachute only counts ticks on the way down, and `pet.fly` aims the eyes along the flight. The pet has no ground shadow while it's `airborne`. **Jumping:** `maybe_jump()` (called from `perch`/`ground` before `walk`) occasionally picks a target with `pick_jump()`: a visible, uncovered window top within 450 px across, at most 220 px up (650 with the jetpack), or the floor beside its window. Targets more than 220 px up are reached by jetpack instead. It crouches for 8 ticks (`pet.crouch`), then `drop()`s with a ballistic `vx/vy` aimed at the target. `p["jump"]` turns off air drag and the parachute, and `p["from"]` stops it landing back on the window it left. **Jetpack:** mode `jet` (`take_off`/`jet_step`) steers toward `jet_target()` at up to `JET_SPEED`, while `pet.jet` draws the tanks and flames (`draw_jetpack`). To a window it first aims 50 px above the top (`p["over"]`), then settles and lands by switching to `fall`. If the window vanishes mid-flight, it falls. `fly_home()` (the menu's "Put the pet back in the island") flies to the docked pet's spot and calls `dock()`. **Window reactions:** in `perch`, `sway()` treats the pet as a damped spring driven by the window's (smoothed) acceleration: `pet.lean` (radians) and `pet.bounce` (sprite px). `draw_pet` then draws the upright sprite (`draw_pet_upright`) to a temporary surface and paints it rotated about the outer edge of the foot it tips toward, with `LEAN_FILTER`. Shaking sets `pet.wobble` (arms out, windmilling past 0.14 rad, alarmed eyes past 0.18) and calls `pet.startle()`: a sleeping pet goes `idle` for 2.5 s, then back to `sleeping` (`pet.groggy`; it doesn't walk or jump meanwhile). Leaving `perch` or docking straightens it up. `pet.wake()` is called whenever the pet leaves the ground (picked up, `drop()`, `take_off()`, `hang`), and `update()` never puts an `airborne` pet to sleep. A vanished window switches to mode `hang` for 12 ticks with `pet.surprise` (wide eyes, `!` bubble), then falls.

**Persistence:** `~/.config/claude-pet/config.json` stores the island and pet positions and `pet_floating`.

**Settings:** users open them by right-clicking the pet or the island and choosing Settings; keep README.md's Settings section and the site's `#settings` section in step with this menu. It is built by `App.settings_menu`, and "Restart Claude Pet" sits in the main right-click menu. The keys `peek`, `walk`, `jump`, `parachute` and `jetpack` are booleans in the config that default to true. `pet_size` (3–6, the value of `FLOAT_S`) is read in `App.__init__`, which also sets `FEET`/`MID`; changing it restarts the pet. "Start at login" writes or removes `~/.config/autostart/claude-pet.desktop` (`set_autostart`), matching what `install.sh` writes. Restart sets `app.restart`, quits GTK, and `main()` frees the port and then `os.execv`s itself.

## install_hooks.py

Hooks always forward stdin to `curl -m 1`. They must never block the agent or change its decisions.

- **Claude Code / Codex** (`~/.claude/settings.json`, `~/.codex/hooks.json`): entries are found and removed by the `# claude-pet` marker inside the command. Codex hooks are `async` and must be trusted via `/hooks` in Codex.
- **Antigravity** (`~/.gemini/config/hooks.json`): a top-level named key `claude-pet`. The command must print `{}`. `PreToolUse` is deliberately not hooked, because its output is a permission decision.
- **Hermes** (`~/.hermes/config.yaml`): a commented YAML file, so it is edited as text inside `# >>> claude-pet hooks … >>>` / `# <<< claude-pet hooks <<<` markers. The installer refuses if the file already has a top-level `hooks:`. The commands run without a shell, so they call `~/.hermes/agent-hooks/claude-pet.sh`. Consent lives in `~/.hermes/shell-hooks-allowlist.json`; check it with `hermes hooks list` or `hermes hooks doctor`.

Every write makes a `<file>.claude-pet.bak` first. Uninstalling must leave the file as it was before install.

## docs/ (website)

`docs/` is a static site with no build step: `index.html`, `style.css` and `site.js`. All images in `docs/assets/<agent>/` (`pet-<mood>.png` sheets plus `island.png`, for claude/codex/antigravity/hermes) are rendered by the app's own drawing code. Run `python3 docs/make_assets.py` after changing sprites; it needs a display. Each sheet is 24 frames of 184×92 px at 100 ms, and `site.js` relies on that. The roam picture uses `pet-parachute` and `pet-land`: at rest it hangs in the sky (`.aloft`), and on hover `site.js` drifts it onto the window (`.drifting`, one sheet long), plays `land`, then `walk`. The hero's agent picker swaps every `.sprite[data-sheet]`, the island picture and the demo session's tool names (`TOOLS` in `site.js`). The choice is kept in `?agent=` and localStorage. The CSS fallbacks point at `assets/claude/`.

**Web installer and deploy:** `curl -fsSL https://pet.palmtree.technology/install.sh | bash` runs `docs/install.sh`. That script downloads `claude_pet.py`, `install_hooks.py` and `install.sh` from the site's `/app/` folder into `~/.local/share/claude-pet`, runs the local `install.sh` and starts the pet. It accepts `--no-autostart`, `--no-start`, `--uninstall`, `--yes` and `--no-deps`. Missing system packages are installed with sudo only after a yes on `/dev/tty`, because stdin is the script itself. With no terminal and no `--yes`, it never runs sudo. Package lists per manager (apt/dnf/pacman/zypper) are in the `case "$pm"` block. To test the prompts, put a fake `sudo` and a `python3` wrapper that fails the `"Gtk"`/`"Wnck"` checks first on `PATH`, and use `script -qec` to get a terminal. `/app/` is not in the repo: `.github/workflows/pages.yml` copies the current app files in at deploy time, so they can't drift from the code. `docs/CNAME` sets the domain. The repo's Pages source must be **GitHub Actions** (`build_type=workflow`): a branch deploy of `/docs` would publish the site without `/app/` and break the installer. To test it end to end, assemble `_site` the way the workflow does, serve it with `python3 -m http.server`, and run the one-liner with `CLAUDE_PET_URL=http://127.0.0.1:<port>`, `HOME=<scratch dir>` and `--no-start`.
