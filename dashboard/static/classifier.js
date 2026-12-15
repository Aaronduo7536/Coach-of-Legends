// Classifier page. Renders everything from GET /api/classifier?role=...
// No module-specific code: every card has the same JSON shape.

var openKey = null;
var currentPlayer = "";
var currentRole = "ALL";
var currentData = null;

function el(tag, className, text) {
  var node = document.createElement(tag);
  if (className) { node.className = className; }
  if (text !== undefined && text !== null) { node.textContent = text; }
  return node;
}

var ROLE_CHIP = { ALL: "ALL", TOP: "TOP", JUNGLE: "JG", MIDDLE: "MID", BOTTOM: "ADC", UTILITY: "SUP" };
var BADGE_TEXT = { confirmed: "Confirmed", leaning: "Leaning", not_enough: "Not enough data" };
var MODULE_NAME = { duels: "Duels", profile: "Where you sit", lead_conversion: "Lead conversion",
  death_cost: "Death cost", session_tilt: "Session tilt", champ_pool: "Champion pool",
  spikes: "Power spikes", objectives: "Objective setup", fights: "Fight plus-minus" };
var BUCKET_COLORS = ["#c0392b", "#d98300", "#2c6fbb", "#6a4c93", "#888888"];

function cardKey(card) { return card.module + "|" + card.role + "|" + card.label; }

function formatCell(value) {
  if (value === null || value === undefined) { return "-"; }
  return String(value);
}

function renderTable(table) {
  var t = el("table");
  var head = el("tr");
  for (var i = 0; i < table.columns.length; i++) {
    var th = el("th", i === 0 ? "" : "num", table.columns[i]);
    head.appendChild(th);
  }
  t.appendChild(head);
  for (var r = 0; r < table.rows.length; r++) {
    var tr = el("tr");
    for (var c = 0; c < table.rows[r].length; c++) {
      var isText = (typeof table.rows[r][c] === "string");
      tr.appendChild(el("td", isText ? "" : "num", formatCell(table.rows[r][c])));
    }
    t.appendChild(tr);
  }
  return t;
}

function renderMath(box, lines) {
  for (var i = 0; i < lines.length; i++) {
    var line = el("div", "math");
    if (window.katex) {
      try { window.katex.render(lines[i], line, { throwOnError: false, displayMode: true }); }
      catch (e) { line.textContent = lines[i]; }
    } else {
      line.textContent = lines[i];
    }
    box.appendChild(line);
  }
}

function renderBar(bar) {
  var wrap = el("div");
  wrap.appendChild(el("h4", null, bar.title));
  var total = 0;
  for (var i = 0; i < bar.segments.length; i++) { total += bar.segments[i].value; }
  var strip = el("div");
  strip.style.display = "flex";
  strip.style.height = "22px";
  strip.style.border = "1px solid #111";
  var legend = el("div", "empty");
  legend.style.fontSize = "13px";
  for (var j = 0; j < bar.segments.length; j++) {
    var seg = bar.segments[j];
    if (total > 0 && seg.value > 0) {
      var part = el("div");
      part.style.width = (100 * seg.value / total) + "%";
      part.style.background = BUCKET_COLORS[j % BUCKET_COLORS.length];
      part.title = seg.name + ": " + seg.value;
      strip.appendChild(part);
    }
    var item = el("span", null, seg.name + " " + seg.value + (j < bar.segments.length - 1 ? "  |  " : ""));
    item.style.color = BUCKET_COLORS[j % BUCKET_COLORS.length];
    item.style.fontWeight = "700";
    legend.appendChild(item);
  }
  wrap.appendChild(strip);
  wrap.appendChild(legend);
  return wrap;
}

function renderDetail(card) {
  var box = el("div", "detail");
  box.addEventListener("click", function (e) { e.stopPropagation(); });

  box.appendChild(el("h4", null, "Table"));
  box.appendChild(renderTable(card.table));

  if (card.bars) {
    for (var b = 0; b < card.bars.length; b++) { box.appendChild(renderBar(card.bars[b])); }
  }

  box.appendChild(el("h4", null, "Why this label"));
  var ul = el("ul");
  for (var i = 0; i < card.why.length; i++) { ul.appendChild(el("li", null, card.why[i])); }
  box.appendChild(ul);

  if (card.math && card.math.length > 0) {
    var toggle = el("button", "toggle", "Show the math");
    var mathBox = el("div");
    mathBox.style.display = "none";
    renderMath(mathBox, card.math);
    toggle.addEventListener("click", function () {
      var hidden = (mathBox.style.display === "none");
      mathBox.style.display = hidden ? "block" : "none";
      toggle.textContent = hidden ? "Hide the math" : "Show the math";
    });
    box.appendChild(el("h4", null, "The math"));
    box.appendChild(toggle);
    box.appendChild(mathBox);
  }

  box.appendChild(el("h4", null, "Caveats"));
  var cv = el("ul");
  for (var j = 0; j < card.caveats.length; j++) { cv.appendChild(el("li", null, card.caveats[j])); }
  box.appendChild(cv);
  return box;
}

function renderCard(card) {
  var key = cardKey(card);
  var div = el("div", "card " + card.confidence);
  if (openKey === key) { div.className += " open"; }

  var chips = el("div", "chips");
  chips.appendChild(el("span", "chip", ROLE_CHIP[card.role] || card.role));
  chips.appendChild(el("span", "badge " + card.confidence, BADGE_TEXT[card.confidence] || card.confidence));
  div.appendChild(chips);
  div.appendChild(el("div", "module", MODULE_NAME[card.module] || card.module));
  div.appendChild(el("div", "label", card.label));
  div.appendChild(el("div", "headline", card.headline));
  var stat = card.key_stat;
  var plain = ["Games", "Fights", "Avg death cost", "Top-3 share", "Hit first", "Present", "Win % after a loss"];
  var sign = (typeof stat.value === "number" && stat.value > 0 && plain.indexOf(stat.name) < 0) ? "+" : "";
  div.appendChild(el("div", "stat", sign + stat.value + (stat.unit ? " " + stat.unit : "") + " " + stat.name));

  if (openKey === key) { div.appendChild(renderDetail(card)); }

  div.addEventListener("click", function () {
    openKey = (openKey === key) ? null : key;   // accordion: only one open at a time
    renderCards();
  });
  return div;
}

function renderCards() {
  var grid = document.getElementById("cards");
  grid.innerHTML = "";
  if (currentData.cards.length === 0) {
    grid.appendChild(el("span", "empty", "No labels for this role yet."));
    return;
  }
  for (var i = 0; i < currentData.cards.length; i++) {
    grid.appendChild(renderCard(currentData.cards[i]));
  }
}

var ROLE_NAMES = {TOP: "Top", JUNGLE: "Jungle", MIDDLE: "Mid", BOTTOM: "ADC", UTILITY: "Support"};

function renderTakeList(id, list, emptyText) {
  var box = document.getElementById(id);
  if (box === null) {
    // old page template still served: the server needs a restart
    var old = document.getElementById("keep") || document.getElementById("improve");
    if (old) { old.textContent = "The server is serving an old page. Restart the dashboard and press Ctrl+F5."; }
    return;
  }
  box.innerHTML = "";
  if (list.length === 0) { box.appendChild(el("div", "empty", emptyText)); return; }
  for (var i = 0; i < list.length; i++) {
    var t = list[i];
    var div = el("div", "take");
    var title = el("div", "t", t.title);
    title.appendChild(el("span", "tag", t.role_label));
    if (t.badge && t.badge !== "Your weakest area") {
      var cls = "badge";
      if (t.badge === "Your best area") { cls += " best"; }
      title.appendChild(el("span", cls, t.badge));
    }
    div.appendChild(title);
    div.appendChild(el("div", null, t.description));
    var detail = el("div", "detail");
    var sign = t.delta_wr > 0 ? "+" : "";
    var line = "ΔWR " + sign + t.delta_wr.toFixed(1) + " pp, confidence " + t.conf.toFixed(2) + ", score " + t.score.toFixed(2);
    if (t.z !== null) { line += ", z " + (t.z > 0 ? "+" : "") + t.z.toFixed(2); }
    if (t.z_rel !== null) { line += ", z vs your other stats " + (t.z_rel > 0 ? "+" : "") + t.z_rel.toFixed(2); }
    if (t.agree !== null) { line += ", roles agreeing " + Math.round(t.agree * 100) + "%"; }
    detail.appendChild(el("div", null, line));
    var table = document.createElement("table");
    var head = document.createElement("tr");
    var hasDuels = false;
    var hasExtra = false;
    for (var k = 0; k < t.role_breakdown.length; k++) {
      if (t.role_breakdown[k].n_duels !== undefined) { hasDuels = true; }
      if (t.role_breakdown[k].delta_wr !== undefined) { hasExtra = true; }
    }
    var heads = ["Role", "Games"];
    if (hasDuels) { heads.push("Duels"); }
    heads.push("z (+ is good)");
    if (hasExtra) { heads.push("ΔWR (pp)"); heads.push("Confidence"); heads.push("Tier"); }
    for (var h = 0; h < heads.length; h++) { head.appendChild(el("th", null, heads[h])); }
    table.appendChild(head);
    for (var j = 0; j < t.role_breakdown.length; j++) {
      var b = t.role_breakdown[j];
      var tr = document.createElement("tr");
      var roleName = ROLE_NAMES[b.role] || b.role;
      if (b.related) { roleName += " (related: " + b.from_feature + ")"; }
      tr.appendChild(el("td", null, roleName));
      tr.appendChild(el("td", null, String(b.n)));
      if (hasDuels) { tr.appendChild(el("td", null, b.n_duels === undefined ? "" : String(b.n_duels))); }
      tr.appendChild(el("td", null, (b.z === null || b.z === undefined) ? "" : (b.z > 0 ? "+" : "") + b.z.toFixed(2)));
      if (hasExtra) {
        var dsign = b.delta_wr > 0 ? "+" : "";
        tr.appendChild(el("td", null, b.delta_wr === undefined ? "" : dsign + b.delta_wr.toFixed(1)));
        tr.appendChild(el("td", null, b.conf === undefined ? "" : b.conf.toFixed(2)));
        tr.appendChild(el("td", null, b.tier === undefined ? "" : b.tier));
      }
      table.appendChild(tr);
    }
    if (t.related_hidden && t.related_hidden.length > 0) {
      var moreRow = document.createElement("tr");
      var moreCell = el("td", "more", "+" + t.related_hidden.length + " more");
      moreCell.colSpan = heads.length;
      moreCell.style.cursor = "pointer";
      moreRow.appendChild(moreCell);
      table.appendChild(moreRow);
      moreCell.addEventListener("click", (function (hidden, row, ncols) { return function (ev) {
        ev.stopPropagation();
        for (var m = 0; m < hidden.length; m++) {
          var hb = hidden[m];
          var htr = document.createElement("tr");
          htr.appendChild(el("td", null, (ROLE_NAMES[hb.role] || hb.role) + " (related: " + hb.from_feature + ")"));
          htr.appendChild(el("td", null, String(hb.n)));
          if (hasDuels) { htr.appendChild(el("td", null, "")); }
          htr.appendChild(el("td", null, (hb.z === null || hb.z === undefined) ? "" : (hb.z > 0 ? "+" : "") + hb.z.toFixed(2)));
          htr.appendChild(el("td", null, (hb.delta_wr > 0 ? "+" : "") + hb.delta_wr.toFixed(1)));
          htr.appendChild(el("td", null, hb.conf.toFixed(2)));
          htr.appendChild(el("td", null, hb.tier));
          row.parentNode.insertBefore(htr, row);
        }
        row.parentNode.removeChild(row);
      }; })(t.related_hidden, moreRow, heads.length));
    }
    detail.appendChild(table);
    div.appendChild(detail);
    div.addEventListener("click", (function (node) { return function () { node.classList.toggle("open"); }; })(div));
    box.appendChild(div);
  }
}

function render(data) {
  currentData = data;
  var h = data.header;
  document.getElementById("who").textContent = (data.role === "ALL" ? "All roles: " : "") + h.player;
  var first = new Date(h.first_game_ms).toISOString().slice(0, 10);
  var last = new Date(h.last_game_ms).toISOString().slice(0, 10);
  document.getElementById("meta").textContent = h.games + " games analyzed, " + first + " to " + last;
  document.getElementById("role").value = data.role;
  currentRole = data.role;
  var playerSelect = document.getElementById("player");
  playerSelect.innerHTML = "";
  for (var i = 0; i < data.players.length; i++) {
    var opt = el("option", null, data.players[i].label);
    opt.value = data.players[i].folder;
    playerSelect.appendChild(opt);
  }
  playerSelect.value = h.player_folder;
  currentPlayer = h.player_folder;
  document.getElementById("foot").textContent =
    "Data build: " + h.built_at + ".";
  renderCards();
  var session = document.getElementById("session");
  session.innerHTML = "";
  if (data.takeaways.session_rule) { session.appendChild(el("div", "rule", data.takeaways.session_rule)); }
  renderTakeList("general_pro", data.takeaways.general_pro, "Not enough games across roles yet.");
  renderTakeList("general_con", data.takeaways.general_con, "Not enough games across roles yet.");
  renderTakeList("role_pro", data.takeaways.role_pro, "No role strengths to show yet.");
  renderTakeList("role_con", data.takeaways.role_con, "No role improvements to show yet.");
  if (window.RiftMap) { window.RiftMap.setRole(data.role); }
}

function load(player, role) {
  var url = "/api/classifier?role=" + encodeURIComponent(role || "ALL");
  if (player) { url += "&player=" + encodeURIComponent(player); }
  fetch(url).then(function (r) { return r.json(); }).then(function (data) {
    openKey = null;
    render(data);
  }).catch(function (e) {
    document.getElementById("cards").textContent = "Could not load: " + e;
  });
}

document.getElementById("role").addEventListener("change", function () {
  load(currentPlayer, this.value);
});
document.getElementById("player").addEventListener("change", function () {
  load(this.value, currentRole);
});
load("", "ALL");
