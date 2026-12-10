const expoMap = (() => {
  const board = document.getElementById("expo-map");
  const canvas = document.getElementById("links");
  const pen = canvas.getContext("2d");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const nodes = Object.fromEntries(
    ["amf", "smf", "agent", "ue", "ran", "upf", "router", "edge"].map((name) => [
      name, document.getElementById("map-" + name),
    ]),
  );
  const palette = getComputedStyle(document.documentElement);
  const colorToken = (name) => palette.getPropertyValue(name).trim();
  const colors = {
    control: colorToken("--signal"),
    user: colorToken("--plane-user"),
    error: colorToken("--fault"),
    idle: colorToken("--link-idle"),
    evidence: colorToken("--evidence"),
  };
  let geometry = {};
  let network = {};
  let pulses = [];
  let frame;
  let paused = reducedMotion.matches;

  function applyMotion() {
    document.body.classList.toggle("motion-paused", paused);
    const button = document.getElementById("motion");
    button.setAttribute("aria-pressed", String(paused));
    button.textContent = paused ? "Play motion" : "Pause motion";
    refresh();
  }

  function measure() {
    const box = board.getBoundingClientRect();
    const ratio = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(box.width * ratio);
    canvas.height = Math.round(box.height * ratio);
    pen?.setTransform(ratio, 0, 0, ratio, 0, 0);
    geometry = Object.fromEntries(Object.entries(nodes).map(([name, node]) => {
      const rect = node.getBoundingClientRect();
      return [name, { x: rect.left - box.left + rect.width / 2, y: rect.top - box.top + rect.height / 2,
        w: rect.width / 2, h: rect.height / 2 }];
    }));
    refresh();
  }

  function outside(node, toward) {
    const dx = toward.x - node.x;
    const dy = toward.y - node.y;
    const scale = Math.min((node.w + 1) / Math.abs(dx), (node.h + 1) / Math.abs(dy));
    return { x: node.x + dx * scale, y: node.y + dy * scale };
  }

  function dot(point, color, radius) {
    pen.fillStyle = color;
    pen.shadowColor = color;
    pen.shadowBlur = 11;
    pen.beginPath();
    pen.arc(point.x, point.y, radius, 0, Math.PI * 2);
    pen.fill();
    pen.shadowBlur = 0;
  }

  function wire(from, to, state, kind, time, offset) {
    const start = outside(geometry[from], geometry[to]);
    const end = outside(geometry[to], geometry[from]);
    const color = state === "fault" ? colors.error : state === "idle" ? colors.idle : colors[kind];
    pen.strokeStyle = color;
    pen.lineWidth = state === "fault" ? 2.3 : 1.7;
    pen.setLineDash(state === "fault" ? [5, 5] : kind === "control" ? [4, 4] : []);
    pen.beginPath();
    pen.moveTo(start.x, start.y);
    pen.lineTo(end.x, end.y);
    pen.stroke();
    pen.setLineDash([]);
    if (paused || state !== "live") return;
    const cycle = (time / 1050 + offset) % 1;
    dot({ x: start.x + (end.x - start.x) * cycle, y: start.y + (end.y - start.y) * cycle }, color, 2.7);
  }

  function telemetry(now) {
    for (const pulse of pulses) {
      const { name, started, outbound } = pulse;
      const from = geometry[name];
      const to = geometry.agent;
      const start = outside(from, to);
      const end = outside(to, from);
      const bend = { x: end.x - 7, y: start.y };
      const progress = Math.min(1, (now - started) / 3900);
      pen.save();
      pen.globalAlpha = Math.max(.22, 1 - progress);
      pen.strokeStyle = colors.evidence;
      pen.lineWidth = 1.6;
      pen.setLineDash([3, 5]);
      pen.beginPath();
      pen.moveTo(start.x, start.y);
      pen.quadraticCurveTo(bend.x, bend.y, end.x, end.y);
      pen.stroke();
      if (!paused) {
        const position = ((now - started) / 1250) % 1;
        const t = outbound ? 1 - position : position;
        const inverse = 1 - t;
        dot({
          x: inverse * inverse * start.x + 2 * inverse * t * bend.x + t * t * end.x,
          y: inverse * inverse * start.y + 2 * inverse * t * bend.y + t * t * end.y,
        }, colors.evidence, 3);
      }
      pen.restore();
    }
  }

  function draw(now) {
    if (!pen || !geometry.ue) return;
    pen.clearRect(0, 0, board.clientWidth, board.clientHeight);
    const { registered, session, n3, n6, edge, accessFault, dnnFault, edgeFault } = network;
    wire("ue", "ran", accessFault ? "fault" : registered ? "live" : "idle", "user", now, .11);
    wire("ran", "amf", accessFault ? "fault" : registered ? "live" : "idle", "control", now, .75);
    wire("amf", "smf", session || dnnFault ? "live" : "idle", "control", now, .1);
    wire("smf", "upf", session ? "live" : "idle", "control", now, .45);
    wire("ran", "upf", accessFault ? "fault" : n3 ? "live" : "idle", "user", now, .3);
    wire("upf", "router", n6 || "idle", "user", now, .87);
    wire("router", "edge", edgeFault ? "fault" : n6 === "live" && edge ? "live" : "idle", "user", now, .56);
    pulses = pulses.filter(({ started }) => now - started < 3900);
    telemetry(now);
    for (const [name, node] of Object.entries(nodes)) {
      node.dataset.evidence = pulses.some((pulse) => pulse.name === name) ? "fresh" : "";
    }
  }

  function animate(time) {
    draw(time);
    frame = requestAnimationFrame(animate);
  }

  function refresh() {
    if (paused || document.hidden) {
      if (frame != null) cancelAnimationFrame(frame);
      frame = undefined;
      draw(performance.now());
    } else if (frame == null) {
      frame = requestAnimationFrame(animate);
    }
  }

  document.getElementById("motion").addEventListener("click", () => { paused = !paused; applyMotion(); });
  reducedMotion.addEventListener("change", (event) => { paused = event.matches; applyMotion(); });
  document.addEventListener("visibilitychange", refresh);
  const resize = new ResizeObserver(measure);
  resize.observe(board);
  for (const node of Object.values(nodes)) resize.observe(node);
  applyMotion();

  return {
    update(state) { network = state; refresh(); },
    signal(names, outbound) {
      const started = performance.now();
      pulses = pulses.filter((pulse) => !names.includes(pulse.name));
      pulses.push(...names.map((name) => ({ name, outbound, started })));
      refresh();
    },
    clear() { pulses = []; refresh(); },
  };
})();
