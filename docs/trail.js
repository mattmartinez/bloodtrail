const byId = (id) => document.getElementById(id);
const embedded = byId("receipts");
const initialReport = embedded ? JSON.parse(embedded.textContent) : sampleReport;
const flow = new BloodFlow(byId("scene"));
const labels = {
  new: "New",
  surged: "Surge",
  quiet: "Quiet",
  shifted: "Shift",
  mixed: "Mixed",
  stable: "Stable",
};
const number = (value) => value.toLocaleString("en-US");
const nameOf = (group) => group.service || "Unknown service";
const timestamp = (group) => group.onset_ts || group.event_ts;
const millis = (group) => Date.parse(timestamp(group));
const basename = (path) => path.split(/[\\/]/).pop();
const countText = (n, word) => number(n) + " " + word + (n === 1 ? "" : "s");
const perPage = 6;
const firstLabel = () => (first === groups[0] ? "First change" : "First pick");
const byTime = (g) => (Number.isFinite(millis(g)) ? millis(g) : Infinity);
let report,
  groups,
  index,
  first,
  listMode = false,
  page = -1;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function note(id, text) {
  const node = byId(id);
  node.textContent = text;
  node.hidden = !text;
}

function clock(ts) {
  return Number.isFinite(Date.parse(ts)) ? new Date(ts).toISOString().slice(11, 19) : "No time";
}

function day(ts) {
  return new Date(ts).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

function caption(g) {
  if (!first || first === g || !Number.isFinite(millis(first)) || !Number.isFinite(millis(g)))
    return clock(timestamp(g));
  if (Math.floor(groups.indexOf(first) / perPage) !== page) return clock(timestamp(g));
  const diff = (millis(g) - millis(first)) / 1000;
  const secs = Math.round(Math.abs(diff));
  if (secs === 0 && diff !== 0) return (diff < 0 ? "−" : "+") + "<1s";
  return (diff < 0 ? "−" : "+") + (secs >= 60 ? Math.floor(secs / 60) + "m " : "") + (secs % 60) + "s";
}

function valid(data) {
  const str = (v) => typeof v === "string";
  const count = (v) => Number.isSafeInteger(v) && v >= 0;
  const textFields = (obj, keys) => keys.every((key) => obj[key] === undefined || str(obj[key]));
  return (
    str(data?.schema_version) &&
    /^bloodtrail\/v0\.\d+$/.test(data?.schema_version) &&
    str(data.summary?.status) &&
    str(data.summary.first_changed_id) &&
    textFields(data.summary, ["incident_start_ts", "incident_end_ts", "status_reason"]) &&
    count(data.summary.omitted_by_top) &&
    Number.isFinite(data.summary.bin_secs) &&
    (data.summary.clear_change == null || typeof data.summary.clear_change === "boolean") &&
    Array.isArray(data.service_volumes) &&
    data.service_volumes.every((v) => str(v?.service)) &&
    Array.isArray(data.files) &&
    data.files.every((f) => count(f?.total_lines) && str(f.path) && Number.isFinite(f.window_secs)) &&
    Array.isArray(data.groups) &&
    data.groups.every(
      (g) =>
        str(g?.id) &&
        str(g.service) &&
        str(g.bucket) &&
        Object.hasOwn(labels, g.bucket) &&
        count(g.event_line) &&
        textFields(g, [
          "event_ts",
          "onset_ts",
          "level",
          "shift",
          "sample_message",
          "silence_caveat",
          "failing_lines_share",
        ]) &&
        count(g.base_count) &&
        count(g.inc_count) &&
        str(g.template) &&
        Number.isFinite(g.base_rate_per_min) &&
        Number.isFinite(g.inc_rate_per_min) &&
        Array.isArray(g.time_bins) &&
        g.time_bins.every(count) &&
        Array.isArray(g.sample_lines) &&
        g.sample_lines.every((l) => str(l?.source) && count(l.line_no) && str(l.excerpt)),
    )
  );
}

function load(data) {
  if (!valid(data)) throw new Error("Choose JSON from bloodtrail --receipts-out.");
  report = data;
  const s = report.summary;
  groups = report.groups.slice().sort((a, b) => byTime(a) - byTime(b));
  first = s.status === "ok" && s.clear_change ? groups.find((g) => g.id === s.first_changed_id) : null;
  index = Math.max(groups.indexOf(first), 0);
  byId("origin").hidden = report !== initialReport;
  byId("reset").hidden = report === initialReport;
  note("error", "");
  renderContext(report);
  renderNotices(s);
  byId("inspector").hidden = byId("bar").hidden = !groups.length;
  byId("prev").disabled = byId("next").disabled = groups.length < 2;
  byId("rows").replaceChildren();
  byId("evidence").hidden = true;
  byId("evidence").querySelector("details").open = false;
  view(false);
}

function renderContext({ summary: s, files, service_volumes }) {
  const start = s.incident_start_ts,
    end = s.incident_end_ts;
  if (Number.isFinite(Date.parse(start)) && Number.isFinite(Date.parse(end))) {
    byId("date").textContent = day(start);
    byId("window").textContent =
      clock(start) + " to " + (day(start) === day(end) ? "" : day(end) + " ") + clock(end) + " UTC";
  } else {
    byId("date").textContent = "No window times";
    byId("window").textContent = "";
  }
  const stats = byId("stats");
  stats.replaceChildren();
  const services = new Set(service_volumes.map((v) => v.service).filter(Boolean));
  const totals = [
    [services.size, "service"],
    [groups.length, groups.some((g) => ["stable", "mixed"].includes(g.bucket)) ? "receipt" : "change"],
    [files.reduce((n, f) => n + f.total_lines, 0), "line"],
  ];
  for (const [n, label] of totals) {
    if (!n && label === "service") continue;
    const stat = el("span");
    stat.append(el("b", number(n)), " " + label + (n === 1 ? "" : "s"));
    stats.append(stat);
  }
}

function renderNotices(s) {
  const notices = [];
  if (s.status !== "ok") notices.push(s.status.replaceAll("_", " ") + ". " + (s.status_reason || ""));
  else if (s.clear_change === false)
    notices.push("No clear change. Check the window and other signals.");
  else if (s.clear_change == null) notices.push("This report has no evidence threshold.");
  if (first && index > 0)
    notices.push("Bloodtrail ranks " + first.id + " first. Some receipts have earlier timestamps.");
  if (s.change_predates_window) notices.push("The change may predate this window.");
  if (s.omitted_by_top) notices.push(countText(s.omitted_by_top, "change") + " omitted by --top.");
  if (!groups.length) notices.push("No receipts to display.");
  note("notice", notices.join(" "));
}

function select(i) {
  if (!groups.length) return;
  index = (i + groups.length) % groups.length;
  if (!listMode && Math.floor(index / perPage) !== page) drawTrail();
  const container = byId(listMode ? "rows" : "markers");
  for (const button of container.children)
    button.setAttribute("aria-pressed", Number(button.dataset.index) === index);
  if (listMode) {
    const row = container.children[index];
    if (
      row.offsetTop - container.offsetTop < container.scrollTop ||
      row.offsetTop - container.offsetTop + row.offsetHeight >
        container.scrollTop + container.clientHeight
    )
      container.scrollTop = row.offsetTop - container.offsetTop - container.clientHeight / 2;
  }
  renderDetails(groups[index]);
}

function renderDetails(g) {
  byId("receipt").textContent = g.id;
  byId("service").textContent = nameOf(g);
  byId("kind").textContent = labels[g.bucket] + (g.level ? " · " + g.level : "");
  byId("message").textContent = g.shift || g.sample_message || g.template;
  byId("base").textContent = number(g.base_count);
  byId("incident").textContent = number(g.inc_count);
  renderBins(g.time_bins);
  const source = g.sample_lines[0];
  const incident = report.files.find((f) => f.role === "incident");
  const rates =
    report.files.length > 2 ||
    report.files.some((f) => Math.abs(f.window_secs - incident?.window_secs) > 1);
  const compareRates = rates && g.event !== "pod_started";
  note("base-rate", compareRates ? number(g.base_rate_per_min) + " per min" : "");
  note("inc-rate", compareRates ? number(g.inc_rate_per_min) + " per min" : "");
  const location =
    g.event_line && incident
      ? basename(incident.path) + ":" + g.event_line
      : source
        ? basename(source.source) + ":" + source.line_no
        : "No source line";
  byId("line").textContent = location;
  const label = g.onset_ts && g.onset_ts !== g.event_ts ? "Estimated onset " : "";
  byId("clock").textContent = Number.isFinite(millis(g)) ? label + clock(timestamp(g)) + " UTC" : "";
  note("caveat", g.silence_caveat || (g.bucket === "mixed" ? "The baselines disagree." : ""));
  renderEvidence();
}

function renderBins(counts) {
  const bins = byId("bins");
  bins.hidden = !counts.length || counts.length > 60;
  bins.replaceChildren();
  if (!bins.hidden) {
    const high = Math.max(1, ...counts);
    for (const v of counts) {
      const bar = el("i", null, v ? "" : "zero");
      bar.style.height = (100 * v) / high + "%";
      bins.append(bar);
    }
    bins.setAttribute("role", "img");
    bins.title = "Incident counts per " + report.summary.bin_secs + "s interval · " + counts.join(", ");
    bins.setAttribute("aria-label", bins.title);
  }
}

function renderEvidence() {
  const g = groups[index];
  const open = !byId("evidence").hidden;
  byId("expand").setAttribute("aria-expanded", open);
  byId("expand").querySelector("span").textContent = open ? "Hide receipt" : "View receipt";
  const samples = byId("samples");
  samples.replaceChildren();
  byId("raw").textContent = "";
  if (!open) return;
  if (g.onset_ts && g.event_ts && g.onset_ts !== g.event_ts)
    samples.append(el("p", "Event at " + g.event_ts + ". Estimated onset at " + g.onset_ts + "."));
  if (g.failing_lines_share) samples.append(el("p", g.failing_lines_share));
  for (const line of g.sample_lines) {
    samples.append(el("p", "Sample · " + line.source + ":" + line.line_no), el("pre", line.excerpt));
  }
  byId("raw").textContent = JSON.stringify(g, null, 2);
}

function buttonFor(i, cls) {
  const g = groups[i];
  const button = el("button", null, cls);
  button.dataset.index = i;
  button.setAttribute("aria-pressed", i === index);
  button.title = nameOf(g) + " · " + clock(timestamp(g)) + " · " + labels[g.bucket] + " · " + g.id;
  button.setAttribute("aria-label", (g === first ? firstLabel() + " · " : "") + button.title);
  button.addEventListener("click", () => select(i));
  return button;
}

function drawTrail() {
  if (listMode || !groups.length) return;
  page = Math.floor(index / perPage);
  const start = page * perPage;
  const batch = groups.slice(start, start + perPage);
  const points = flow.draw(batch.map((g) => ({ first: g === first, bucket: g.bucket })));
  const markers = byId("markers");
  const focused = markers.contains(document.activeElement);
  markers.replaceChildren();
  points.forEach(({ left, top, size }, i) => {
    const g = batch[i];
    const marker = buttonFor(i + start, "mark" + (i % 2 ? " below" : ""));
    marker.style.left = left + "px";
    marker.style.top = top + "px";
    marker.style.setProperty("--diameter", size + "px");
    const label = el("span", null, "caption");
    label.append(el("time", caption(g)), el("strong", nameOf(g)));
    marker.append(label);
    markers.append(marker);
  });
  if (focused) markers.children[index - start].focus({ preventScroll: true });
  const legend = byId("legend");
  legend.replaceChildren();
  const keys = [];
  if (batch.includes(first)) keys.push(["first", firstLabel()]);
  for (const key of Object.keys(labels)) {
    if (batch.some((g) => g.bucket === key)) keys.push([key, labels[key]]);
  }
  for (const [key, text] of keys) {
    const item = el("span", null, "key");
    item.append(el("i", null, key), text);
    legend.append(item);
  }
  if (groups.length > perPage)
    legend.append(el("span", start + 1 + " to " + (start + batch.length) + " of " + groups.length));
}

function drawList() {
  byId("legend").textContent = "Receipts in time order";
  const rows = byId("rows");
  if (rows.childElementCount) return;
  groups.forEach((g, i) => {
    const row = buttonFor(i, "row");
    row.append(
      el("time", clock(timestamp(g))),
      el("span", g.id),
      el("strong", nameOf(g) + (first === g ? " · " + firstLabel() : "")),
      el("span", labels[g.bucket]),
      el("span", countText(g.inc_count, "hit")),
    );
    rows.append(row);
  });
}

function view(showList) {
  listMode = showList;
  byId("scene").hidden = byId("motion").hidden = showList || !groups.length;
  byId("rows").hidden = !showList;
  const mode = byId("mode");
  mode.classList.toggle("table", showList);
  mode.title = showList ? "Trail view" : "List view";
  mode.setAttribute("aria-label", mode.title);
  mode.querySelector("span").textContent = mode.title;
  page = -1;
  if (showList || !groups.length) flow.schedule();
  if (showList) drawList();
  select(index);
}

function setMotion(playing) {
  const btn = byId("motion");
  btn.classList.toggle("still", !playing);
  btn.title = playing ? "Pause motion" : "Play motion";
  btn.setAttribute("aria-label", btn.title);
  flow.setPlaying(playing);
}

byId("motion").onclick = () => setMotion(!flow.playing);
byId("mode").onclick = () => view(!listMode);
byId("prev").onclick = () => select(index - 1);
byId("next").onclick = () => select(index + 1);
byId("expand").onclick = () => {
  byId("evidence").hidden = !byId("evidence").hidden;
  renderEvidence();
};
document.addEventListener("keydown", (e) => {
  if (e.altKey || e.metaKey || e.ctrlKey || !groups.length) return;
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  e.preventDefault();
  const moveFocus = e.target.matches(".mark,.row");
  select(index + (e.key === "ArrowLeft" ? -1 : 1));
  if (moveFocus)
    byId(listMode ? "rows" : "markers")
      .querySelector("[aria-pressed=true]")
      .focus({ preventScroll: true });
});
byId("open").onclick = () => byId("file").click();
byId("origin").append(embedded ? "Incident" : "Sample", el("span", embedded ? "report" : "incident"));
byId("reset").textContent = embedded ? "Restore report" : "Load sample";
byId("reset").onclick = () => load(initialReport);
byId("file").onchange = async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  event.target.value = "";
  try {
    load(JSON.parse(await file.text()));
  } catch {
    note(
      "error",
      "Could not open " +
        file.name +
        ". Choose a Bloodtrail receipts JSON file. The previous report is still displayed.",
    );
  }
};
const reduce = matchMedia("(prefers-reduced-motion: reduce)");
reduce.addEventListener("change", () => setMotion(!reduce.matches));
setMotion(!reduce.matches);
load(initialReport);
new ResizeObserver(() => drawTrail()).observe(byId("scene"));
