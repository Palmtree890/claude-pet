# Claude Pet for Linux

A tiny pixel Claude that sits at the top of your screen and reacts to **Claude Code**, **Codex**, **Google Antigravity** (both the `agy` CLI and the app) and **Hermes Agent**.

| Claude Code is…            | The pet…                                                   |
|----------------------------|------------------------------------------------------------|
| thinking (prompt sent)     | looks up with a `…` thought bubble                         |
| running a tool             | types on a laptop: code fills the screen, glyphs fly out, the tag shows the tool (bash / edit / read / web / agent) |
| waiting for you            | waves with a `?` bubble                                    |
| done (`Stop`)              | hops with `^ ^` eyes and sparkles                          |
| tool error                 | shakes with `x x` eyes and a `!`                           |
| quiet for 60 s             | falls asleep (`z Z`)                                       |

## One pet per agent

The pet changes to match whichever agent is working, with a little poof when it switches:

| Agent       | Look |
|-------------|------|
| Claude Code | Orange |
| Codex       | The real Codex logo, the black cloud with `>_`, with little arms. The `_` cursor blinks, faster while Codex works. |
| Antigravity | The real Antigravity arch, floating above the ground, with floating hands |
| Hermes      | The real Hermes Agent icon, with little arms |

The Codex, Antigravity and Hermes logos ship with the app in `images/`, so the pet doesn't depend on any other software being installed:

| File | Source |
|------|--------|
| `images/codex.svg` | Codex agent icon, from Cursor's terminal agent icons |
| `images/antigravity.png` | Antigravity logo, from antigravity.google |
| `images/hermes.svg` | Hermes Agent app icon, from the Hermes Agent repository |

These logos are trademarks of their owners and are used only to show which agent is working. To use a different picture, put `codex.svg`/`.png`, `antigravity.svg`/`.png` or `hermes.svg`/`.png` in `~/.config/claude-pet/logos/`. If a logo is missing, that pet falls back to a drawn body in the agent's colours.

**Claude comes first.** While Claude Code is working, events from the other agents don't take over the pet, though they still count in the island's session total. Once Claude finishes, or after 3 minutes with no word from it, the next event from another agent takes over. Among the other agents, the most recent one wins. Right-click → *Try on a look* to preview each look.

## The island

The pet lives in a black notch at the top of the screen.

- **Compact:** the pet, what Claude is doing (for example *Running a command · npm test*), and a timer for the current turn.
- **Expanded:** hover to open it, click to keep it open. It shows the project name, the current state and detail, the number of tool calls this turn, and a log of recent activity: your prompts, tools, questions, finishes and errors.
- **Pops open by itself** for a few seconds when Claude finishes or needs you.

**Mouse:**
- Drag the island anywhere. Near the top edge it snaps flush and becomes a notch with curved ears, and near the centre it snaps to the middle. Anywhere else it's a floating pill.
- Drag the pet out of the island to let it roam the desktop. Let go and it falls until it lands on the top edge of a window, or on the bottom of the screen if there's no window under it. On a longer drop it opens a little parachute and drifts down.
- Throw it: let go while the mouse is still moving and the pet flies off in that direction, bouncing off the edges of your screens before it parachutes down.
- When it's idle, the pet strolls back and forth along the window top, or along the bottom of the screen. It turns around at the edges instead of falling off, and stands still while it's working, waiting for you or asleep.
- Every so often an idle pet crouches and jumps to the top of another window nearby, or hops down to the bottom of the screen. Windows too high to jump to, it reaches with a little jetpack.
- Right-click → *Put the pet back in the island* and it flies home on its jetpack.
- A pet sitting on a window follows the window when you move it. It sways like a real body would: it tips back when the window starts moving, lurches forward when it stops, rocking on one foot with its arms out, then settles. A sleeping pet wakes up for a moment when its window is shaken, then dozes off again. If you close, minimize or maximize that window, or switch workspace, it hangs in mid-air for a moment with a surprised `!`, then falls.
- Drop the pet back on the island to dock it again.
- Click the pet to pet it (hearts).
- Click the arrow at the bottom of the open island to hide it in a small tab at the top of the screen. A coloured line on the tab shows what the agent is doing, and pulses yellow when it needs you; the island doesn't pop open on its own while hidden. Click the tab to bring it back. A roaming pet stays out while the island is hidden, and docking it brings the island back. The hidden state is remembered.
- Right-click for every animation, roam/dock, keep open, hide/show island, "Move island back to top center", **Settings**, Restart and Quit.
- Positions are saved in `~/.config/claude-pet/config.json`. Clicks outside the island and pet go to whatever is underneath.

## Settings

**Right-click the pet or the island and choose Settings.** Changes take effect and are saved straight away.

| Setting | What it does |
|---------|--------------|
| Start at login | Adds or removes `~/.config/autostart/claude-pet.desktop`, the same entry `install.sh` makes |
| Open the island when an agent needs you | Turn off to stop the island popping open by itself; hovering still opens it |
| Pet strolls around | Lets the roaming pet walk back and forth while idle |
| Pet jumps between windows | Lets the idle pet jump to other windows and down to the bottom of the screen |
| Parachute when falling | Opens a parachute on longer drops |
| Jetpack | Lets the pet fly up to high windows, and home to the island when you put it back |
| Roaming pet size | Small, Normal, Large or Huge; the pet restarts to apply it |
| Open settings folder | Opens `~/.config/claude-pet/` |

**Restart Claude Pet** is in the same right-click menu, just above Quit.

The settings are stored in `~/.config/claude-pet/config.json` as `peek`, `walk`, `jump`, `parachute`, `jetpack` (true or false) and `pet_size` (3 to 6). To edit the file by hand, quit the pet first, because it rewrites the file when it saves.

## Install

```bash
curl -fsSL https://pet.palmtree.technology/install.sh | bash            # install or update
curl -fsSL https://pet.palmtree.technology/install.sh | bash -s -- --uninstall
```

The web installer downloads the app to `~/.local/share/claude-pet`, then runs the steps below for you. If Python's GTK bindings or Wnck are missing, it shows the exact command for apt, dnf, pacman or zypper and asks before running it with sudo. That's the only thing it uses sudo for. Add `bash -s -- --yes` to skip the question, or `--no-deps` to never install packages. With no terminal to ask on, it never runs sudo; it prints the command and stops. To install from a checkout instead:

```bash
./install.sh                 # hooks + app-menu entry + autostart
./install.sh --no-autostart
./install.sh --uninstall
python3 claude_pet.py &      # start it now
```

Needs `python3-gi python3-gi-cairo gir1.2-gtk-3.0`, `curl`, and an X11 session with a compositor for transparency. Cinnamon, GNOME on Xorg, KDE and XFCE with compositing all work.

`install.sh` adds hooks for every agent it finds:

| Agent       | Hooks file                     | Notes |
|-------------|--------------------------------|-------|
| Claude Code | `~/.claude/settings.json`      | |
| Codex       | `~/.codex/hooks.json`          | Async hooks. Run `/hooks` in Codex once to trust them; Codex skips untrusted hooks. |
| Antigravity | `~/.gemini/config/hooks.json`  | Shared by the CLI and the app, under the name `claude-pet`. It uses `PreInvocation`, `PostToolUse`, `Stop` and `SessionStart`. It does not use `PreToolUse`, because that hook has to answer a permission decision. So each tool appears as soon as it finishes, not while it runs. |
| Hermes      | `~/.hermes/config.yaml`        | A marked `hooks:` block calls `~/.hermes/agent-hooks/claude-pet.sh`, which is needed because Hermes runs hook commands without a shell. Hermes asks you to approve the hooks the first time you run `hermes chat`. The desktop app and gateway never ask, so approve them once in `hermes chat` or run `hermes --accept-hooks chat`. If your config already has a `hooks:` section, the installer prints what to add instead of editing it. |

Use `python3 install_hooks.py install codex` (or `uninstall antigravity`, and so on) to pick agents. The island shows which agent is active, for example *my-app · Codex*.

The hooks POST each hook's JSON to `127.0.0.1:47319/event`, with a 1 s timeout, and always exit 0. When the pet isn't running, curl fails at once. Before any change, the installer backs up each file to `<file>.claude-pet.bak`, and it leaves your other hooks alone.

## Website

`docs/` holds the project's website. Open `docs/index.html` in a browser, or serve it with GitHub Pages from the `docs` folder. Run `python3 docs/make_assets.py` to re-render its images from the current sprites.

## Scripting

```bash
curl -d '{"pet_state":"working","tool":"web"}' localhost:47319/event
curl localhost:47319/state
```

States: `idle thinking working waiting happy error sleeping`. Set `CLAUDE_PET_PORT` to use a different port.
