// Rift map on the Overview page: a short animated example of one suggestion per role.
// Our team is blue, drawn as T J M A S. Red dots are enemies.
// Grey dashed = the current habit, gold = the suggested route.
// classifier.js calls RiftMap.setRole(role) after each load so the player's role is marked.

(function () {

var IMG_W = 604;
var IMG_H = 603;
var MAP_INNER = { left: 27, top: 26, right: 579, bottom: 579 };
var MAP_BOUNDS = { minX: -120, minY: -120, maxX: 14870, maxY: 14980 };

var MOVE_SPEED = 0.35;   // game units per game ms (about champion walk speed)
var PLAY_SPEED = 4;      // game ms per real ms

var ROLE_ORDER = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"];
var LETTER = { TOP: "T", JUNGLE: "J", MIDDLE: "M", BOTTOM: "A", UTILITY: "S" };
var ROLE_NAME = { TOP: "Top", JUNGLE: "Jungle", MIDDLE: "Mid", BOTTOM: "ADC", UTILITY: "Support" };

var BLUE = "#2c6fbb";
var RED = "#d63a32";
var GOLD = "#f2c14e";
var GREY = "#d8d8d8";

// Spots on Summoner's Rift in game coordinates (blue side is bottom left).
var SPOT = {
  TOP_LANE: [1500, 12000],
  MID_LANE: [6700, 6800],
  BOT_ADC: [11200, 1300],
  BOT_SUP: [11000, 1750],
  BLUE_BUFF: [3800, 7900],
  RED_BUFF: [7800, 4000],
  KRUGS: [8400, 2700],
  DRAGON: [9866, 4414],
  RIVER_BOT: [9300, 5300],
  ENEMY_TOP: [3700, 13700],
  ENEMY_MID: [7900, 7900],
  ENEMY_ADC: [12700, 1500],
  ENEMY_SUP: [12900, 1950],
  ENEMY_JG: [10800, 9800]
};

// ------------------------------------------------------------
//  Route builder
//  steps: [x, y] walks there, {wait: ms} stands still,
//  {tp: [x, y], channel: ms} teleports, {mark: "name"} records the time.
// ------------------------------------------------------------

function route(start, steps) {
  var keys = [{ t: 0, x: start[0], y: start[1] }];
  var marks = {};
  for (var i = 0; i < steps.length; i++) {
    var step = steps[i];
    var last = keys[keys.length - 1];
    if (step.mark !== undefined) {
      marks[step.mark] = last.t;
    } else if (step.wait !== undefined) {
      keys.push({ t: last.t + step.wait, x: last.x, y: last.y });
    } else if (step.tp !== undefined) {
      keys.push({ t: last.t + step.channel, x: last.x, y: last.y });
      keys.push({ t: last.t + step.channel + 1, x: step.tp[0], y: step.tp[1], jump: true });
    } else {
      var dx = step[0] - last.x;
      var dy = step[1] - last.y;
      var distance = Math.sqrt(dx * dx + dy * dy);
      keys.push({ t: last.t + distance / MOVE_SPEED, x: step[0], y: step[1] });
    }
  }
  return { keys: keys, marks: marks };
}

function hold(point) {
  return route(point, []);
}

function positionAt(keys, t) {
  var first = keys[0];
  var last = keys[keys.length - 1];
  if (t <= first.t) { return { x: first.x, y: first.y }; }
  if (t >= last.t) { return { x: last.x, y: last.y }; }
  for (var i = 1; i < keys.length; i++) {
    if (keys[i].t >= t) {
      var before = keys[i - 1];
      var after = keys[i];
      var span = after.t - before.t;
      var fraction = 0;
      if (span > 0) { fraction = (t - before.t) / span; }
      return { x: before.x + (after.x - before.x) * fraction, y: before.y + (after.y - before.y) * fraction };
    }
  }
  return { x: last.x, y: last.y };
}

// ------------------------------------------------------------
//  Scenarios: one per role
//  focus.before / focus.after: the role's route without and with the suggestion.
//  team: the other four roles (same in both). enemies: red dots.
//  events: markers that appear at time t; side is "before", "after" or "both".
// ------------------------------------------------------------

function buildScenarios() {
  var list = [];

  // TOP: teleport into the dragon fight instead of staying top.
  (function () {
    var after = route(SPOT.TOP_LANE, [[2000, 12600], { wait: 5000 }, { mark: "tp" }, { tp: [9000, 5300], channel: 4000 }, [9500, 4800]]);
    var enemyTop = route(SPOT.ENEMY_TOP, [{ wait: 9000 }, { tp: [11200, 5600], channel: 4000 }, [10500, 5000]]);
    list.push({
      role: "TOP",
      title: "Teleport into dragon fights",
      habit: "Stays top farming while the team fights for dragon 4v5.",
      fix: "Shove the wave, then teleport to the river ward so the fight is 5v5.",
      duration: 34000,
      focus: { before: hold(SPOT.TOP_LANE), after: after },
      team: {
        JUNGLE: route([6500, 4500], [[9300, 4900]]),
        MIDDLE: route(SPOT.MID_LANE, [[8700, 5700]]),
        BOTTOM: route(SPOT.BOT_ADC, [[10300, 3300], [9900, 3900]]),
        UTILITY: route(SPOT.BOT_SUP, [[10000, 3400], [9500, 4100]])
      },
      enemies: [
        { keys: enemyTop.keys },
        { keys: route(SPOT.ENEMY_MID, [[10700, 5600]]).keys },
        { keys: route([12000, 6500], [[10900, 5000]]).keys },
        { keys: route(SPOT.ENEMY_ADC, [[11700, 3600], [10700, 4300]]).keys, dies: 27000 },
        { keys: route(SPOT.ENEMY_SUP, [[11800, 4000], [10900, 4500]]).keys }
      ],
      events: [
        { t: 0, side: "both", kind: "ward", x: 9000, y: 5300, label: "" },
        { t: after.marks.tp, side: "after", kind: "tp", x: 2000, y: 12600, label: "TP" },
        { t: 27000, side: "after", kind: "dragon", x: SPOT.DRAGON[0], y: SPOT.DRAGON[1], label: "Dragon taken 5v5" },
        { t: 27000, side: "before", kind: "fail", x: SPOT.DRAGON[0], y: SPOT.DRAGON[1], label: "Dragon lost 4v5" }
      ]
    });
  })();

  // JUNGLE: path toward the lane that can follow up.
  (function () {
    var before = route(SPOT.RED_BUFF, [{ wait: 2000 }, [5200, 6400], [3000, 9500], [2400, 12400], [3000, 13100], { mark: "gank" }, { wait: 3000 }, [2200, 11800]]);
    var after = route(SPOT.RED_BUFF, [{ wait: 2000 }, SPOT.KRUGS, { wait: 3000 }, [10300, 2000], [12000, 1600], { mark: "gank" }, { wait: 2000 }, SPOT.DRAGON, { wait: 3000 }, { mark: "dragon" }]);
    list.push({
      role: "JUNGLE",
      title: "Gank the lane that can follow up",
      habit: "Walks across the map to gank a top laner sitting under tower.",
      fix: "Finish the bot-side camps and gank the pushed bot lane, then take dragon.",
      duration: Math.max(before.keys[before.keys.length - 1].t, after.marks.dragon) + 3000,
      focus: { before: before, after: after },
      team: {
        TOP: hold(SPOT.TOP_LANE),
        MIDDLE: hold(SPOT.MID_LANE),
        BOTTOM: route(SPOT.BOT_ADC, [[11700, 1400]]),
        UTILITY: route(SPOT.BOT_SUP, [[11600, 1800]])
      },
      enemies: [
        { keys: hold([3800, 13700]).keys },
        { keys: hold(SPOT.ENEMY_MID).keys },
        { keys: hold(SPOT.ENEMY_JG).keys },
        { keys: hold(SPOT.ENEMY_ADC).keys, dies: after.marks.gank },
        { keys: hold(SPOT.ENEMY_SUP).keys }
      ],
      events: [
        { t: before.marks.gank, side: "before", kind: "fail", x: 3000, y: 13100, label: "Gank fails" },
        { t: after.marks.gank, side: "after", kind: "kill", x: SPOT.ENEMY_ADC[0], y: SPOT.ENEMY_ADC[1], label: "Kill bot" },
        { t: after.marks.dragon, side: "after", kind: "dragon", x: SPOT.DRAGON[0], y: SPOT.DRAGON[1], label: "Dragon" }
      ]
    });
  })();

  // MIDDLE: roam bot after shoving.
  (function () {
    var after = route(SPOT.MID_LANE, [[7200, 7200], { wait: 5000 }, { mark: "shove" }, [8400, 6200], [9900, 4600], [11300, 2700], [12300, 1800], { mark: "kill" }, { wait: 2500 }, [11300, 2700], [9900, 4600], [8400, 6200], [7000, 7000]]);
    list.push({
      role: "MIDDLE",
      title: "Roam bot after you shove",
      habit: "Stays mid the whole time; bot lane stays an even 2v2.",
      fix: "Shove the wave, walk the river and turn bot into a 3v2, then go back to mid.",
      duration: after.keys[after.keys.length - 1].t + 2000,
      focus: { before: hold(SPOT.MID_LANE), after: after },
      team: {
        TOP: hold(SPOT.TOP_LANE),
        JUNGLE: hold([7000, 5400]),
        BOTTOM: route(SPOT.BOT_ADC, [{ wait: 22000 }, [11800, 1400]]),
        UTILITY: route(SPOT.BOT_SUP, [{ wait: 22000 }, [11700, 1800]])
      },
      enemies: [
        { keys: hold(SPOT.ENEMY_TOP).keys },
        { keys: route(SPOT.ENEMY_MID, [{ wait: after.marks.shove }, [8700, 8700]]).keys },
        { keys: hold(SPOT.ENEMY_JG).keys },
        { keys: hold(SPOT.ENEMY_ADC).keys, dies: after.marks.kill },
        { keys: hold(SPOT.ENEMY_SUP).keys }
      ],
      events: [
        { t: after.marks.shove, side: "after", kind: "note", x: 7400, y: 7400, label: "Wave shoved" },
        { t: after.marks.kill, side: "after", kind: "kill", x: SPOT.ENEMY_ADC[0], y: SPOT.ENEMY_ADC[1], label: "Kill bot" }
      ]
    });
  })();

  // BOTTOM (ADC): group for dragon instead of farming alone.
  (function () {
    var after = route(SPOT.BOT_ADC, [[12300, 1500], { wait: 4000 }, { mark: "crash" }, [11000, 2800], [10200, 3700]]);
    list.push({
      role: "BOTTOM",
      title: "Crash the wave and group for dragon",
      habit: "Keeps farming bot while the team fights for dragon without you.",
      fix: "Crash the wave into their tower, then walk up with the team before the fight.",
      duration: 32000,
      focus: { before: route(SPOT.BOT_ADC, [[12300, 1500]]), after: after },
      team: {
        TOP: hold(SPOT.TOP_LANE),
        JUNGLE: route([6500, 4500], [[9300, 4900]]),
        MIDDLE: route(SPOT.MID_LANE, [[8700, 5700]]),
        UTILITY: route(SPOT.BOT_SUP, [[10000, 3400], [9600, 4100]])
      },
      enemies: [
        { keys: hold(SPOT.ENEMY_TOP).keys },
        { keys: route(SPOT.ENEMY_MID, [[10700, 5600]]).keys },
        { keys: route([12000, 6500], [[10900, 5000]]).keys },
        { keys: route([13600, 3500], [[11600, 4300]]).keys, dies: 25000 },
        { keys: route([13600, 3900], [[11000, 4700]]).keys }
      ],
      events: [
        { t: after.marks.crash, side: "after", kind: "note", x: 12500, y: 1700, label: "Wave crashed" },
        { t: 25000, side: "after", kind: "dragon", x: SPOT.DRAGON[0], y: SPOT.DRAGON[1], label: "Dragon taken" },
        { t: 25000, side: "before", kind: "fail", x: SPOT.DRAGON[0], y: SPOT.DRAGON[1], label: "Fight lost 4v5" }
      ]
    });
  })();

  // UTILITY (Support): ward river, then roam mid.
  (function () {
    var after = route(SPOT.BOT_SUP, [{ wait: 2000 }, [10300, 3600], SPOT.RIVER_BOT, { mark: "ward" }, { wait: 1000 }, [8400, 6600], [7500, 7300], { mark: "kill" }, { wait: 2500 }, SPOT.RIVER_BOT, [10500, 3300], [11000, 1900]]);
    list.push({
      role: "UTILITY",
      title: "Ward the river, then roam mid",
      habit: "Stays bot next to the ADC with no river vision.",
      fix: "On a reset or a frozen wave, ward the river on the way and help mid get a kill.",
      duration: after.keys[after.keys.length - 1].t + 2000,
      focus: { before: hold(SPOT.BOT_SUP), after: after },
      team: {
        TOP: hold(SPOT.TOP_LANE),
        JUNGLE: hold(SPOT.BLUE_BUFF),
        MIDDLE: route(SPOT.MID_LANE, [{ wait: after.marks.ward }, [7200, 7300]]),
        BOTTOM: hold(SPOT.BOT_ADC)
      },
      enemies: [
        { keys: hold(SPOT.ENEMY_TOP).keys },
        { keys: route(SPOT.ENEMY_MID, [{ wait: after.marks.ward }, [7700, 7600]]).keys, dies: after.marks.kill },
        { keys: hold(SPOT.ENEMY_JG).keys },
        { keys: hold(SPOT.ENEMY_ADC).keys },
        { keys: hold(SPOT.ENEMY_SUP).keys }
      ],
      events: [
        { t: after.marks.ward, side: "after", kind: "ward", x: SPOT.RIVER_BOT[0], y: SPOT.RIVER_BOT[1], label: "Ward" },
        { t: after.marks.kill, side: "after", kind: "kill", x: 7700, y: 7600, label: "Kill mid" }
      ]
    });
  })();

  return list;
}

// ------------------------------------------------------------
//  State
// ------------------------------------------------------------

var scenarios = buildScenarios();
var current = null;       // scenario being shown
var yourRole = null;      // role picked in the Overview "Role" select (null for All roles)
var timeMs = 0;
var playing = true;
var mode = "both";        // "both", "before", "after"
var lastFrame = null;

var canvas = null;
var ctx = null;
var mapImage = new Image();

function scenarioFor(role) {
  for (var i = 0; i < scenarios.length; i++) {
    if (scenarios[i].role === role) { return scenarios[i]; }
  }
  return null;
}

function toImage(x, y) {
  var fx = (x - MAP_BOUNDS.minX) / (MAP_BOUNDS.maxX - MAP_BOUNDS.minX);
  var fy = (y - MAP_BOUNDS.minY) / (MAP_BOUNDS.maxY - MAP_BOUNDS.minY);
  return {
    x: MAP_INNER.left + fx * (MAP_INNER.right - MAP_INNER.left),
    y: MAP_INNER.bottom - fy * (MAP_INNER.bottom - MAP_INNER.top)
  };
}

function showSide(side) {
  if (side === "both") { return true; }
  if (mode === "both") { return true; }
  return side === mode;
}

// ------------------------------------------------------------
//  Drawing (in image pixels, 604 x 603)
// ------------------------------------------------------------

function drawRoute(keys, upTo, style) {
  // full planned route, faint
  for (var pass = 0; pass < 2; pass++) {
    ctx.save();
    if (style === "before") {
      ctx.setLineDash([5, 4]);
      ctx.strokeStyle = GREY;
      ctx.lineWidth = 2;
      ctx.globalAlpha = pass === 0 ? 0.35 : 0.9;
    } else {
      ctx.strokeStyle = GOLD;
      ctx.lineWidth = 3;
      ctx.globalAlpha = pass === 0 ? 0.3 : 1;
    }
    var limit = pass === 0 ? Infinity : upTo;
    var start = toImage(keys[0].x, keys[0].y);
    ctx.beginPath();
    ctx.moveTo(start.x, start.y);
    for (var i = 1; i < keys.length; i++) {
      var key = keys[i];
      var stop = false;
      var point;
      if (key.t > limit) {
        var p = positionAt(keys, limit);
        point = toImage(p.x, p.y);
        stop = true;
      } else {
        point = toImage(key.x, key.y);
      }
      if (key.jump) {
        // teleport: thin dotted hop instead of a walked line
        ctx.stroke();
        if (!stop) {
          ctx.save();
          ctx.setLineDash([2, 5]);
          ctx.lineWidth = 1.5;
          var from = toImage(keys[i - 1].x, keys[i - 1].y);
          ctx.beginPath();
          ctx.moveTo(from.x, from.y);
          ctx.lineTo(point.x, point.y);
          ctx.stroke();
          ctx.restore();
        }
        ctx.beginPath();
        ctx.moveTo(point.x, point.y);
      } else {
        ctx.lineTo(point.x, point.y);
      }
      if (stop) { break; }
    }
    ctx.stroke();
    ctx.restore();
  }
}

function drawToken(point, letter, fill, ring, alpha) {
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.beginPath();
  ctx.arc(point.x, point.y, 13, 0, Math.PI * 2);
  ctx.fillStyle = "#000";
  ctx.fill();
  ctx.beginPath();
  ctx.arc(point.x, point.y, 11, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.fill();
  if (ring) {
    ctx.beginPath();
    ctx.arc(point.x, point.y, 14.5, 0, Math.PI * 2);
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = ring;
    ctx.stroke();
  }
  ctx.fillStyle = "#fff";
  ctx.font = "bold 13px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(letter, point.x, point.y + 1);
  ctx.restore();
}

function drawEnemy(point, dead) {
  ctx.save();
  if (dead) { ctx.globalAlpha = 0.5; }
  ctx.beginPath();
  ctx.arc(point.x, point.y, 8, 0, Math.PI * 2);
  ctx.fillStyle = "#000";
  ctx.fill();
  ctx.beginPath();
  ctx.arc(point.x, point.y, 6.5, 0, Math.PI * 2);
  ctx.fillStyle = RED;
  ctx.fill();
  ctx.restore();
  if (dead) { drawCross(point, 7, "#fff"); }
}

function drawCross(point, size, color) {
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(point.x - size, point.y - size);
  ctx.lineTo(point.x + size, point.y + size);
  ctx.moveTo(point.x + size, point.y - size);
  ctx.lineTo(point.x - size, point.y + size);
  ctx.lineWidth = 4.5;
  ctx.strokeStyle = "#000";
  ctx.stroke();
  ctx.lineWidth = 2.5;
  ctx.strokeStyle = color;
  ctx.stroke();
  ctx.restore();
}

// Suggested-route labels go above the marker, habit labels below, so both can show at once.
function drawLabel(point, text, color, below) {
  if (!text) { return; }
  var y = point.y - 16;
  ctx.save();
  ctx.font = "bold 12px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "bottom";
  if (below) {
    y = point.y + 16;
    ctx.textBaseline = "top";
  }
  ctx.lineWidth = 3.5;
  ctx.strokeStyle = "#000";
  ctx.strokeText(text, point.x, y);
  ctx.fillStyle = color;
  ctx.fillText(text, point.x, y);
  ctx.restore();
}

function drawEvent(ev) {
  var point = toImage(ev.x, ev.y);
  var color = ev.side === "before" ? GREY : GOLD;
  if (ev.side === "both") { color = "#fff"; }
  if (ev.kind === "ward") {
    ctx.save();
    ctx.beginPath();
    ctx.arc(point.x, point.y, 32, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(242, 193, 78, 0.15)";
    ctx.fill();
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = "rgba(242, 193, 78, 0.8)";
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.arc(point.x, point.y, 4, 0, Math.PI * 2);
    ctx.fillStyle = "#ffe066";
    ctx.fill();
    ctx.restore();
  } else if (ev.kind === "kill") {
    drawCross(point, 8, color);
  } else if (ev.kind === "fail") {
    drawCross(point, 8, "#ff6b5e");
  } else if (ev.kind === "dragon") {
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(point.x, point.y - 11);
    ctx.lineTo(point.x + 11, point.y);
    ctx.lineTo(point.x, point.y + 11);
    ctx.lineTo(point.x - 11, point.y);
    ctx.closePath();
    ctx.fillStyle = "rgba(10,14,19,0.9)";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = color;
    ctx.stroke();
    ctx.fillStyle = color;
    ctx.font = "bold 11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("D", point.x, point.y + 1);
    ctx.restore();
  } else if (ev.kind === "tp") {
    ctx.save();
    ctx.beginPath();
    ctx.arc(point.x, point.y, 16, 0, Math.PI * 2);
    ctx.strokeStyle = "#b48cff";
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.restore();
  }
}

function drawEventLabel(ev) {
  var point = toImage(ev.x, ev.y);
  var color = GOLD;
  if (ev.side === "both") { color = "#fff"; }
  if (ev.kind === "fail") { color = "#ff8a80"; }
  drawLabel(point, ev.label, color, ev.side === "before");
}

function redraw() {
  if (!canvas || !current) { return; }
  var dpr = window.devicePixelRatio || 1;
  var scale = (canvas.width / dpr) / IMG_W;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.setTransform(dpr * scale, 0, 0, dpr * scale, 0, 0);
  if (mapImage.complete && mapImage.naturalWidth > 0) {
    ctx.drawImage(mapImage, 0, 0, IMG_W, IMG_H);
  }
  // dim the map a little so routes and tokens stand out
  ctx.fillStyle = "rgba(0, 0, 0, 0.25)";
  ctx.fillRect(0, 0, IMG_W, IMG_H);

  var s = current;

  // routes for the focused role
  if (showSide("before")) { drawRoute(s.focus.before.keys, timeMs, "before"); }
  if (showSide("after")) { drawRoute(s.focus.after.keys, timeMs, "after"); }

  // events that have happened so far
  for (var e = 0; e < s.events.length; e++) {
    var ev = s.events[e];
    if (ev.t > timeMs) { continue; }
    if (!showSide(ev.side)) { continue; }
    drawEvent(ev);
  }

  // enemies (deaths only happen in the suggested version)
  for (var n = 0; n < s.enemies.length; n++) {
    var enemy = s.enemies[n];
    var ep = positionAt(enemy.keys, timeMs);
    var dead = false;
    if (enemy.dies !== undefined && timeMs >= enemy.dies && mode !== "before") { dead = true; }
    drawEnemy(toImage(ep.x, ep.y), dead);
  }

  // teammates
  for (var r = 0; r < ROLE_ORDER.length; r++) {
    var role = ROLE_ORDER[r];
    if (role === s.role) { continue; }
    var keys = s.team[role].keys;
    var tp = positionAt(keys, timeMs);
    drawToken(toImage(tp.x, tp.y), LETTER[role], BLUE, null, 0.9);
  }

  // focused role: grey ghost for the habit, gold-ringed token for the suggestion
  if (showSide("before")) {
    var bp = positionAt(s.focus.before.keys, timeMs);
    var ghostAlpha = mode === "before" ? 1 : 0.55;
    drawToken(toImage(bp.x, bp.y), LETTER[s.role], "#6b7480", GREY, ghostAlpha);
  }
  if (showSide("after")) {
    var ap = positionAt(s.focus.after.keys, timeMs);
    drawToken(toImage(ap.x, ap.y), LETTER[s.role], BLUE, GOLD, 1);
  }

  // event labels last so tokens never cover them
  for (var k = 0; k < s.events.length; k++) {
    var labelled = s.events[k];
    if (labelled.t > timeMs) { continue; }
    if (!showSide(labelled.side)) { continue; }
    drawEventLabel(labelled);
  }

  var clock = document.getElementById("riftTime");
  if (clock) { clock.textContent = formatTime(Math.min(timeMs, s.duration)) + " / " + formatTime(s.duration); }
}

function formatTime(ms) {
  var total = Math.max(0, Math.floor(ms / 1000));
  var seconds = total % 60;
  var text = Math.floor(total / 60) + ":";
  if (seconds < 10) { text += "0"; }
  return text + seconds;
}

// ------------------------------------------------------------
//  Playback
// ------------------------------------------------------------

function frame(now) {
  if (lastFrame !== null && playing) {
    timeMs += (now - lastFrame) * PLAY_SPEED;
    if (timeMs > current.duration + 2500 * PLAY_SPEED) {
      timeMs = 0;   // short pause on the end state, then loop
    }
  }
  lastFrame = now;
  redraw();
  window.requestAnimationFrame(frame);
}

function resize() {
  if (!canvas) { return; }
  var rect = canvas.parentNode.getBoundingClientRect();
  var dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.width * (IMG_H / IMG_W) * dpr);
  redraw();
}

function show(role) {
  var s = scenarioFor(role);
  if (!s) { return; }
  current = s;
  timeMs = 0;
  playing = true;
  var btn = document.getElementById("riftPlay");
  if (btn) { btn.textContent = "Pause"; }
  renderList();
  redraw();
}

// ------------------------------------------------------------
//  Suggestion list (T J M A S)
// ------------------------------------------------------------

function el(tag, className, text) {
  var node = document.createElement(tag);
  if (className) { node.className = className; }
  if (text !== undefined && text !== null) { node.textContent = text; }
  return node;
}

function renderList() {
  var box = document.getElementById("riftList");
  if (!box) { return; }
  box.innerHTML = "";
  for (var i = 0; i < scenarios.length; i++) {
    var s = scenarios[i];
    var item = el("div", "rift-item");
    if (current && current.role === s.role) { item.className += " active"; }
    if (yourRole === s.role) { item.className += " yours"; }

    var head = el("div", "rift-head");
    head.appendChild(el("span", "rift-letter", LETTER[s.role]));
    head.appendChild(el("span", "rift-title", s.title));
    if (yourRole === s.role) { head.appendChild(el("span", "rift-you", "Your role")); }
    item.appendChild(head);

    var habit = el("div", "rift-line");
    habit.appendChild(el("b", null, "Now: "));
    habit.appendChild(document.createTextNode(s.habit));
    item.appendChild(habit);
    var fix = el("div", "rift-line");
    fix.appendChild(el("b", null, "Try: "));
    fix.appendChild(document.createTextNode(s.fix));
    item.appendChild(fix);

    item.title = ROLE_NAME[s.role] + ": click to play on the map";
    item.addEventListener("click", (function (role) { return function () { show(role); }; })(s.role));
    box.appendChild(item);
  }
}

// ------------------------------------------------------------
//  Public API and start-up
// ------------------------------------------------------------

window.RiftMap = {
  show: show,
  seek: function (ms) { timeMs = ms; playing = false; redraw(); },
  setRole: function (role) {
    var changed = (role !== yourRole);
    if (ROLE_ORDER.indexOf(role) >= 0) {
      yourRole = role;
    } else {
      yourRole = null;
    }
    if (yourRole !== null && changed) {
      show(yourRole);
    } else {
      renderList();
    }
  }
};

function init() {
  canvas = document.getElementById("riftCanvas");
  if (!canvas) { return; }
  ctx = canvas.getContext("2d");
  mapImage.onload = function () { redraw(); };
  mapImage.src = "/static/riftmap.png";

  document.getElementById("riftPlay").addEventListener("click", function () {
    playing = !playing;
    this.textContent = playing ? "Pause" : "Play";
  });
  document.getElementById("riftRestart").addEventListener("click", function () {
    timeMs = 0;
    playing = true;
    document.getElementById("riftPlay").textContent = "Pause";
  });
  document.getElementById("riftMode").addEventListener("change", function () {
    mode = this.value;
    redraw();
  });
  window.addEventListener("resize", resize);

  show(yourRole || "MIDDLE");
  resize();
  window.requestAnimationFrame(frame);
}

init();

})();
