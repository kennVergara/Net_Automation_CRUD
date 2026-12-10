// app.js - talks to the Flask API (/api/meta, /api/status, /api/run)
const $ = (s) => document.querySelector(s);
const GROUPS = [["create", "Create"], ["read", "Read"], ["update", "Update"], ["delete", "Delete"]];
const state = { meta: null, group: "read", action: null, picked: new Set(), vals: {}, online: {}, log: [] };
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fieldsOf = () => state.meta.actions[state.action].fields;
const MGMT = ["gigabitethernet0/0", "gi0/0", "g0/0"];

// Same rules as the server, so mistakes are caught before anything is sent.
const octet = "(25[0-5]|2[0-4]\\d|1?\\d?\\d)";
const RULES = {
  ip: (v) => new RegExp(`^${octet}(\\.${octet}){3}$`).test(v), number: (v) => /^\d{1,4}$/.test(v),
  interface: (v) => /^[A-Za-z]+ ?\d+(\/\d+)*$/.test(v), username: (v) => /^[A-Za-z0-9_-]{1,32}$/.test(v),
  password: (v) => /^\S{1,64}$/.test(v), text: (v) => /^[^\r\n]{1,100}$/.test(v), state: (v) => ["up", "down"].includes(v),
};
const HELP = {
  ip: "Example: 10.10.10.1", number: "Digits only, up to 4", interface: "Example: Loopback10 or GigabitEthernet0/1",
  username: "Letters, digits, - and _ (max 32)", password: "No spaces (max 64)", text: "One line, up to 100 characters", state: ""
};

function entries() {
  return fieldsOf().flatMap((f) => (f.per_device ? [...state.picked] : [null]).map((dev) =>
    ({ f, dev, key: dev ? `${f.name}:${dev}` : f.name })));
}
const val = (e) => String(state.vals[e.key] ?? e.f.default).trim();

async function init() {
  state.meta = await (await fetch("/api/meta")).json();
  state.meta.devices.forEach((d) => state.picked.add(d.name));
  renderDevices(); selectGroup("read"); refreshStatus();
}

async function refreshStatus() {
  state.online = {}; renderDevices();
  try { state.online = await (await fetch("/api/status")).json(); } catch (e) { /* leave as unknown */ }
  renderDevices();
}

function renderDevices() {
  $("#devices").innerHTML = state.meta.devices.map((d) => {
    const s = d.name in state.online ? (state.online[d.name] ? "up" : "down") : "check";
    const text = { up: "Online", down: "Unreachable", check: "Checking" }[s];
    return `<label class="dev"><input type="checkbox" value="${esc(d.name)}"${state.picked.has(d.name) ? " checked" : ""}>` +
      `<span class="dname">${esc(d.name)}</span><span class="dip">${esc(d.host)}</span>` +
      `<span class="st"><span class="led ${s}"></span>${text}</span></label>`;
  }).join("");
}

function selectGroup(group) {
  state.group = group;
  state.action = Object.keys(state.meta.actions).find((k) => state.meta.actions[k].group === group);
  $("#tabs").innerHTML = GROUPS.map(([g, label]) =>
    `<button role="tab" data-g="${g}" aria-selected="${g === group}">${label}</button>`).join("");
  renderActions(); renderForm();
}

function renderActions() {
  $("#actions").innerHTML = Object.entries(state.meta.actions).filter(([, a]) => a.group === state.group)
    .map(([key, a]) => `<label class="act"><input type="radio" name="action" value="${key}"` +
      `${key === state.action ? " checked" : ""}>${esc(a.label)}</label>`).join("");
}

function renderForm() {
  const html = entries().map(({ f, dev, key }) => {
    const value = state.vals[key] ?? f.default;
    const label = dev ? `${f.label} on ${dev}` : f.label;
    const input = f.kind === "state"
      ? `<select data-key="${key}"><option value="down"${value === "down" ? " selected" : ""}>Shut down</option>` +
      `<option value="up"${value === "up" ? " selected" : ""}>Enable (no shutdown)</option></select>`
      : `<input data-key="${key}" data-kind="${f.kind}" type="${f.kind === "password" ? "password" : "text"}" value="${esc(value)}" placeholder="${esc(HELP[f.kind])}">`;
    return `<label class="f">${esc(label)}${input}<span class="err" data-err="${key}"></span></label>`;
  });
  $("#form").innerHTML = html.length ? html.join("") : '<p class="none">This action needs no extra details.</p>';
  refreshChecks();
}

// Validates inputs, updates the command preview and decides whether Run is allowed.
function refreshChecks() {
  let problem = state.picked.size ? "" : "Choose at least one device.";
  const first = [...state.picked][0];
  const values = {};
  entries().forEach((e) => {
    const v = val(e), bad = !RULES[e.f.kind](v), shown = v !== "" && bad;
    const input = document.querySelector(`[data-key="${CSS.escape(e.key)}"]`);
    if (input && input.tagName === "INPUT") input.setAttribute("aria-invalid", shown);
    const err = document.querySelector(`[data-err="${CSS.escape(e.key)}"]`);
    if (err) err.textContent = shown ? HELP[e.f.kind] : "";
    if (bad && !problem) problem = "Complete the fields above.";
    if (!e.dev || e.dev === first) values[e.f.name] = v;
  });
  const iface = (values.interface || "").replace(/ /g, "").toLowerCase();
  const risky = state.action === "update_interface_ip" || (state.action === "set_interface_state" && values.state === "down");
  if (risky && MGMT.includes(iface)) problem = "Gi0/0 is the management link. Changing it would cut off this tool.";
  const cli = state.meta.actions[state.action].cli.map((l) => l.replace(/\{(\w+)\}/g, (m, n) => values[n] || `<${n}>`));
  $("#preview").textContent = cli.join("\n");
  $("#run").disabled = Boolean(problem);
  $("#why").textContent = problem;
}

function collect() {
  const params = {}, per_device = {};
  entries().forEach((e) => {
    if (e.dev) (per_device[e.dev] ??= {})[e.f.name] = val(e); else params[e.f.name] = val(e);
  });
  return { action: state.action, devices: [...state.picked], params, per_device };
}

function addLog(label, devices, ok) {
  state.log.unshift({ t: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }), label, devices, ok });
  $("#log").innerHTML = state.log.slice(0, 6).map((l) =>
    `<li class="${l.ok ? "" : "bad"}"><b>${esc(l.t)}</b> ${esc(l.label)} on ${esc(l.devices.join(", "))}: ${l.ok ? "done" : "needs attention"}</li>`).join("");
}

async function run(confirmed) {
  const request = collect(), label = state.meta.actions[state.action].label;
  $("#run").disabled = true;
  $("#results").innerHTML = `<p class="msg">Running on ${esc(request.devices.join(", "))}. Each device can take a few seconds.</p>`;
  let ok = false;
  try {
    const res = await fetch("/api/run", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...request, confirmed })
    });
    const data = await res.json();
    if (data.error) { $("#results").innerHTML = `<p class="msg err">${esc(data.error)}</p>`; }
    else {
      ok = true;
      $("#results").innerHTML = data.results.map((r) => {
        const bad = /refused|rejected|timed out|failed|error|invalid/i.test(r.output);
        ok = ok && !bad;
        return `<div class="card${bad ? " bad" : ""}"><h3>${esc(r.device)}<span>${bad ? "Needs attention" : "Done"}</span></h3><pre>${esc(r.output)}</pre></div>`;
      }).join("");
    }
  } catch (e) {
    $("#results").innerHTML = '<p class="msg err">Could not reach the app. Is python app.py still running in the terminal?</p>';
  }
  addLog(label, request.devices, ok);
  refreshChecks(); refreshStatus();
}

function start() {
  if ($("#run").disabled) return;
  if (state.group !== "delete") return run(false);
  const dlg = $("#confirm");
  $("#confirmText").textContent = `${state.meta.actions[state.action].label} on ${[...state.picked].join(", ")}. The change is saved to the device.`;
  $("#confirmCmds").textContent = $("#preview").textContent;
  dlg.returnValue = "";
  dlg.showModal();
  dlg.addEventListener("close", () => dlg.returnValue === "ok" && run(true), { once: true });
}

$("#tabs").addEventListener("click", (e) => e.target.dataset.g && selectGroup(e.target.dataset.g));
$("#actions").addEventListener("change", (e) => { state.action = e.target.value; renderActions(); renderForm(); });
$("#form").addEventListener("input", (e) => { state.vals[e.target.dataset.key] = e.target.value; refreshChecks(); });
$("#devices").addEventListener("change", (e) => {
  e.target.checked ? state.picked.add(e.target.value) : state.picked.delete(e.target.value); renderForm();
});
$("#all").addEventListener("click", () => { state.meta.devices.forEach((d) => state.picked.add(d.name)); renderDevices(); renderForm(); });
$("#none").addEventListener("click", () => { state.picked.clear(); renderDevices(); renderForm(); });
$("#refresh").addEventListener("click", refreshStatus);
$("#clear").addEventListener("click", () => { $("#results").innerHTML = '<p class="empty">Results cleared.</p>'; });
$("#run").addEventListener("click", start);
document.addEventListener("keydown", (e) => { if (e.ctrlKey && e.key === "Enter") start(); });
init();