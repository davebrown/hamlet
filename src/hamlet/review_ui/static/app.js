"use strict";

const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="hamlet-token"]').content;
let state = null;
let busy = false;
let bodyLoaded = false;
let locked = false;
const contextFields = {
  commercial_offer: "commercial-offer", vendor_relationship: "vendor-relationship",
  unsubscribed: "unsubscribed",
};

function marketingContext() {
  return Object.fromEntries(Object.entries(contextFields).map(([key, id]) =>
    [key, $(id).querySelector("input:checked")?.value || ""]));
}

function contextComplete() {
  const context = marketingContext();
  return Object.values(context).every(Boolean) &&
    (context.commercial_offer === "no" ||
      ![context.vendor_relationship, context.unsubscribed].includes("not-applicable"));
}

function bodyRequired(label) {
  return state?.current?.require_body && !bodyLoaded &&
    !(label === "spam" && state.current.allow_spam_without_body);
}

async function request(path, data) {
  const options = {headers: {"X-Hamlet-Token": token}, cache: "no-store"};
  if (data !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed. Please refresh.");
  return result;
}

function buttons() {
  for (const id of ["ham", "spam", "unsure", "toggle-body"]) {
    $(id).disabled = busy || locked || !state?.current;
  }
  for (const label of ["ham", "spam", "unsure"]) {
    if (bodyRequired(label) ||
        (state?.current?.require_marketing_context && !contextComplete())) {
      $(label).disabled = true;
    }
  }
  $("undo").disabled = busy || locked || !state?.undo_review_id;
  $("review-unsure").disabled = busy || locked || !state?.unsure_count;
  const queue = state?.queues.find((entry) => entry.id === state.selected);
  $("find-similar").disabled = busy || locked || queue?.kind === "marketing" ||
    !queue?.total || queue.done !== queue.total;
  for (const id of Object.values(contextFields)) $(id).disabled = busy || locked;
  for (const button of $("queues").querySelectorAll("button")) button.disabled = busy || locked;
}

function render(next) {
  state = next;
  bodyLoaded = false;
  $("body-panel").hidden = true;
  $("toggle-body").textContent = "Show body [Space]";
  $("toggle-body").setAttribute("aria-expanded", "false");
  $("body").textContent = "";
  $("link-hosts").textContent = "";
  $("link-hosts-panel").hidden = true;
  $("alternative").textContent = "";
  $("alternative-panel").hidden = true;
  $("alternative-panel").open = false;
  $("note").value = "";
  $("note-details").open = false;
  $("marketing-context").hidden = !state.current?.require_marketing_context;
  for (const input of $("marketing-context").querySelectorAll('input[type="radio"]')) {
    input.checked = false;
  }
  const queue = state.queues.find((entry) => entry.id === state.selected);
  $("queue-title").textContent = queue.name;
  $("find-similar").textContent = queue.kind === "seed-check" ?
    "Find neighbors of checked emails" : "Find similar emails";
  $("review-hint").hidden = !["seed-check", "neighbors", "marketing"].includes(queue.kind);
  $("review-hint").textContent = queue.kind === "marketing" ?
    "Screening suggests possible marketing, not spam. Offers from an existing vendor relationship are generally ham until unsubscribe; unsolicited offers without a relationship or after unsubscribe are spam. Genuine receipts/account notices remain ham; fraud remains spam. Record what you know. Spam can be labeled without opening the body; Ham and Unsure require it." :
    queue.kind === "seed-check" ?
    "Double-check these starting emails. Open each body before labeling. Your new decision supersedes the earlier one; history is preserved." :
    "These emails resemble manually corrected messages. Judge each independently; similarity is not proof. Prior labels and matching examples stay hidden.";
  $("progress-text").textContent = `${queue.done} of ${queue.total} reviewed`;
  $("remaining").textContent = `${queue.total - queue.done} remaining`;
  $("progress").max = queue.total || 1;
  $("progress").value = queue.done;
  $("counts").textContent =
    `${queue.counts.ham} ham / ${queue.counts.spam} spam / ${queue.counts.unsure} unsure`;
  $("review-unsure").textContent = `Review unsure (${state.unsure_count})`;
  $("queues").replaceChildren();
  for (const entry of state.queues) {
    const button = document.createElement("button");
    button.className = "queue" + (entry.id === state.selected ? " selected" : "");
    button.setAttribute("aria-current", entry.id === state.selected ? "page" : "false");
    const name = document.createElement("span");
    name.textContent = entry.name;
    const count = document.createElement("small");
    count.textContent = `${entry.done} / ${entry.total}`;
    button.append(name, count);
    button.addEventListener("click", () => load(entry.id));
    $("queues").append(button);
  }
  $("message").hidden = !state.current;
  $("complete").hidden = !!state.current;
  if (state.current) {
    $("message-number").textContent = `MESSAGE ${state.current.position + 1} / ${queue.total}`;
    $("subject").textContent = state.current.subject;
    $("sender").textContent = state.current.sender;
    $("recipient").textContent = state.current.recipient || "(No To header)";
    $("reply-to").textContent = state.current.reply_to || "";
    $("date").textContent = state.current.date;
  }
  buttons();
}

async function perform(action, message = "", mutation = false) {
  if (busy || locked) return;
  busy = true;
  buttons();
  $("status").textContent = "";
  $("status").classList.remove("error");
  try {
    await action();
    if (message) $("status").textContent = message;
  } catch (error) {
    $("status").textContent = error.message;
    $("status").classList.add("error");
    // A lost response may follow a committed decision; don't let a retry label the next email.
    if (mutation) {
      locked = true;
      $("status").textContent += " Refresh to reconcile saved progress.";
    }
  } finally {
    busy = false;
    buttons();
  }
}

function load(queueId) {
  return perform(async () => {
    const query = queueId ? `?queue_id=${encodeURIComponent(queueId)}` : "";
    render(await request("/api/state" + query));
    try { localStorage.setItem("hamlet-review-queue", state.selected); } catch { /* Optional preference. */ }
  });
}

function decide(label) {
  if (!state?.current || bodyRequired(label) ||
      (state.current.require_marketing_context && !contextComplete())) return;
  const item = state.current;
  perform(async () => {
    render(await request("/api/decision", {
      queue_id: state.selected, position: item.position, label,
      note: $("note").value, expected_review_id: item.expected_review_id,
      marketing_context: item.require_marketing_context ? marketingContext() : undefined,
    }));
  }, `Saved as ${label}.`, true);
}

function undo() {
  if (!state?.undo_review_id) return;
  perform(async () => render(await request("/api/undo", {
    queue_id: state.selected, review_id: state.undo_review_id,
  })), "Decision undone. Review history was preserved.", true);
}

function toggleBody() {
  if (!state?.current) return;
  perform(async () => {
    const expand = $("body-panel").hidden;
    if (expand && !bodyLoaded) {
      const body = await request(`/api/body?queue_id=${state.selected}&position=${state.current.position}`);
      $("body").textContent = body.text;
      $("body-warnings").textContent = body.warnings.join(" ");
      $("link-hosts").textContent = (body.link_hosts || []).join("\n");
      $("link-hosts-panel").hidden = !body.link_hosts?.length;
      $("alternative").textContent = body.alternative;
      $("alternative-panel").hidden = !body.alternative;
      bodyLoaded = true;
    }
    $("body-panel").hidden = !expand;
    $("toggle-body").textContent = expand ? "Hide body [Space]" : "Show body [Space]";
    $("toggle-body").setAttribute("aria-expanded", String(expand));
  });
}

for (const label of ["ham", "spam", "unsure"]) $(label).addEventListener("click", () => decide(label));
for (const id of Object.values(contextFields)) $(id).addEventListener("change", buttons);
$("undo").addEventListener("click", undo);
$("review-unsure").addEventListener("click", () => perform(async () => {
  render(await request("/api/review-unsure", {queue_id: state.selected}));
  try { localStorage.setItem("hamlet-review-queue", state.selected); } catch { /* Optional preference. */ }
}, "", true));
$("find-similar").addEventListener("click", () => perform(async () => {
  $("status").textContent = "Preparing the next review step. Discovery can take a little while...";
  const next = await request("/api/find-similar", {queue_id: state.selected});
  render(next);
  $("status").textContent = next.notice;
  try { localStorage.setItem("hamlet-review-queue", state.selected); } catch { /* Optional preference. */ }
}, "", true));
$("toggle-body").addEventListener("click", toggleBody);
document.addEventListener("keydown", (event) => {
  if (event.repeat || event.ctrlKey || event.metaKey || event.altKey || busy || locked ||
      ["INPUT", "TEXTAREA", "SELECT", "SUMMARY"].includes(event.target.tagName) ||
      event.target.isContentEditable) return;
  const key = event.key.toLowerCase();
  const action = {h: () => decide("ham"), s: () => decide("spam"),
    u: () => decide("unsure"), " ": toggleBody, backspace: undo}[key];
  if (action) {
    event.preventDefault();
    action();
  }
});
let remembered;
try { remembered = localStorage.getItem("hamlet-review-queue"); } catch { remembered = null; }
perform(async () => {
  const initial = await request("/api/state");
  if (remembered && initial.queues.some((queue) => queue.id === remembered)) {
    render(await request(`/api/state?queue_id=${encodeURIComponent(remembered)}`));
  } else {
    render(initial);
  }
});
