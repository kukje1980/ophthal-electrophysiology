/* The preview uses the full physical pixel grid of the stimulus display.
   Optional photometry is deliberately independent of rendering and recording. */
(() => {
  "use strict";
  const el = id => document.getElementById(id);
  const value = id => el(id).valueAsNumber;
  const canvas = el("stim-canvas"), stage = el("stage");
  const ctx = canvas.getContext("2d", { alpha: false });
  const meters = ["white", "black", "peripheralWhite", "peripheralBlack"];
  const qs = new URLSearchParams(location.search);
  const fullscreen = () => document.fullscreenElement === stage;
  const fixed = (n, d = 2) => n.toFixed(d);
  const positive = (v, fallback) => Number.isFinite(v) && v > 0 ? v : fallback;
  const gray = n => `rgb(${n},${n},${n})`;
  let protocols, step, plan, hex, pattern, multifocal, running = false;
  let start, frame, lastIndex, rate, pixelSignature;
  const distances = { pattern: 1000, multifocal: 350 };
  const currentGroup = () => multifocal ? "multifocal" : "pattern";

  function physicalGrid() {
    const dpr = window.devicePixelRatio || 1;
    const widthPx = Math.round((fullscreen() ? stage.clientWidth : screen.width) * dpr);
    const heightPx = Math.round((fullscreen() ? stage.clientHeight : screen.height) * dpr);
    const profile = el("display").value;
    const custom = profile === "custom" && value("widthMm") > 0 && value("heightMm") > 0;
    const pitch = (Number(profile) || 27) * 25.4 / Math.hypot(widthPx, heightPx);
    const widthMm = custom ? value("widthMm") : widthPx * pitch;
    const heightMm = custom ? value("heightMm") : heightPx * pitch;
    const distanceMm = positive(value("distanceMm"), distances[currentGroup()]);
    el("custom").hidden = profile !== "custom";
    el("source").textContent = custom ? "직접 입력" : (profile === "custom" ? "27형 기본값" : "규격 추정");
    el("screen-info").textContent =
      `${widthPx} × ${heightPx} px · ${fixed(widthMm,1)} × ${fixed(heightMm,1)} mm`;
    return {widthPx, heightPx, widthMm, heightMm, distanceMm};
  }

  function photometry() {
    if (!pattern) return;
    const out = el("result");
    const readings = Object.fromEntries(meters.map(id => [id, el(id).value ? value(id) : null]));
    if (meters.every(id => readings[id] === null)) {
      out.className = "";
      out.textContent = "선택 입력 · 밝기 측정값이 없습니다.";
      return;
    }
    const m = IscevPattern.photometry({ kind: step.kind, ...readings });
    const parts = [];
    if (m.mean != null) parts.push(`중앙 평균 ${fixed(m.mean)} cd/m² · 대비 ${fixed(m.contrastPct)}%`);
    if (m.variationPct != null) parts.push(`중앙 기준 외곽 차이 ${fixed(m.variationPct)}%`);
    parts.push(m.ok ? "입력한 정적 수치 범위 충족 · 반전 중 휘도 변화는 별도 측정" : m.errors.join(" "));
    out.textContent = parts.join(" / ");
    out.className = m.ok ? "ok" : "bad";
  }

  function clearReadings() {
    for (const id of meters) el(id).value = "";
    photometry();
  }

  function checkerboard(index) {
    const p = plan;
    const code = (name, fallback) => el(name).value !== "" && el(name).validity.valid ? value(name) : fallback;
    const light = gray(code("high",255)), dark = gray(code("low",0));
    ctx.fillStyle = gray(code("surround",186));
    ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.fillStyle = dark;
    ctx.fillRect(p.x,p.y,p.width,p.height);
    ctx.fillStyle = light;
    for (let y = 0; y < p.rows; y++) {
      for (let x = IscevPattern.isWhite(0, y, index) ? 0 : 1; x < p.cols; x += 2) {
        ctx.fillRect(p.x + x * p.checkWidth, p.y + y * p.checkHeight, p.checkWidth, p.checkHeight);
      }
    }
    // A small symmetric mark at the intersection of four complete checks.
    // About 0.2° across on a calibrated grid, independent of check size.
    const r = Math.max(1, Math.round(0.1 * p.checkWidth / (p.checkDegX || step.stimulus.check_deg)));
    ctx.fillStyle = "#df2841";
    ctx.fillRect(p.centerX - r, p.centerY - 1, 2*r, 2);
    ctx.fillRect(p.centerX - 1, p.centerY - r, 2, 2*r);
  }

  function paint(index, elapsed) {
    if (plan) return checkerboard(index);
    if (hex) {
      // Retain the illustrative motion only as a visual preview.
      if (index > 0) hex.cells.forEach((c,i) => {
        c.light = !!((((index * 73856093) ^ (i * 19349663)) >>> ((i + index) % 17)) & 1);
      });
      return IscevMf.draw(ctx, hex);
    }
    const light = running && (step.kind === "flicker" ? index % 2 === 1 : elapsed % (1000 / rate) < 4);
    ctx.fillStyle = light ? "#fff" : "#000";
    ctx.fillRect(0,0,canvas.width,canvas.height);
  }

  function tick(now) {
    if (!running) return;
    if (!stage.getClientRects().length) {
      // The offline demo also contains an exam tab. Skip hidden frames.
      frame = requestAnimationFrame(tick);
      return;
    }
    if (start == null) start = now;
    const elapsed = now - start;
    const index = plan ? IscevPattern.reversalIndex(elapsed, rate) :
      Math.floor(elapsed * (hex ? 1 / 60 : rate * 2 / 1000));
    if (index !== lastIndex || (!plan && !hex && step.kind !== "flicker")) paint(index,elapsed);
    lastIndex = index;
    frame = requestAnimationFrame(tick);
  }

  function playback(on) {
    cancelAnimationFrame(frame);
    running = on;
    el("toggle").textContent = on ? "일시 정지" : "재생";
    if (on) {
      start = null;
      lastIndex = -1;
      frame = requestAnimationFrame(tick);
    } else if (!plan && !hex) {
      paint(0,0);
    }
  }

  function patternLayout(grid) {
    const s = step.stimulus;
    const limits = step.kind === "perg" ? [0.6,1] : (s.check_deg < 0.5 ? [0.2,0.3] : [0.8,1.2]);
    const config = {
      ...grid, kind: step.kind, checkDeg: value("checkDeg"), checkRange: limits,
      fieldDeg: s.field_deg, reversalRps: value("reversalRps")
    };
    let note = "";
    try {
      plan = IscevPattern.plan(config);
    } catch (error) {
      // An inconvenient screen or an incomplete optional edit must never
      // prevent the operator from opening a preview or collecting a trace.
      note = error.message;
      config.checkDeg = s.check_deg;
      config.reversalRps = s.reversal_hz;
      try {
        plan = IscevPattern.plan(config);
        note += " 현재 단계의 기본값으로 표시 중입니다.";
      } catch {
        const side = Math.min(grid.widthPx, grid.heightPx);
        const rows = { 1:16, 0.25:60, 0.8:20 }[s.check_deg];
        const size = Math.max(1, Math.floor(side / rows)), span = size * rows;
        const centerX = Math.floor(grid.widthPx/2), centerY = Math.floor(grid.heightPx/2);
        plan = {rows, cols:rows, centerX, centerY, x:centerX-span/2, y:centerY-span/2,
                checkWidth:size, checkHeight:size, width:span, height:span};
        note += " 화면에 맞춘 도형 예시입니다. 실제 시야각은 목표와 다릅니다.";
      }
    }
    rate = config.reversalRps;
    const p = plan;
    const lines = [`${p.cols} × ${p.rows}칸 · 한 칸 ${p.checkWidth} × ${p.checkHeight} px · ${rate} rps`];
    if (p.fieldDeg != null) {
      lines.push(`한 칸 ${fixed(p.checkDegX,3)}° × ${fixed(p.checkDegY,3)}° · 자극장 ${fixed(p.fieldDegX)}° × ${fixed(p.fieldDegY)}°`);
      lines.push(`자극장 평균 ${fixed(p.fieldDeg)}° · 중앙 10칸 폭 ${fixed(p.checkMmX*10,1)} mm`);
    }
    el("geometry").textContent = lines.join("\n");
    el("timing").textContent = note;
  }

  function configure() {
    if (!step) return;
    const grid = physicalGrid(), s = step.stimulus;
    pixelSignature = [grid.widthPx, grid.heightPx, window.devicePixelRatio].join("/");
    canvas.width = grid.widthPx;
    canvas.height = grid.heightPx;
    plan = hex = null;
    el("timing").textContent = "";
    if (pattern) {
      patternLayout(grid);
    } else if (multifocal) {
      const fieldDeg = value("mf-field");
      hex = IscevMf.layout({
        count:s.hexagons, fieldDeg:fieldDeg >= 40 && fieldDeg <= 50 ? fieldDeg : s.field_deg,
        distanceMm:grid.distanceMm, width:grid.widthPx, height:grid.heightPx,
        mmPerPx:grid.widthMm/grid.widthPx, mmPerPxY:grid.heightMm/grid.heightPx
      });
      el("geometry").textContent = `${hex.count}개 육각형 · 목표 수평 시야 ${hex.fieldDeg}° · 중심에서 양쪽으로 ${hex.fieldDeg/2}°`;
      if (!hex.fits) el("timing").textContent = `화면에 맞춰 ${fixed(hex.scale*100,1)}%로 축소한 예시입니다. 목표 각도를 표시할 수 있는 최대 거리는 약 ${Math.floor(hex.maxDistanceMm)} mm입니다.`;
      else if (fieldDeg !== hex.fieldDeg) el("timing").textContent = "40~50° 범위를 벗어나 기본값으로 표시합니다.";
    } else {
      rate = positive(value("flashRate"),s.rate_hz || 1);
      const degrees = [grid.widthMm,grid.heightMm].map(mm => 2*Math.atan(mm/(2*grid.distanceMm))*180/Math.PI);
      el("geometry").textContent = `전체 화면 모의 자극 · ${fixed(degrees[0])}° × ${fixed(degrees[1])}° · ${rate} Hz`;
      el("timing").textContent = step.kind === "vep_flash" ?
        `플래시 VEP 시야 목표 20° 이상. 화면에서 섬광의 시간과 강도를 보증할 수 없습니다.` :
        "평면 모니터로는 전시야 ERG용 간츠펠트 자극을 재현할 수 없습니다. 화면 동작 예시입니다.";
    }
    const fits = pattern ? plan.fieldDeg != null : multifocal && hex.fits;
    el("kind").textContent = fits ? "화면에 맞음 · 계산값" : "모의 화면";
    el("instructions").textContent = "이 창은 축소 미리보기입니다. 전체 화면에서 크기를 확인하세요. 스페이스바로 재생·정지하고 Esc로 돌아옵니다.";
    paint(0,0);
    playback(running);
  }

  function chooseStep(initial = false) {
    const proto = protocols[el("protocol").value];
    step = proto.steps.find(item => item.key === el("step").value);
    const s = step.stimulus;
    pattern = ["vep_pr","perg"].includes(step.kind);
    multifocal = step.kind === "mferg";
    el("edition").textContent = proto.standard;
    el("distanceMm").value = distances[currentGroup()];
    el("pattern-controls").hidden = el("meter").hidden = !pattern;
    el("mf-controls").hidden = !multifocal;
    el("flash-controls").hidden = pattern || multifocal;
    el("panels").hidden = false;
    el("problem").hidden = true;
    const param = (key, dflt) => initial ? positive(Number(qs.get(key)),dflt) : dflt;
    if (pattern) {
      const perg = step.kind === "perg";
      el("checkDeg").value = param("check_deg",s.check_deg);
      el("reversalRps").value = param("rate_hz",s.reversal_hz);
      const c = Math.min(1,param("contrast",s.contrast));
      el("high").value = Math.round(127.5*(1+c));
      el("low").value = Math.round(127.5*(1-c));
      const range = perg ? "0.6~1.0°" : s.check_deg === 1 ? "0.8~1.2°" : "0.2~0.3°";
      el("limits").textContent = `한 칸 ${range} · ${perg ? "3~5" : "1.8~2.2"} rps · 목표 시야 ${s.field_deg}° (±3°)`;
      el("requirements").textContent = (perg ? "PERG · 흰 칸 80 초과, 평균 40 초과" :
        "VEP · 흰 칸 80 이상, 평균 40~60, 중앙과 외곽 휘도 차이 30% 미만") + " · 대비 80% 이상";
    } else if (multifocal) {
      el("mf-field").value = s.field_deg;
    } else {
      el("flashRate").value = param("rate_hz",s.rate_hz || (step.kind === "vep_flash" ? 1 : 2));
    }
    clearReadings();
    running = pattern;
    configure();
    el("toggle").disabled = el("fs").disabled = false;
  }

  function chooseProtocol(key, requestedStep, initial = false) {
    if (!Object.hasOwn(protocols,key)) throw new Error("검사 프로토콜을 다시 선택하세요.");
    el("protocol").value = key;
    const steps = protocols[key].steps;
    el("step").replaceChildren(...steps.map(s => new Option(s.label,s.key)));
    if (requestedStep) {
      el("step").value = requestedStep;
      if (!el("step").value) throw new Error("선택한 검사에 해당 단계가 없습니다. 자극 단계를 선택하세요.");
    }
    chooseStep(initial);
  }

  function changedDisplay() {
    if (!step) return;
    const g = physicalGrid();
    if ([g.widthPx,g.heightPx,window.devicePixelRatio].join("/") !== pixelSignature) {
      clearReadings();
      configure();
    }
  }

  el("back").onclick = () => history.length > 1 ? history.back() : location.assign("/");
  el("protocol").onchange = () => chooseProtocol(el("protocol").value);
  el("step").onchange = () => chooseStep();
  el("reset").onclick = () => {
    el("surround").value = 186;
    chooseStep();
  };
  el("toggle").onclick = () => playback(!running);
  el("fs").onclick = async () => {
    try { await stage.requestFullscreen(); }
    catch { el("timing").textContent = "전체 화면이 허용되지 않아 축소 화면으로 표시합니다."; }
  };
  for (const id of ["display","distanceMm","widthMm","heightMm","checkDeg","reversalRps",
                    "high","low","surround","mf-field","flashRate"]) {
    el(id).oninput = () => {
      if (!step) return;
      if (id === "distanceMm" && value(id) > 0) distances[currentGroup()] = value(id);
      clearReadings();
      configure();
    };
  }
  for (const id of meters) el(id).oninput = photometry;
  document.addEventListener("fullscreenchange", () => {
    changedDisplay();
    requestAnimationFrame(changedDisplay);
  });
  window.addEventListener("resize",changedDisplay);
  window.addEventListener("focus",changedDisplay);
  document.addEventListener("keydown", event => {
    if (!step || !stage.getClientRects().length || event.repeat || event.altKey || event.ctrlKey || event.metaKey ||
        (!fullscreen() && event.target.closest("select,input,button,summary"))) return;
    if (event.code === "Space") { event.preventDefault(); playback(!running); }
    if (event.key.toLowerCase() === "p") chooseProtocol("VEP_pattern_reversal");
    if (event.key.toLowerCase() === "m") chooseProtocol("mfERG_61");
    if (event.key.toLowerCase() === "f") chooseProtocol("VEP_flash");
  });

  async function init() {
    protocols = window.previewProtocols || await api("/api/protocols/all");
    const entries = Object.entries(protocols);
    el("protocol").replaceChildren(...entries.map(([k,p]) => new Option(p.label,k)));
    el("protocol").disabled = el("step").disabled = false;
    const mode = qs.get("mode");
    const fallback = mode === "mfocal" ? (qs.get("hexagons")==="103" ? "mfERG_103" : "mfERG_61") :
      mode === "flicker" ? "ffERG_standard" : mode === "flash" ? "VEP_flash" : "VEP_pattern_reversal";
    const match = mode === "flicker" ? "LA3.0_30Hz" :
      (!qs.has("protocol") && fallback === "VEP_pattern_reversal" && Number(qs.get("check_deg")) === 0.25 ? "PR_0.25deg" : null);
    chooseProtocol(qs.get("protocol") || fallback,qs.get("step") || match,true);
  }
  init().catch(err => {
    el("problem").hidden = false;
    el("problem").textContent = err.message;
  });
})();
