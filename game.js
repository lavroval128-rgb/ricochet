"use strict";

const PLAYER_RADIUS = 6;
const MODES = {
  easy:   { title: "Лёгкий",  count: 5,  minSpeed: 185, maxSpeed: 235 },
  medium: { title: "Средний", count: 9,  minSpeed: 265, maxSpeed: 335 },
  hard:   { title: "Сложный", count: 14, minSpeed: 355, maxSpeed: 455 }
};
const EPS = 1e-8;
const recordKey = mode => "ricochet.best.tenths.v2." + mode;
const clamp = (v, low, high) => Math.max(low, Math.min(v, high));
const between = (low, high) => low + Math.random() * (high - low);
const byId = (id) => document.getElementById(id);

function timeText(tenths) {
  const minutes = String(Math.floor(tenths / 600)).padStart(2, "0");
  const seconds = String(Math.floor(tenths / 10) % 60).padStart(2, "0");
  return minutes + ":" + seconds + "," + (tenths % 10);
}

function savedBest(key) {
  try {
    const value = Number(localStorage.getItem(key));
    return Number.isSafeInteger(value) && value >= 0 ? value : 0;
  } catch {
    return 0;
  }
}

// Движение курсора и шара проверяется на всём отрезке между событиями.
function contactFraction(x, y, dx, dy, radius) {
  const gap = x*x + y*y - radius*radius;
  if (gap <= 0) return 0;
  const length = dx*dx + dy*dy;
  const approach = -(x*dx + y*dy);
  if (!length || approach <= 0) return null;
  const disc = approach*approach - length*gap;
  if (disc < 0) return null;
  const hit = gap / (approach + Math.sqrt(disc));
  return hit <= 1 ? hit : null;
}

function timeToWall(position, speed, low, high) {
  if (!speed) return Infinity;
  return Math.max(0, ((speed > 0 ? high : low) - position) / speed);
}

class Ball {
  constructor(x, y, vx, vy, r) {
    Object.assign(this, { x, y, vx, vy, r });
  }
  nextEvent(w, h) {
    return Math.min(timeToWall(this.x, this.vx, this.r, w - this.r),
                    timeToWall(this.y, this.vy, this.r, h - this.r));
  }
  move(dt, w, h) {
    this.x = clamp(this.x + this.vx*dt, this.r, w - this.r);
    this.y = clamp(this.y + this.vy*dt, this.r, h - this.r);
    if ((this.vx < 0 && this.x <= this.r + EPS) || (this.vx > 0 && this.x >= w - this.r - EPS)) this.vx *= -1;
    if ((this.vy < 0 && this.y <= this.r + EPS) || (this.vy > 0 && this.y >= h - this.r - EPS)) this.vy *= -1;
  }
}

class Round {
  constructor(w, h, x, y, mode = "medium") {
    Object.assign(this, { w, h, x, y, mode, elapsed: 0, balls: [] });
    for (let i = 0; i < MODES[mode].count; i++) this.addBall();
  }
  addBall() {
    const preset = MODES[this.mode];
    const speed = between(preset.minSpeed, preset.maxSpeed);
    const r = Math.floor(between(10, 18));
    const right = this.w - r, bottom = this.h - r;
    const options = [];
    for (let i = 0; i < 3; i++) {
      options.push([r, between(r, bottom)], [right, between(r, bottom)],
                   [between(r, right), r], [between(r, right), bottom]);
    }
    for (let i = options.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [options[i], options[j]] = [options[j], options[i]];
    }
    options.push([r, r], [right, r], [r, bottom], [right, bottom]);
    const safeDistance = speed * 0.7 + r + PLAYER_RADIUS;
    let bestPoint, bestDistance = -1, bestSpacing = -1;
    for (const point of options) {
      const [x, y] = point;
      const distance = Math.min(safeDistance, Math.hypot(this.x-x, this.y-y));
      const spacing = Math.min(65, ...this.balls.map(b => Math.hypot(b.x-x, b.y-y)));
      if (distance > bestDistance || (distance === bestDistance && spacing > bestSpacing)) {
        bestPoint = point;
        bestDistance = distance; bestSpacing = spacing;
      }
    }
    const [x, y] = bestPoint;
    let tx, ty;
    if (this.balls.length % 3 === 2) {
      tx = between(r + 25, right - 25); ty = between(r + 25, bottom - 25);
    } else {
      tx = clamp(this.x + between(-115, 115), r + 25, right - 25);
      ty = clamp(this.y + between(-75, 75), r + 25, bottom - 25);
    }
    const angle = Math.atan2(ty-y, tx-x);
    this.balls.push(new Ball(x, y, speed*Math.cos(angle), speed*Math.sin(angle), r));
  }
  advance(seconds, targetX, targetY) {
    targetX = clamp(targetX, PLAYER_RADIUS, this.w - PLAYER_RADIUS);
    targetY = clamp(targetY, PLAYER_RADIUS, this.h - PLAYER_RADIUS);
    let remaining = seconds;
    while (true) {
      const step = Math.min(remaining, ...this.balls.map(b => b.nextEvent(this.w, this.h)));
      const share = remaining ? step / remaining : 1;
      const dx = (targetX - this.x) * share, dy = (targetY - this.y) * share;
      let firstHit = null;
      for (const b of this.balls) {
        const hit = contactFraction(this.x-b.x, this.y-b.y, dx-b.vx*step, dy-b.vy*step, PLAYER_RADIUS+b.r);
        if (hit !== null && (firstHit === null || hit < firstHit)) firstHit = hit;
      }
      const fraction = firstHit === null ? 1 : firstHit;
      for (const b of this.balls) b.move(step*fraction, this.w, this.h);
      this.x += dx*fraction;
      this.y += dy*fraction;
      this.elapsed += step*fraction;
      if (firstHit !== null) return true;
      remaining -= step;
      if (remaining <= 0) return false;
    }
  }
}

const arena = byId("arena"), field = byId("field"), ctx = field.getContext("2d");
const card = byId("card"), action = byId("action"), notice = byId("notice");
const coarse = matchMedia("(pointer: coarse)");
const view = { width: 0, height: 0, scale: 1, left: 0, top: 0, w: 852, h: 462, dpr: 1 };
const bests = { easy: 0, medium: 0, hard: 0 };
const legacyBest = savedBest("ricochet.best.tenths.v1");
let state = "menu", run = null, selectedMode = "medium", lastTick = 0, frameId = 0;
let trail = [], pointer = null, touchDrag = null, lastButtonKind = "", shownScore = -1;
const score = () => run ? Math.floor(run.elapsed * 10 + EPS) : 0;

function remember(mode, time) {
  const key = recordKey(mode);
  const stored = savedBest(key);
  const prior = Math.max(bests[mode], stored);
  bests[mode] = Math.max(time, prior);
  if (bests[mode] > stored) {
    try { localStorage.setItem(key, String(bests[mode])); } catch { /* Рекорд остаётся в этой вкладке. */ }
  }
  if (mode === selectedMode) byId("best").textContent = timeText(bests[mode]);
  return time > prior;
}

function hud() {
  const t = score();
  if (t === shownScore) return;
  shownScore = t;
  byId("clock").textContent = timeText(t);
}

function measure() {
  const rect = arena.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  const changed = Math.abs(rect.width - view.width) > 1 || Math.abs(rect.height - view.height) > 1;
  view.width = rect.width;
  view.height = rect.height;
  view.dpr = Math.min(window.devicePixelRatio || 1, 3);
  field.width = Math.round(rect.width * view.dpr);
  field.height = Math.round(rect.height * view.dpr);
  const factor = Math.sqrt(rect.width * rect.height / (852 * 462));
  view.w = run ? run.w : rect.width / factor;
  view.h = run ? run.h : rect.height / factor;
  view.scale = Math.min(rect.width / view.w, rect.height / view.h);
  view.left = (rect.width - view.w*view.scale) / 2;
  view.top = (rect.height - view.h*view.scale) / 2;
  if (changed && state === "play") pause("Размер поля изменился");
  draw();
}

function position(e) {
  const rect = arena.getBoundingClientRect();
  return { x: (e.clientX-rect.left-view.left) / view.scale, y: (e.clientY-rect.top-view.top) / view.scale };
}
const inField = p => p && p.x >= 0 && p.y >= 0 && p.x <= view.w && p.y <= view.h;
const nearPlayer = p => inField(p) && Math.hypot(p.x-run.x, p.y-run.y) <= 19;

function circle(c, x, y, r, color, outline = false, width = 1) {
  c.beginPath();
  c.arc(x, y, r, 0, Math.PI*2);
  if (outline) {
    c.lineWidth = width; c.strokeStyle = color; c.stroke();
  } else {
    c.fillStyle = color; c.fill();
  }
}

function drawBall(x, y, r, vx, vy) {
  const length = r * 1.35 / Math.hypot(vx, vy);
  ctx.beginPath();
  ctx.moveTo(clamp(x-vx*length, r/2, view.w-r/2), clamp(y-vy*length, r/2, view.h-r/2));
  ctx.lineTo(x, y);
  ctx.lineWidth = r; ctx.lineCap = "round"; ctx.strokeStyle = "#654242"; ctx.stroke();
  circle(ctx, x, y, r, "#ff8b79");
  circle(ctx, x-r*.28, y-r*.3, r*.22, "#ffcfb3");
}

function draw() {
  const v = view;
  ctx.setTransform(v.dpr, 0, 0, v.dpr, 0, 0);
  ctx.clearRect(0, 0, v.width, v.height);
  if (v.left > 1 || v.top > 1) {
    ctx.fillStyle = "#10171d";
    ctx.fillRect(0, 0, v.left, v.height); ctx.fillRect(v.width-v.left, 0, v.left, v.height);
    ctx.fillRect(0, 0, v.width, v.top); ctx.fillRect(0, v.height-v.top, v.width, v.top);
  }
  ctx.translate(v.left, v.top); ctx.scale(v.scale, v.scale);
  ctx.save();
  ctx.beginPath(); ctx.rect(0, 0, v.w, v.h); ctx.clip();
  if (!run) {
    for (const [x, y, r, vx, vy] of [[.11,.24,13,1,-.66],[.88,.16,15,-1,.6],[.86,.85,12,-1,-.7],[.14,.80,10,1,.6]]) {
      drawBall(x*v.w, y*v.h, r, vx, vy);
    }
  } else {
    const colors = ["#284039","#315346","#3e6956","#548a6c","#75af8b"];
    trail.forEach((p, i) => circle(ctx, p.x, p.y, 1.3+i*.65, colors[i]));
    for (const b of run.balls) {
      drawBall(b.x, b.y, b.r, b.vx, b.vy);
    }
    circle(ctx, run.x, run.y, 10, "#508e74", true);
    circle(ctx, run.x, run.y, PLAYER_RADIUS, "#d4ffe5");
    if (state === "paused") circle(ctx, run.x, run.y, 17, "#8ff1c0", true, 2);
    if (state === "over") circle(ctx, run.x, run.y, 19, "#ff9b89", true, 1.5);
  }
  ctx.restore();
}

function drawArt(lost) {
  const c = byId("art").getContext("2d");
  c.setTransform(2, 0, 0, 2, 0, 0); c.clearRect(0, 0, 165, 138);
  if (lost) {
    for (const [r, color] of [[56,"#39464a"], [41,"#61484a"], [28,"#955a50"]]) circle(c, 86, 69, r, color, true, 1.5);
    circle(c, 86, 69, 15, "#ff8b79"); circle(c, 82, 64, 3.5, "#ffd2b3");
    return;
  }
  c.beginPath(); c.moveTo(2, 108); c.bezierCurveTo(96, 116, 35, 29, 146, 31);
  c.strokeStyle = "#518675"; c.lineWidth = 2; c.setLineDash([4, 5]); c.stroke(); c.setLineDash([]);
  c.beginPath(); c.moveTo(98, 97); c.lineTo(85, 82);
  c.strokeStyle = "#744f49"; c.lineWidth = 14; c.lineCap = "round"; c.stroke();
  circle(c, 83, 80, 18, "#ff8b79"); circle(c, 78, 74, 4, "#ffd2b3");
  circle(c, 146, 31, 16, "#4a796a", true, 1.5); circle(c, 146, 31, 7, "#b8ffd6");
}

function drawLogo() {
  const logo = byId("logo"), c = logo.getContext("2d");
  c.strokeStyle = "#8ff1c0"; c.lineWidth = 5; c.lineJoin = "round"; c.lineCap = "round";
  c.beginPath(); c.moveTo(12, 55); c.lineTo(33, 28); c.lineTo(45, 44); c.lineTo(60, 25); c.stroke();
  circle(c, 60, 25, 6, "#8ff1c0");
  document.querySelector('link[rel="icon"]').href = logo.toDataURL();
}

function banner(title, text, bottom = false) {
  byId("notice-title").textContent = title;
  byId("notice-text").textContent = text;
  notice.classList.toggle("bottom", bottom);
  notice.hidden = false;
}
function chooseMode(mode) {
  selectedMode = mode;
  byId("mode-name").textContent = MODES[mode].title;
  remember(mode, 0);
}
function openMenu() {
  state = "menu"; run = null; shownScore = -1;
  byId("intro").hidden = false; byId("outcome").hidden = true;
  byId("mode-picker").hidden = false; byId("change-mode").hidden = true;
  byId("legacy-best").hidden = !legacyBest;
  byId("action-text").textContent = "Начать игру";
  card.classList.remove("lost"); card.hidden = false; notice.hidden = true;
  arena.style.cursor = "";
  drawArt(false); measure(); hud();
}
function play() {
  state = "play";
  lastTick = performance.now();
  arena.classList.add("playing");
  arena.style.cursor = "";
  card.hidden = notice.hidden = true;
  if (!frameId) frameId = requestAnimationFrame(frame);
}
function startAt(p) {
  const x = clamp(p.x, PLAYER_RADIUS, view.w - PLAYER_RADIUS);
  const y = clamp(p.y, PLAYER_RADIUS, view.h - PLAYER_RADIUS);
  run = new Round(view.w, view.h, x, y, selectedMode);
  trail = Array.from({length:5}, () => ({x, y}));
  shownScore = -1;
  hud(); play(); draw();
}
function pause(title = "Пауза") {
  if (state !== "play") return;
  const touch = !!touchDrag || coarse.matches;
  state = "paused"; touchDrag = null;
  arena.classList.remove("playing");
  banner(title, touch ? "Коснись поля и веди пальцем." : "Нажми на свою точку, чтобы продолжить.", run.y < run.h/2);
  draw();
}
function finish() {
  state = "over"; touchDrag = null;
  arena.classList.remove("playing");
  const isRecord = remember(run.mode, score());
  byId("result").textContent = timeText(score());
  byId("record-note").textContent = (isRecord ? "Новый рекорд!  ·  " : "") + MODES[run.mode].title + " режим";
  byId("record-note").classList.toggle("record", isRecord);
  byId("intro").hidden = true; byId("outcome").hidden = false;
  byId("mode-picker").hidden = true; byId("change-mode").hidden = false;
  byId("legacy-best").hidden = true;
  byId("action-text").textContent = "Ещё раз";
  card.classList.add("lost"); card.hidden = false; notice.hidden = true;
  drawArt(true); hud(); draw();
}
function sync(x, y) {
  const now = performance.now(), gap = (now-lastTick)/1000;
  lastTick = now;
  if (document.hidden) return pause("Вкладка на паузе");
  // Редкие кадры допустимы. Время глубокого сна вкладки в результат не входит.
  const dt = gap > 3 ? 0 : gap;
  if (run.advance(dt, x, y)) finish();
}
function frame() {
  frameId = 0;
  if (state !== "play") return;
  sync(run.x, run.y);
  if (state === "play") {
    trail.shift(); trail.push({x:run.x, y:run.y});
    draw(); hud(); frameId = requestAnimationFrame(frame);
  }
}

for (const input of byId("mode-picker").querySelectorAll("input")) {
  input.nextElementSibling.querySelector("small").textContent = MODES[input.value].count + " шариков";
  input.addEventListener("change", () => { if (state === "menu" && input.checked) chooseMode(input.value); });
}
byId("change-mode").addEventListener("click", () => {
  if (state !== "over") return;
  openMenu();
  byId("mode-picker").querySelector("input:checked").focus({preventScroll: true});
});
action.addEventListener("pointerdown", e => { lastButtonKind = e.pointerType; });
action.addEventListener("click", e => {
  if (state !== "menu" && state !== "over") return;
  const kind = e.pointerType || lastButtonKind;
  const touch = kind === "touch" || kind === "pen" || (e.detail === 0 && coarse.matches);
  run = null;
  measure();
  if (touch) {
    state = "ready"; card.hidden = true; shownScore = -1; hud();
    banner("Готов?", "Коснись поля и веди пальцем.");
    draw();
  } else {
    const p = e.detail ? position(e) : pointer;
    startAt(inField(p) ? p : {x:view.w/2, y:view.h/2});
  }
});
arena.addEventListener("pointerdown", e => {
  if (card.contains(e.target) || !e.isPrimary || touchDrag) return;
  const p = position(e);
  if (!inField(p)) return;
  if (e.pointerType !== "mouse" && (state === "ready" || state === "paused")) {
    e.preventDefault();
    if (state === "ready") startAt({x:p.x, y:p.y-32/view.scale});
    else play();
    touchDrag = { id:e.pointerId, x:p.x, y:p.y, playerX:run.x, playerY:run.y };
    arena.setPointerCapture(e.pointerId);
  } else if (state === "ready") {
    startAt(p);
  } else if (state === "paused" && nearPlayer(p)) {
    play(); sync(p.x, p.y); draw();
  }
});
arena.addEventListener("pointermove", e => {
  if (!e.isPrimary) return;
  const p = position(e);
  if (e.pointerType === "mouse") pointer = p;
  if (state !== "play") {
    if (state === "paused" && e.pointerType === "mouse") arena.style.cursor = nearPlayer(p) ? "pointer" : "";
    return;
  }
  if (touchDrag && e.pointerId === touchDrag.id) {
    sync(touchDrag.playerX+p.x-touchDrag.x, touchDrag.playerY+p.y-touchDrag.y);
  } else if (e.pointerType === "mouse" && !touchDrag) {
    sync(p.x, p.y);
    if (!inField(p)) pause("Курсор за полем");
  }
});
arena.addEventListener("pointerleave", e => {
  if (e.pointerType !== "mouse" || touchDrag) return;
  const p = position(e);
  // Удаление кнопки из-под мыши тоже может вызвать pointerleave внутри поля.
  if (p.x > 1 && p.y > 1 && p.x < view.w-1 && p.y < view.h-1) return;
  pointer = null;
  pause("Курсор за полем");
});
function releaseTouch(e) {
  if (touchDrag && touchDrag.id === e.pointerId) pause();
}
for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) arena.addEventListener(name, releaseTouch);
document.addEventListener("keydown", e => {
  if ((e.code !== "Space" && e.key !== " ") || (state !== "play" && state !== "paused")) return;
  e.preventDefault();
  if (e.repeat) return;
  if (state === "play") pause();
  else if (nearPlayer(pointer)) { play(); sync(pointer.x, pointer.y); }
});
document.addEventListener("visibilitychange", () => { if (document.hidden) pause("Вкладка на паузе"); });
window.addEventListener("pagehide", () => { if (run) remember(run.mode, score()); });
window.addEventListener("storage", e => {
  const mode = Object.keys(MODES).find(name => e.key === recordKey(name));
  const incoming = Number(e.newValue);
  if (mode && e.newValue !== null && Number.isSafeInteger(incoming) && incoming >= 0) remember(mode, incoming);
});
new ResizeObserver(measure).observe(arena);
if (legacyBest) byId("legacy-best").textContent = "Рекорд до обновления  " + timeText(legacyBest);
drawLogo();
const initialMode = byId("mode-picker").querySelector("input:checked");
chooseMode(initialMode.value);
openMenu();
