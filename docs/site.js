// Claude Pet docs: plays a pretend session in the hero island, animates the
// sprite sheets, and swaps every picture to the agent you pick.
// Sheets come from make_assets.py: assets/<agent>/pet-<name>.png, 24 frames, 100 ms each.
(() => {
  const FRAMES = 24, FRAME_MS = 100;
  const AGENTS = { claude: "Claude Code", codex: "Codex", antigravity: "Antigravity", hermes: "Hermes" };
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let agent = "claude";

  // ---- sprites --------------------------------------------------------------
  function setSheet(el, sheet) {
    el.dataset.sheet = sheet;
    el.style.backgroundImage = `url(assets/${agent}/pet-${sheet}.png)`;
  }
  function setFrame(el, i) {
    const w = el.getBoundingClientRect().width;
    el.style.backgroundPositionX = `${-(i % FRAMES) * w}px`;
  }
  const players = new Map();
  function play(el) {
    if (reduce || players.has(el)) return;
    let i = 0;
    players.set(el, setInterval(() => setFrame(el, ++i), FRAME_MS));
  }
  function stop(el) {
    clearInterval(players.get(el));
    players.delete(el);
    setFrame(el, 0);
  }

  // mood rows animate only while you point at them
  document.querySelectorAll(".states li").forEach((li) => {
    const s = li.querySelector(".sprite");
    li.addEventListener("mouseenter", () => play(s));
    li.addEventListener("mouseleave", () => stop(s));
    li.addEventListener("focus", () => play(s));
    li.addEventListener("blur", () => stop(s));
  });
  // the roaming pet parachutes onto the window, folds its canopy, then strolls
  const walker = document.querySelector(".walker");
  if (walker) {
    const roam = walker.closest(".roam");
    const DROP_MS = FRAMES * FRAME_MS;   // one sheet each for the drift and the landing
    let timers = [];
    // at rest it hangs in the sky under its parachute; with reduced motion it just stands on the window
    const reset = () => {
      timers.forEach(clearTimeout);
      timers = [];
      stop(walker);
      walker.classList.remove("drifting");
      walker.classList.toggle("aloft", !reduce);
      setSheet(walker, reduce ? "walk" : "parachute");
      setFrame(walker, 0);
    };
    const step = (sheet, drifting) => {
      stop(walker);
      walker.classList.remove("aloft");
      setSheet(walker, sheet);
      walker.classList.toggle("drifting", drifting);
      setFrame(walker, 0);
      play(walker);
    };
    roam.addEventListener("mouseenter", () => {
      if (reduce) return;
      reset();
      step("parachute", true);
      timers.push(setTimeout(() => step("land", false), DROP_MS));
      timers.push(setTimeout(() => step("walk", false), 2 * DROP_MS));
    });
    roam.addEventListener("mouseleave", reset);
    reset();
  }

  // ---- the island demo ------------------------------------------------------
  const island = document.querySelector(".island");
  const desk = document.querySelector(".desk");
  const pet = island.querySelector(".island-pet");
  const label = island.querySelector(".island-label");
  const detail = island.querySelector(".island-detail");
  const timer = island.querySelector(".island-timer");
  const title = island.querySelector(".island-title");
  const count = island.querySelector(".island-count");
  const log = island.querySelector(".island-log");
  const shot = document.querySelector(".island-shot");

  const C = {
    grey: "#9a9ba4", think: "#ea9474", bash: "#73d973", edit: "#f59e66",
    read: "#fad661", wait: "#fad14d", done: "#8ce68c",
  };
  // The same session, told in each agent's own tool names.
  // Antigravity's hooks only report finished tools, so it never stops to ask.
  const TOOLS = {
    claude: {
      read: ["Reading", "src/cart.ts", "Read  src/cart.ts", C.read],
      edit: ["Editing", "src/cart.ts", "Edit  src/cart.ts", C.edit],
      test: ["Running a command", "npm test", "Bash  npm test", C.bash],
      ask: "Approve Bash?  git push",
      push: ["Running a command", "git push", "Bash  git push", C.bash],
    },
    codex: {
      read: ["Running a command", "rg -n total src/cart.ts", "Bash  rg -n total src/cart.ts", C.bash],
      edit: ["Editing", "src/cart.ts", "apply_patch  src/cart.ts", C.edit],
      test: ["Running a command", "npm test", "Bash  npm test", C.bash],
      ask: "Approve Bash?  git push",
      push: ["Running a command", "git push", "Bash  git push", C.bash],
    },
    antigravity: {
      read: ["Reading", "src/cart.ts", "view_file  src/cart.ts", C.read],
      edit: ["Editing", "src/cart.ts", "replace_file_content  src/cart.ts", C.edit],
      test: ["Running a command", "npm test", "run_command  npm test", C.bash],
      ask: null,
      push: ["Running a command", "git push", "run_command  git push", C.bash],
    },
    hermes: {
      read: ["Reading", "src/cart.ts", "read_file  src/cart.ts", C.read],
      edit: ["Editing", "src/cart.ts", "patch  src/cart.ts", C.edit],
      test: ["Running a command", "npm test", "terminal  npm test", C.bash],
      ask: "Approve? git push",
      push: ["Running a command", "git push", "terminal  git push", C.bash],
    },
  };

  function buildScript() {
    const t = TOOLS[agent];
    const tool = (sheet, [lab, det, line, color], ms) =>
      ({ sheet, label: lab, color, detail: det, ms, tool: true, log: [line, color] });
    const steps = [
      { sheet: "idle", label: "Resting", color: C.grey, detail: "My App", ms: 2600 },
      { sheet: "thinking", label: "Thinking…", color: C.think, detail: "make the checkout tests pass", ms: 2600,
        start: true, log: ["You: make the checkout tests pass", C.think] },
      tool("bash", t.read, 2200),
      tool("edit", t.edit, 3000),
      tool("bash", t.test, 3200),
    ];
    if (t.ask) {
      steps.push({ sheet: "waiting", label: "Needs you", color: C.wait, detail: t.ask, ms: 3200, peek: true,
                   log: [t.ask, C.wait] });
    }
    steps.push(
      tool("bash", t.push, 2400),
      { sheet: "happy", label: "Done!", color: C.done, detail: "", ms: 3000, stop: true, peek: true },
      { sheet: "idle", label: "Resting", color: C.grey, detail: "My App", ms: 3000 },
      { sheet: "sleeping", label: "Asleep", color: C.grey, detail: "My App", ms: 4000 },
    );
    return steps;
  }

  let script = buildScript();
  let turnStart = null, turnEnd = null, tools = 0, entries = [];
  let pinned = false, hovering = false, peeking = false, peekTimer = null;

  const fmt = (s) => (s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`);
  const elapsed = () => Math.floor(((turnEnd ?? Date.now()) - turnStart) / 1000);

  function renderLog() {
    log.replaceChildren(...entries.slice(0, 5).map(([text, color, t]) => {
      const row = document.createElement("span");
      row.className = "log-row";
      row.setAttribute("role", "listitem");
      row.style.setProperty("--dot", color);
      const a = document.createElement("span"), b = document.createElement("span");
      a.textContent = text;
      const ago = Math.floor((Date.now() - t) / 1000);
      b.textContent = ago < 5 ? "now" : `${ago}s`;
      row.append(a, b);
      return row;
    }));
  }

  function tick() {
    timer.textContent = turnStart ? fmt(elapsed()) : "";
    count.textContent = tools ? `${tools} tool call${tools === 1 ? "" : "s"} this turn` : "Nothing running";
    renderLog();
  }

  function setOpen() {
    const open = pinned || hovering || peeking;
    island.classList.toggle("open", open);
    island.setAttribute("aria-expanded", String(open));
  }

  function show(step) {
    setSheet(pet, step.sheet);
    label.textContent = step.label;
    island.style.setProperty("--label", step.color);
    if (step.start) { turnStart = Date.now(); turnEnd = null; tools = 0; }
    if (step.tool) tools += 1;
    if (step.stop) {
      turnEnd = Date.now();
      step = { ...step, detail: `Finished in ${fmt(elapsed())} · ${tools} tools` };
      entries.unshift([step.detail, C.done, Date.now()]);
    }
    if (step.log) entries.unshift([...step.log, Date.now()]);
    entries = entries.slice(0, 8);
    detail.textContent = step.detail;
    if (step.peek) {
      peeking = true; setOpen();
      clearTimeout(peekTimer);
      peekTimer = setTimeout(() => { peeking = false; setOpen(); }, 2400);
    }
    tick();
  }

  // keep the notch's curved "ears" hugging the island as it resizes
  new ResizeObserver(([e]) => desk.style.setProperty("--iw", `${e.target.offsetWidth}px`)).observe(island);

  island.addEventListener("mouseenter", () => { hovering = true; setOpen(); });
  island.addEventListener("mouseleave", () => { hovering = false; setOpen(); });
  island.addEventListener("click", () => { pinned = !pinned; setOpen(); });

  // ---- session loop ---------------------------------------------------------
  let n = 1, stepTimer = null;   // open on "Thinking…" rather than the quiet resting state
  function next() {
    const step = script[n++ % script.length];
    show(step);
    stepTimer = setTimeout(next, step.ms);
  }
  function restart() {
    clearTimeout(stepTimer);
    entries = []; turnStart = null; tools = 0;
    if (reduce) {
      // no autoplay: show one representative moment, still openable
      script.slice(1, 5).forEach(show);
      return;
    }
    n = 1;
    next();
  }

  // ---- agent picker -----------------------------------------------------------
  function applyAgent(name, remember) {
    if (!AGENTS[name]) return;
    agent = name;
    document.querySelectorAll(".sprite[data-sheet]").forEach((el) => setSheet(el, el.dataset.sheet));
    if (shot) shot.src = `assets/${agent}/island.png`;
    title.textContent = `My App · ${AGENTS[agent]}`;
    const radio = document.querySelector(`.picker input[value="${agent}"]`);
    if (radio) radio.checked = true;
    if (remember) {
      try { localStorage.setItem("claude-pet-agent", agent); } catch (_) { /* private mode */ }
      const url = new URL(location.href);
      url.searchParams.set("agent", agent);
      history.replaceState(null, "", url);
    }
    script = buildScript();
    restart();
  }
  document.querySelectorAll(".picker input").forEach((r) =>
    r.addEventListener("change", () => applyAgent(r.value, true)));

  let first = new URLSearchParams(location.search).get("agent");
  if (!AGENTS[first]) {
    try { first = localStorage.getItem("claude-pet-agent"); } catch (_) { first = null; }
  }
  applyAgent(AGENTS[first] ? first : "claude", false);

  if (!reduce) {
    let frame = 0;
    setInterval(() => setFrame(pet, ++frame), FRAME_MS);
    setInterval(tick, 1000);
  }
})();
