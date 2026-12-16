"use strict";
const token = document.querySelector('meta[name="demo-token"]').content;
const byId = (id) => document.getElementById(id);
let busy = false;
const notes = {
  idle: "Nothing has been proposed or written.",
  pending: "Waiting for the task owner's explicit consent. No queued write.",
  queued: "Consent accepted. The worker has not executed the command yet.",
  written: "Delivery confirmed by the adapter's command journal.",
  conflict: "The task changed after consent. The newer edit was not overwritten.",
  uncertain: "The workflow has no confirmed receipt. Inspect and reconcile; never blindly retry.",
  cancelled: "The owner declined. No update was applied."
};
function text(id, value) { byId(id).textContent = value; }
function render(data) {
  text("description", data.description);
  text("task-body", data.task.body);
  text("version", "v" + data.task.version);
  text("state", data.state.replaceAll("_", " "));
  byId("state").dataset.state = data.state;
  text("writes", data.agent_writes);
  text("delivery-note", notes[data.state] || data.state);
  byId("proposal-box").hidden = !data.proposal;
  text("proposal-body", data.proposed_body || "");
  byId("ack-box").hidden = !data.latest_ack;
  text("ack", JSON.stringify(data.latest_ack ? {accepted: data.latest_ack.accepted, written: data.latest_ack.written, state: data.latest_ack.state} : {}, null, 2));
  text("raw", JSON.stringify({proposal: data.proposal, delivery: data.state, task_version: data.task.version, agent_writes: data.agent_writes}, null, 2));
  const timeline = byId("timeline");
  timeline.replaceChildren();
  for (const event of data.events) {
    const item = document.createElement("article");
    item.className = "event";
    item.dataset.kind = event.kind;
    const title = document.createElement("h3");
    const body = document.createElement("p");
    title.textContent = event.title;
    body.textContent = event.text;
    item.append(title, body);
    timeline.append(item);
  }
  for (const button of document.querySelectorAll("[data-action]")) button.hidden = !data.controls[button.dataset.action];
  for (const button of document.querySelectorAll("[data-scenario]")) button.setAttribute("aria-pressed", String(button.dataset.scenario === data.scenario));
  const stage = {idle: 0, pending: 0, queued: 1, uncertain: 2, written: 4, conflict: 3, cancelled: 0}[data.state];
  for (const [index, item] of [...document.querySelectorAll("[data-stage]")].entries()) {
    item.className = index < stage ? "done" : index === stage ? "active" : "";
  }
}
async function request(action, scenario) {
  if (busy) return;
  busy = true;
  byId("error").hidden = true;
  for (const button of document.querySelectorAll("button")) button.disabled = true;
  try {
    const options = {headers: {"X-Demo-Token": token}};
    if (action) {
      options.method = "POST";
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify({action, ...(scenario ? {scenario} : {})});
    }
    const response = await fetch(action ? "/api/action" : "/api/state", options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Request failed");
    render(data);
  } catch (error) {
    text("error", error.message);
    byId("error").hidden = false;
  } finally {
    busy = false;
    for (const button of document.querySelectorAll("button")) button.disabled = false;
  }
}
document.querySelectorAll("[data-action]").forEach(button => button.addEventListener("click", () => request(button.dataset.action)));
document.querySelectorAll("[data-scenario]").forEach(button => button.addEventListener("click", () => request("reset", button.dataset.scenario)));
byId("reset").addEventListener("click", () => request("reset", document.querySelector('[data-scenario][aria-pressed="true"]').dataset.scenario));
request();
