// app.js
// The dashboard. It asks the Flask API (backend/app.py) for data and draws it.
//
// Order of the file:
//   settings and helpers
//   theme (light and dark)
//   tabs
//   coloured area pickers
//   setup        fill the filters, connect the buttons
//   loadAll      ask the API for everything, using the current filters
//   draw...      one function per panel

// ---------------------------------------------------------------
// Settings and shared state
// ---------------------------------------------------------------
const API = "/api";
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const SHORT_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

let filters = {};               // the filters currently applied
let sortColumn = "pickup_datetime";
let sortOrder = "desc";
let page = 1;
let totalTrips = 0;
let zonesByName = {};           // "Manhattan" -> 1
let zoneList = [];              // [{zone_id, zone_name, is_airport}]
let latest = null;              // the last data from the API, kept so a theme change can redraw
let heatmapMeasure = "trips";
let mapCells = {};              // "lon,lat" -> trips, used by the map hover
let charts = {};                // Chart.js charts, kept so they can be replaced
let outliersStale = true;       // the unusual speeds panel needs reloading

// ---------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------

// Read a colour from style.css, so charts follow the light or dark theme
function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function zoneColor(zoneId) {
  return cssVar("--zone-" + zoneId);
}

// Turn the filters into "?start_date=...&pickup_zone=..." and add extra values
function queryString(extra) {
  const params = new URLSearchParams();
  const all = Object.assign({}, filters, extra || {});
  for (const key in all) {
    if (all[key] !== "" && all[key] !== null && all[key] !== undefined) {
      params.append(key, all[key]);
    }
  }
  const text = params.toString();
  return text ? "?" + text : "";
}

async function getJSON(path, extra) {
  const response = await fetch(API + path + queryString(extra));
  if (!response.ok) {
    throw new Error("The API answered " + response.status + " for " + path);
  }
  return response.json();
}

function formatNumber(value, decimals) {
  if (value === null || value === undefined) return "-";
  return Number(value).toLocaleString("en-US", {
    minimumFractionDigits: decimals || 0,
    maximumFractionDigits: decimals || 0,
  });
}

function hourLabel(hour) {
  if (hour === 0) return "12 am";
  if (hour === 12) return "12 pm";
  return hour < 12 ? hour + " am" : (hour - 12) + " pm";
}

// Mix two hex colours: t = 0 gives the first, t = 1 the second
function mix(hexA, hexB, t) {
  const a = [1, 3, 5].map(i => parseInt(hexA.slice(i, i + 2), 16));
  const b = [1, 3, 5].map(i => parseInt(hexB.slice(i, i + 2), 16));
  const c = a.map((value, i) => Math.round(value + (b[i] - value) * t));
  return "rgb(" + c.join(",") + ")";
}

// Heatmap scale (t from 0 to 1), using the theme's three heat colours
function heatScale(t) {
  if (t < 0.5) return mix(cssVar("--heat-0"), cssVar("--heat-1"), t * 2);
  return mix(cssVar("--heat-1"), cssVar("--heat-2"), (t - 0.5) * 2);
}

// Map scale: dark amber to taxi yellow to white, like city lights at night
function lightScale(t) {
  if (t < 0.6) return mix("#3b3420", "#f6b800", t / 0.6);
  return mix("#f6b800", "#fff6d1", (t - 0.6) / 0.4);
}

// A colour with transparency, from a hex value
function fade(hex, alpha) {
  const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
  return "rgba(" + c.join(",") + "," + alpha + ")";
}

function setLoading(id, on) {
  const element = document.getElementById(id);
  if (element) element.classList.toggle("loading", on);
}

// Short codes for the areas, shown inside a round marker like a subway line sign
const ZONE_CODES = { 1: "M", 2: "BK", 3: "Q", 4: "BX", 5: "SI", 6: "JFK", 7: "LGA", 8: "OUT" };

function bulletHTML(zoneId) {
  if (!zoneId) return '<span class="bullet any" aria-hidden="true">ALL</span>';
  return '<span class="bullet" style="--zone: var(--zone-' + zoneId + ')" aria-hidden="true">' + ZONE_CODES[zoneId] + "</span>";
}

// An area marker and its name, for tables
function placeHTML(name) {
  return '<span class="place">' + bulletHTML(zonesByName[name]) + name + "</span>";
}

// ---------------------------------------------------------------
// Theme: light and dark
// ---------------------------------------------------------------
function applyThemeLabel() {
  const dark = document.documentElement.dataset.theme === "dark";
  document.getElementById("theme-label").textContent = dark ? "Light" : "Dark";
  document.getElementById("theme-toggle").setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch (e) { /* storage blocked: the theme still changes */ }
  applyThemeLabel();
  drawEverything();             // charts and canvas take their colours from the theme
}

// ---------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------
function showTab(name) {
  document.querySelectorAll('.tabs [role="tab"]').forEach(tab => {
    const on = tab.id === "tab-" + name;
    tab.setAttribute("aria-selected", on);
    tab.tabIndex = on ? 0 : -1;
    document.getElementById(tab.getAttribute("aria-controls")).hidden = !on;
  });
  // charts drawn while their tab was hidden need to measure their box again
  Object.values(charts).forEach(chart => chart.resize());
  // the unusual speeds check reads every trip, so it only runs when its tab is open
  if (name === "quality" && outliersStale) loadOutliers();
  history.replaceState(null, "", "#" + name);
}

function setupTabs() {
  const tabs = Array.from(document.querySelectorAll('.tabs [role="tab"]'));
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => showTab(tab.id.replace("tab-", "")));
    // arrow keys move between tabs
    tab.addEventListener("keydown", event => {
      let next = null;
      if (event.key === "ArrowRight") next = tabs[(i + 1) % tabs.length];
      if (event.key === "ArrowLeft") next = tabs[(i - 1 + tabs.length) % tabs.length];
      if (next) { next.focus(); next.click(); }
    });
  });
  const start = location.hash.replace("#", "");
  if (document.getElementById("tab-" + start)) showTab(start);
}

// ---------------------------------------------------------------
// Coloured area pickers
// The real <select> stays in the form (hidden), so the filters read it as usual.
// The button and list below show each area with its colour.
// ---------------------------------------------------------------
function buildZonePicker(selectId, labelId) {
  const select = document.getElementById(selectId);
  const picker = document.createElement("div");
  picker.className = "zone-picker";
  picker.innerHTML =
    '<button type="button" class="zone-button" aria-haspopup="listbox" aria-expanded="false" ' +
    'aria-labelledby="' + labelId + ' ' + selectId + '-value">' +
    '<span class="bullet-slot">' + bulletHTML(null) + '</span><span class="zone-name" id="' + selectId + '-value">Anywhere</span>' +
    '<svg class="chevron" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5"/></svg></button>' +
    '<ul class="zone-list" role="listbox" aria-labelledby="' + labelId + '" hidden></ul>';
  select.after(picker);

  const button = picker.querySelector("button");
  const list = picker.querySelector("ul");

  // one row per option, with its area marker
  let html = '<li role="option" tabindex="-1" data-value="">' + bulletHTML(null) + 'Anywhere</li><li class="divider" aria-hidden="true"></li>';
  zoneList.forEach(zone => {
    html += '<li role="option" tabindex="-1" data-value="' + zone.zone_id + '" style="--zone: var(--zone-' + zone.zone_id + ')">' +
      bulletHTML(zone.zone_id) + zone.zone_name + "</li>";
  });
  list.innerHTML = html;
  const options = Array.from(list.querySelectorAll('[role="option"]'));

  function open() {
    list.hidden = false;
    button.setAttribute("aria-expanded", "true");
    const current = options.find(o => o.dataset.value === select.value) || options[0];
    current.focus();
  }
  function close(returnFocus) {
    list.hidden = true;
    button.setAttribute("aria-expanded", "false");
    if (returnFocus) button.focus();
  }
  function choose(option) {
    select.value = option.dataset.value;
    syncZonePicker(selectId);
    close(true);
  }

  button.addEventListener("click", () => (list.hidden ? open() : close(false)));
  button.addEventListener("keydown", event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); open(); }
  });
  options.forEach((option, i) => {
    option.addEventListener("click", () => choose(option));
    option.addEventListener("keydown", event => {
      if (event.key === "ArrowDown") { event.preventDefault(); options[Math.min(i + 1, options.length - 1)].focus(); }
      if (event.key === "ArrowUp") { event.preventDefault(); options[Math.max(i - 1, 0)].focus(); }
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(option); }
      if (event.key === "Escape") { event.preventDefault(); close(true); }
      if (event.key === "Tab") close(false);
    });
  });
  // a click anywhere else closes the list
  document.addEventListener("click", event => {
    if (!picker.contains(event.target)) close(false);
  });
}

// Show the selected area (name and colour) on the picker button
function syncZonePicker(selectId) {
  const select = document.getElementById(selectId);
  const picker = select.nextElementSibling;
  const zone = zoneList.find(z => String(z.zone_id) === select.value);
  picker.querySelector(".zone-name").textContent = zone ? zone.zone_name : "Anywhere";
  picker.querySelector(".bullet-slot").innerHTML = bulletHTML(zone ? zone.zone_id : null);
  picker.querySelectorAll('[role="option"]').forEach(option => {
    option.setAttribute("aria-selected", option.dataset.value === select.value);
  });
}

// ---------------------------------------------------------------
// Setup: fill the filters and connect the buttons
// ---------------------------------------------------------------
async function setup() {
  applyThemeLabel();
  document.getElementById("theme-toggle").addEventListener("click", toggleTheme);
  setupTabs();

  const options = await getJSON("/options");

  document.getElementById("start_date").min = options.first_date;
  document.getElementById("start_date").max = options.last_date;
  document.getElementById("end_date").min = options.first_date;
  document.getElementById("end_date").max = options.last_date;

  const hourFrom = document.getElementById("hour_from");
  const hourTo = document.getElementById("hour_to");
  hourFrom.innerHTML = '<option value="">Any</option>';
  hourTo.innerHTML = '<option value="">Any</option>';
  for (let h = 0; h < 24; h++) {
    hourFrom.innerHTML += '<option value="' + h + '">' + hourLabel(h) + "</option>";
    hourTo.innerHTML += '<option value="' + h + '">' + hourLabel(h) + "</option>";
  }

  WEEKDAYS.forEach((day, i) => {
    document.getElementById("weekday").innerHTML += '<option value="' + i + '">' + day + "</option>";
  });

  zoneList = options.zones;
  options.zones.forEach(zone => {
    zonesByName[zone.zone_name] = zone.zone_id;
    const option = '<option value="' + zone.zone_id + '">' + zone.zone_name + "</option>";
    document.getElementById("pickup_zone").innerHTML += option;
    document.getElementById("dropoff_zone").innerHTML += option;
  });
  buildZonePicker("pickup_zone", "pickup-label");
  buildZonePicker("dropoff_zone", "dropoff-label");
  syncZonePicker("pickup_zone");
  syncZonePicker("dropoff_zone");

  options.vendors.forEach(vendor => {
    const shortName = vendor.vendor_name.replace(" Technologies", "").replace(" Inc.", "");
    document.getElementById("vendor").innerHTML +=
      '<option value="' + vendor.vendor_id + '">' + shortName + "</option>";
  });

  // Apply filters
  document.getElementById("filter-form").addEventListener("submit", event => {
    event.preventDefault();
    readFilters();
    page = 1;
    loadAll();
  });

  // Clear filters
  document.getElementById("clear-filters").addEventListener("click", () => {
    document.getElementById("filter-form").reset();
    syncZonePicker("pickup_zone");
    syncZonePicker("dropoff_zone");
    filters = {};
    page = 1;
    loadAll();
  });

  // Sort the table by clicking a column title
  document.querySelectorAll(".trips th button").forEach(button => {
    button.addEventListener("click", () => {
      const column = button.dataset.sort;
      if (sortColumn === column) {
        sortOrder = sortOrder === "desc" ? "asc" : "desc";
      } else {
        sortColumn = column;
        sortOrder = "desc";
      }
      page = 1;
      loadTrips();
    });
  });

  // Previous and next page
  document.getElementById("prev").addEventListener("click", () => { page = page - 1; loadTrips(); });
  document.getElementById("next").addEventListener("click", () => { page = page + 1; loadTrips(); });

  // Heatmap: switch between trips and speed
  document.querySelectorAll(".toggle button").forEach(button => {
    button.addEventListener("click", () => {
      document.querySelectorAll(".toggle button").forEach(b => b.classList.remove("on"));
      button.classList.add("on");
      heatmapMeasure = button.dataset.measure;
      if (latest) drawHeatmap(latest.heatmap);
    });
  });

  // Close the detail view
  document.getElementById("detail-close").addEventListener("click", () => {
    document.getElementById("detail").close();
  });

  // Map hover
  document.getElementById("map").addEventListener("mousemove", showMapTip);
  document.getElementById("map").addEventListener("mouseleave", () => {
    document.getElementById("map-tip").hidden = true;
  });

  loadCleaning();
  loadAll();
}

// Read the form into the filters object, and show how many filters are on
function readFilters() {
  const form = new FormData(document.getElementById("filter-form"));
  filters = {};
  for (const [key, value] of form.entries()) {
    if (value !== "") filters[key] = value;
  }
}

function showFilterCount() {
  const count = Object.keys(filters).length;
  const badge = document.getElementById("filter-count");
  badge.hidden = count === 0;
  badge.textContent = count + (count === 1 ? " filter on" : " filters on");
}

// ---------------------------------------------------------------
// Load everything for the current filters
// ---------------------------------------------------------------
async function loadAll() {
  showFilterCount();
  try {
    const results = await Promise.all([
      getJSON("/summary"),
      getJSON("/charts/hourly"),
      getJSON("/charts/heatmap"),
      getJSON("/charts/map"),
      getJSON("/charts/distance"),
      getJSON("/rankings/routes"),
      getJSON("/charts/zones"),
    ]);
    latest = {
      summary: results[0], hourly: results[1], heatmap: results[2], map: results[3],
      distance: results[4], flows: results[5], zones: results[6],
    };
    drawEverything();
    outliersStale = true;
    if (!document.getElementById("panel-quality").hidden) loadOutliers();
  } catch (error) {
    document.getElementById("insights").innerHTML =
      "<li>Could not load the data: " + error.message + ". Check that the backend is running.</li>";
  }
  loadTrips();
}

function drawEverything() {
  if (!latest) return;
  drawSummary(latest.summary);
  drawInsights(latest.summary, latest.hourly, latest.heatmap);
  drawAreaShares(latest.zones);
  drawMap(latest.map);
  drawHourly(latest.hourly);
  drawHeatmap(latest.heatmap);
  drawDistance(latest.distance);
  drawRoutes(latest.flows);
}

// ---------------------------------------------------------------
// Headline numbers
// ---------------------------------------------------------------
function drawSummary(s) {
  document.getElementById("kpi-trips").textContent = formatNumber(s.trips);
  document.getElementById("kpi-duration").textContent = formatNumber(s.avg_duration_min, 1);
  document.getElementById("kpi-distance").textContent = formatNumber(s.avg_distance_km, 2);
  document.getElementById("kpi-speed").textContent = formatNumber(s.avg_speed_kmh, 1);
  document.getElementById("kpi-passengers").textContent = formatNumber(s.avg_passengers, 2);
  if (!Object.keys(filters).length) {
    document.getElementById("top-count").textContent = formatNumber(s.trips);
  }
}

// ---------------------------------------------------------------
// Plain-language insights, worked out from the data
// ---------------------------------------------------------------
function drawInsights(summary, hourly, heatmap) {
  const list = document.getElementById("insights");
  if (!summary.trips) {
    list.innerHTML = "<li>No trips match these filters. Widen the date range or clear a filter.</li>";
    return;
  }
  const items = [];

  // Busiest hour, slowest hour and fastest hour
  let busiest = hourly[0];
  let slowest = hourly[0];
  let fastest = hourly[0];
  hourly.forEach(h => {
    if (h.trips > busiest.trips) busiest = h;
    if (h.avg_speed_kmh < slowest.avg_speed_kmh) slowest = h;
    if (h.avg_speed_kmh > fastest.avg_speed_kmh) fastest = h;
  });
  items.push([hourLabel(busiest.hour), "Busiest hour, with " + formatNumber(busiest.trips) + " pickups across the period."]);
  if (hourly.length > 1) {
    const ratio = fastest.avg_speed_kmh / slowest.avg_speed_kmh;
    items.push([slowest.avg_speed_kmh + " km/h", "Slowest traffic, at " + hourLabel(slowest.hour) + ". At " +
      hourLabel(fastest.hour) + " taxis move at " + fastest.avg_speed_kmh + " km/h, " + ratio.toFixed(1) + " times faster."]);
  }

  // Weekdays against weekends, from the heatmap cells
  let weekdayTrips = 0, weekdaySpeed = 0, weekendTrips = 0, weekendSpeed = 0;
  heatmap.forEach(cell => {
    if (cell.weekday >= 5) {
      weekendTrips += cell.trips;
      weekendSpeed += cell.avg_speed_kmh * cell.trips;
    } else {
      weekdayTrips += cell.trips;
      weekdaySpeed += cell.avg_speed_kmh * cell.trips;
    }
  });
  if (weekdayTrips > 0 && weekendTrips > 0) {
    items.push([(weekendSpeed / weekendTrips).toFixed(1) + " km/h", "Average weekend speed, against " +
      (weekdaySpeed / weekdayTrips).toFixed(1) + " km/h on weekdays."]);
  }

  items.push([summary.avg_distance_km + " km", "Length of the average trip, which takes " + summary.avg_duration_min + " minutes."]);

  list.innerHTML = items.map(item =>
    '<li><span class="figure">' + item[0] + '</span><span class="figure-text">' + item[1] + "</span></li>").join("");
}

// ---------------------------------------------------------------
// Pickups by area: a short coloured bar per area
// ---------------------------------------------------------------
function drawAreaShares(rows) {
  const list = document.getElementById("area-shares");
  let total = 0;
  rows.forEach(r => { total += r.trips; });
  if (!total) { list.innerHTML = "<li>No trips match these filters.</li>"; return; }
  list.innerHTML = rows.map(r => {
    const share = r.trips / total * 100;
    const shareText = share < 0.1 ? "<0.1%" : share.toFixed(1) + "%";
    return '<li style="--zone: var(--zone-' + r.zone_id + ')">' + bulletHTML(r.zone_id) + "<span>" + r.zone_name +
      '</span><span class="share-value">' + formatNumber(r.trips) + " (" + shareText + ")</span>" +
      '<span class="share-bar"><span style="width:' + share + '%"></span></span></li>';
  }).join("");
}

// ---------------------------------------------------------------
// Chart.js charts
// ---------------------------------------------------------------

// A vertical gradient for bars and areas: lighter at the bottom, stronger at the top
function verticalGradient(context, bottomColor, topColor) {
  const chart = context.chart;
  if (!chart.chartArea) return topColor;   // first draw, before the chart has a size
  const area = chart.chartArea;
  const gradient = chart.ctx.createLinearGradient(0, area.bottom, 0, area.top);
  gradient.addColorStop(0, bottomColor);
  gradient.addColorStop(1, topColor);
  return gradient;
}

// Shared look for every Chart.js chart
function baseOptions(tooltipText, startAtZero) {
  const text = cssVar("--muted");
  const grid = cssVar("--line");
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: cssVar("--panel"),
        titleColor: cssVar("--ink"),
        bodyColor: cssVar("--ink-soft"),
        borderColor: cssVar("--line-strong"),
        borderWidth: 1,
        padding: 10,
        cornerRadius: 8,
        displayColors: false,
        callbacks: { label: item => tooltipText(item.raw, item.dataIndex) },
      },
    },
    scales: {
      x: { grid: { display: false }, border: { color: grid }, ticks: { color: text, maxRotation: 0, autoSkipPadding: 12 } },
      y: { beginAtZero: startAtZero !== false, grid: { color: grid }, border: { display: false },
           ticks: { color: text, maxTicksLimit: 6, callback: value => formatNumber(value) } },
    },
  };
}

// Draw a chart (an old chart on the same canvas is removed first).
// With no data, the canvas is left empty and a short message is shown instead.
function drawChart(canvasId, config) {
  if (charts[canvasId]) charts[canvasId].destroy();
  delete charts[canvasId];
  const canvas = document.getElementById(canvasId);
  const box = canvas.parentElement;
  let note = box.querySelector(".empty");
  if (config.data.labels.length === 0) {
    canvas.hidden = true;
    if (!note) {
      note = document.createElement("p");
      note.className = "empty";
      box.appendChild(note);
    }
    note.textContent = "No trips match these filters.";
    return;
  }
  canvas.hidden = false;
  if (note) note.remove();
  Chart.defaults.font.family = cssVar("--body");
  charts[canvasId] = new Chart(canvas, config);
}

// Two hourly charts: trips, then speed (two charts, not one with two axes)
function drawHourly(rows) {
  const labels = rows.map(r => hourLabel(r.hour));
  const trips = rows.map(r => r.trips);
  const speeds = rows.map(r => r.avg_speed_kmh);

  const peak = trips.indexOf(Math.max(...trips));
  const slow = speeds.indexOf(Math.min(...speeds));
  const data = cssVar("--data");
  const soft = cssVar("--data-soft");
  const accent = cssVar("--accent");
  const accent2 = cssVar("--accent-2");

  document.getElementById("hourly-title").textContent =
    rows.length ? "Trips peak at " + labels[peak] : "Trips per hour of the day";
  document.getElementById("speed-title").textContent =
    rows.length ? "Taxis are slowest at " + labels[slow] + ", " + speeds[slow] + " km/h" : "Average speed by hour";

  drawChart("chart-trips", {
    type: "bar",
    data: { labels: labels, datasets: [{ label: "Trips", data: trips,
      backgroundColor: context => context.dataIndex === peak
        ? verticalGradient(context, accent, accent2)
        : verticalGradient(context, soft, data),
      borderRadius: 5, borderSkipped: "start", barPercentage: 0.78 }] },
    options: baseOptions(value => formatNumber(value) + " trips"),
  });

  const pointColors = speeds.map((v, i) => (i === slow ? accent : data));
  const pointSizes = speeds.map((v, i) => (i === slow ? 6 : 0));
  drawChart("chart-speed", {
    type: "line",
    data: { labels: labels, datasets: [{ label: "Average speed (km/h)", data: speeds,
      borderColor: data, borderWidth: 2.5, tension: 0.35,
      fill: true,
      backgroundColor: context => verticalGradient(context, fade(data, 0), fade(data, 0.28)),
      pointBackgroundColor: pointColors, pointBorderColor: cssVar("--panel"), pointBorderWidth: 2,
      pointRadius: pointSizes, pointHoverRadius: 6 }] },
    options: baseOptions(value => value + " km/h", false),
  });
}

function drawDistance(rows) {
  const data = cssVar("--data");
  const soft = cssVar("--data-soft");
  drawChart("chart-distance", {
    type: "bar",
    data: { labels: rows.map(r => r.band), datasets: [{ label: "Trips", data: rows.map(r => r.trips),
      backgroundColor: context => verticalGradient(context, soft, data),
      borderRadius: 6, borderSkipped: "start", barPercentage: 0.72 }] },
    options: baseOptions((value, index) =>
      formatNumber(value) + " trips, " + rows[index].avg_duration_min + " min on average"),
  });
  if (charts["chart-distance"]) {
    charts["chart-distance"].options.scales.x.ticks.autoSkip = false;
    charts["chart-distance"].update();
  }
}

// ---------------------------------------------------------------
// Heatmap: 7 days x 24 hours
// ---------------------------------------------------------------
function drawHeatmap(rows) {
  const table = document.getElementById("heatmap");
  const isSpeed = heatmapMeasure === "avg_speed_kmh";

  // Put the values in a 7 x 24 grid
  const grid = [];
  for (let d = 0; d < 7; d++) grid.push(new Array(24).fill(null));
  let low = Infinity, high = -Infinity, peakDay = 0, peakHour = 0;
  rows.forEach(cell => {
    const value = cell[heatmapMeasure];
    grid[cell.weekday][cell.hour] = cell;
    if (value < low) low = value;
    if (value > high) { high = value; peakDay = cell.weekday; peakHour = cell.hour; }
  });
  // For speed, the cell worth pointing at is the slowest one
  if (isSpeed) {
    rows.forEach(cell => {
      if (cell.avg_speed_kmh === low) { peakDay = cell.weekday; peakHour = cell.hour; }
    });
  }

  let html = '<colgroup><col class="day">' + "<col>".repeat(24) + "</colgroup><thead><tr><th></th>";
  for (let h = 0; h < 24; h++) html += "<th>" + (h % 3 === 0 ? hourLabel(h) : "") + "</th>";
  html += "</tr></thead><tbody>";
  for (let d = 0; d < 7; d++) {
    html += "<tr><th>" + SHORT_DAYS[d] + "</th>";
    for (let h = 0; h < 24; h++) {
      const cell = grid[d][h];
      if (!cell) { html += '<td style="background:var(--panel-2)"></td>'; continue; }
      const value = cell[heatmapMeasure];
      const t = high > low ? (value - low) / (high - low) : 0.5;
      // for speed, strong colour means slow, so flip the scale
      const color = heatScale(isSpeed ? 1 - t : t);
      const tip = WEEKDAYS[d] + " " + hourLabel(h) + ": " + formatNumber(cell.trips) + " trips, " +
        cell.avg_speed_kmh + " km/h";
      const peak = d === peakDay && h === peakHour ? ' class="peak"' : "";
      html += "<td" + peak + ' style="background:' + color + '" title="' + tip + '" aria-label="' + tip + '"></td>';
    }
    html += "</tr>";
  }
  table.innerHTML = html + "</tbody>";

  const title = document.getElementById("heatmap-title");
  document.querySelector(".scale-bar").classList.toggle("flip", isSpeed);
  if (!rows.length) {
    title.textContent = "The week at a glance";
    document.getElementById("scale-low").textContent = "";
    document.getElementById("scale-high").textContent = "No trips match these filters.";
    return;
  }
  if (isSpeed) {
    title.textContent = "Slowest traffic: " + WEEKDAYS[peakDay] + " at " + hourLabel(peakHour) + ", " + low + " km/h";
  } else {
    title.textContent = "Busiest hour of the week: " + WEEKDAYS[peakDay] + " at " + hourLabel(peakHour);
  }
  document.getElementById("scale-low").textContent = isSpeed ? high + " km/h (fast)" : formatNumber(low) + " trips";
  document.getElementById("scale-high").textContent = isSpeed ? low + " km/h (slow)" : formatNumber(high) + " trips";
}

// ---------------------------------------------------------------
// Pickup density map, drawn on a canvas
// ---------------------------------------------------------------
const MAP = { minLon: -74.08, maxLon: -73.72, minLat: 40.57, maxLat: 40.90 };

function toPixel(lon, lat, canvas) {
  const x = (lon - MAP.minLon) / (MAP.maxLon - MAP.minLon) * canvas.width;
  const y = (MAP.maxLat - lat) / (MAP.maxLat - MAP.minLat) * canvas.height;
  return [x, y];
}

function drawMap(cells) {
  const canvas = document.getElementById("map");
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = cssVar("--map-bg");
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  mapCells = {};
  let max = 1;
  cells.forEach(c => { if (c.trips > max) max = c.trips; });

  // one small square per 200 m block; the size matches the block on screen
  const cellWidth = 0.0025 / (MAP.maxLon - MAP.minLon) * canvas.width;
  const cellHeight = 0.0025 / (MAP.maxLat - MAP.minLat) * canvas.height;
  cells.forEach(c => {
    mapCells[c.lon.toFixed(4) + "," + c.lat.toFixed(4)] = c.trips;
    const [x, y] = toPixel(c.lon, c.lat, canvas);
    // log scale: a block with 10 pickups still shows next to one with 20,000
    const t = Math.log(c.trips + 1) / Math.log(max + 1);
    ctx.fillStyle = lightScale(t);
    ctx.fillRect(x - cellWidth / 2, y - cellHeight / 2, cellWidth + 0.5, cellHeight + 0.5);
  });

  // area names, each with its area marker
  const labels = [
    ["Manhattan", -74.065, 40.775, 1], ["Brooklyn", -73.99, 40.62, 2], ["Queens", -73.86, 40.72, 3],
    ["Bronx", -73.88, 40.87, 4], ["JFK Airport", -73.80, 40.62, 6], ["LaGuardia", -73.86, 40.80, 7],
  ];
  labels.forEach(([name, lon, lat, zoneId]) => {
    const [x, y] = toPixel(lon, lat, canvas);
    const code = ZONE_CODES[zoneId];
    ctx.font = "700 11px 'Public Sans', sans-serif";
    const width = Math.max(24, ctx.measureText(code).width + 12);
    ctx.fillStyle = zoneColor(zoneId);
    ctx.beginPath();
    ctx.roundRect(x - width - 6, y - 18, width, 24, 12);
    ctx.fill();
    ctx.fillStyle = [3, 4, 5].includes(zoneId) ? "#111111" : "#ffffff";
    ctx.textAlign = "center";
    ctx.fillText(code, x - 6 - width / 2, y - 2);
    ctx.textAlign = "left";
    ctx.font = "600 20px 'Barlow Condensed', sans-serif";
    ctx.fillStyle = "#d3d9de";
    ctx.fillText(name, x, y);
  });
}

function showMapTip(event) {
  const canvas = event.target;
  const box = canvas.getBoundingClientRect();
  const x = (event.clientX - box.left) / box.width * canvas.width;
  const y = (event.clientY - box.top) / box.height * canvas.height;
  const lon = MAP.minLon + x / canvas.width * (MAP.maxLon - MAP.minLon);
  const lat = MAP.maxLat - y / canvas.height * (MAP.maxLat - MAP.minLat);
  const key = (Math.round(lon / 0.0025) * 0.0025).toFixed(4) + "," + (Math.round(lat / 0.0025) * 0.0025).toFixed(4);
  const tip = document.getElementById("map-tip");
  const trips = mapCells[key];
  if (!trips) { tip.hidden = true; return; }
  tip.textContent = formatNumber(trips) + " pickups near " + lat.toFixed(3) + ", " + lon.toFixed(3);
  tip.style.left = (event.clientX - box.left + 14) + "px";
  tip.style.top = (event.clientY - box.top + 14) + "px";
  tip.hidden = false;
}

// ---------------------------------------------------------------
// Busiest routes between areas
// ---------------------------------------------------------------
function drawRoutes(rows) {
  const body = document.querySelector("#routes tbody");
  if (!rows.length) { body.innerHTML = '<tr><td colspan="5">No trips match these filters.</td></tr>'; return; }
  const total = latest.summary.trips || 1;
  const biggest = rows[0].trips;
  body.innerHTML = rows.map(r => {
    const share = r.trips / total * 100;
    return '<tr data-from="' + r.pickup_zone + '" data-to="' + r.dropoff_zone + '">' +
      '<td><span class="route-name">' + placeHTML(r.pickup_zone) + '<span class="arrow" aria-label="to"></span>' + placeHTML(r.dropoff_zone) + "</span></td>" +
      "<td>" + formatNumber(r.trips) + "</td>" +
      '<td><span class="share"><i style="width:' + Math.max(3, r.trips / biggest * 160) + 'px"></i>' + share.toFixed(1) + "%</span></td>" +
      "<td>" + r.avg_duration_min.toFixed(1) + "</td>" +
      "<td>" + r.avg_speed_kmh.toFixed(1) + "</td></tr>";
  }).join("");

  // clicking a route filters the whole dashboard to it and opens its trips
  body.querySelectorAll("tr").forEach(row => {
    row.addEventListener("click", () => {
      document.getElementById("pickup_zone").value = zonesByName[row.dataset.from];
      document.getElementById("dropoff_zone").value = zonesByName[row.dataset.to];
      syncZonePicker("pickup_zone");
      syncZonePicker("dropoff_zone");
      readFilters();
      page = 1;
      loadAll();
      showTab("trips");
    });
  });
}

// ---------------------------------------------------------------
// Trips table with sorting and pages
// ---------------------------------------------------------------
async function loadTrips() {
  setLoading("trips", true);
  const data = await getJSON("/trips", { sort: sortColumn, order: sortOrder, page: page, limit: 25 });
  totalTrips = data.total;
  const body = document.querySelector("#trips tbody");

  if (!data.trips.length) {
    body.innerHTML = '<tr><td colspan="7">No trips match these filters.</td></tr>';
  } else {
    body.innerHTML = data.trips.map(t =>
      '<tr data-id="' + t.trip_id + '">' +
      "<td>" + t.pickup_datetime + "</td>" +
      "<td>" + placeHTML(t.pickup_zone) + "</td>" +
      "<td>" + placeHTML(t.dropoff_zone) + "</td>" +
      "<td>" + t.passenger_count + "</td>" +
      "<td>" + t.distance_km.toFixed(2) + "</td>" +
      "<td>" + (t.trip_duration_s / 60).toFixed(1) + "</td>" +
      "<td>" + t.speed_kmh.toFixed(1) + "</td></tr>"
    ).join("");
    body.querySelectorAll("tr").forEach(row => {
      row.addEventListener("click", () => showDetail(row.dataset.id));
    });
  }

  const pages = Math.max(1, Math.ceil(totalTrips / 25));
  document.getElementById("page-info").textContent =
    "Page " + formatNumber(page) + " of " + formatNumber(pages) + " (" + formatNumber(totalTrips) + " trips)";
  document.getElementById("prev").disabled = page <= 1;
  document.getElementById("next").disabled = page >= pages;

  document.querySelectorAll(".trips th button").forEach(button => {
    button.classList.toggle("sorted", button.dataset.sort === sortColumn);
    button.classList.toggle("asc", button.dataset.sort === sortColumn && sortOrder === "asc");
  });
  setLoading("trips", false);
}

// ---------------------------------------------------------------
// Detail view for one trip
// ---------------------------------------------------------------
async function showDetail(tripId) {
  const response = await fetch(API + "/trips/" + encodeURIComponent(tripId));
  const t = await response.json();
  const fields = [
    ["Vendor", t.vendor_name],
    ["Pickup", t.pickup_datetime + " (" + WEEKDAYS[t.pickup_weekday] + ", " + t.time_of_day + ")"],
    ["Dropoff", t.dropoff_datetime],
    ["From", t.pickup_latitude + ", " + t.pickup_longitude],
    ["To", t.dropoff_latitude + ", " + t.dropoff_longitude],
    ["Passengers", t.passenger_count],
    ["Duration", (t.trip_duration_s / 60).toFixed(1) + " minutes (" + t.trip_duration_s + " s)"],
    ["Distance", t.distance_km + " km in a straight line"],
    ["Average speed", t.speed_kmh + " km/h"],
    ["Sent later", t.store_and_fwd_flag === "Y" ? "Yes, stored in the taxi without signal" : "No"],
  ];
  document.getElementById("detail-title").textContent = "Trip " + t.trip_id;
  const route = document.getElementById("detail-route");
  route.style.setProperty("--from", "var(--zone-" + zonesByName[t.pickup_zone] + ")");
  route.style.setProperty("--to", "var(--zone-" + zonesByName[t.dropoff_zone] + ")");
  route.innerHTML = placeHTML(t.pickup_zone) + '<span class="line"></span>' + placeHTML(t.dropoff_zone);
  document.getElementById("detail-body").innerHTML =
    fields.map(f => "<dt>" + f[0] + "</dt><dd>" + f[1] + "</dd>").join("");
  document.getElementById("detail-map").href =
    "https://www.openstreetmap.org/directions?route=" + t.pickup_latitude + "%2C" + t.pickup_longitude +
    "%3B" + t.dropoff_latitude + "%2C" + t.dropoff_longitude;
  document.getElementById("detail").showModal();
}

// ---------------------------------------------------------------
// Cleaning report
// ---------------------------------------------------------------
async function loadCleaning() {
  const data = await getJSON("/cleaning");
  let excluded = 0;
  data.excluded.forEach(r => { excluded += r.records; });
  document.getElementById("cleaning-info").textContent =
    formatNumber(data.kept) + " trips kept, " + formatNumber(excluded) + " raw records excluded (" +
    (excluded / (data.kept + excluded) * 100).toFixed(2) + "%). Every excluded record is listed in pipeline/excluded_records.log.";
  document.querySelector("#cleaning tbody").innerHTML = data.excluded.map(r =>
    "<tr><td>" + r.description + "</td><td>" + formatNumber(r.records) + "</td></tr>"
  ).join("");
}

// ---------------------------------------------------------------
// Unusual speeds (Deborah's speed_outliers algorithm, through /api/outliers/speed)
// ---------------------------------------------------------------
async function loadOutliers() {
  outliersStale = false;
  setLoading("outliers-panel", true);
  const data = await getJSON("/outliers/speed");
  setLoading("outliers-panel", false);
  const stats = document.getElementById("outlier-stats");
  const body = document.querySelector("#outliers tbody");

  if (!data.trips) {
    stats.innerHTML = "";
    body.innerHTML = '<tr><td colspan="3">No trips match these filters.</td></tr>';
    return;
  }

  const items = [
    ["Normal range", Math.max(0, data.lower_fence) + " to " + data.upper_fence + " km/h"],
    ["Middle half of trips", data.q1 + " to " + data.q3 + " km/h"],
    ["Unusually fast", formatNumber(data.fast_outliers)],
    ["Unusually slow", formatNumber(data.slow_outliers)],
  ];
  stats.innerHTML = items.map(item => "<div><dt>" + item[0] + "</dt><dd>" + item[1] + "</dd></div>").join("");
  document.getElementById("outliers-title").textContent =
    formatNumber(data.fast_outliers) + " trips ran faster than " + data.upper_fence + " km/h";

  if (!data.fastest.length) {
    body.innerHTML = '<tr><td colspan="3">No unusually fast trips for these filters.</td></tr>';
    return;
  }
  body.innerHTML = data.fastest.map(t =>
    '<tr data-id="' + t.trip_id + '">' +
    "<td>" + t.pickup_datetime + "</td>" +
    '<td><span class="route-name">' + placeHTML(t.pickup_zone) + '<span class="arrow" aria-label="to"></span>' + placeHTML(t.dropoff_zone) + "</span></td>" +
    "<td>" + t.speed_kmh.toFixed(1) + "</td></tr>"
  ).join("");
  body.querySelectorAll("tr").forEach(row => {
    row.addEventListener("click", () => showDetail(row.dataset.id));
  });
}

setup();
