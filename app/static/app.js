const vaultList = document.getElementById("vault-list");
const botsList = document.getElementById("bots-list");
const vaultCount = document.getElementById("vault-count");
const botsCount = document.getElementById("bots-count");
const meta = document.getElementById("meta");
const toastEl = document.getElementById("toast");

let toastTimer;

function toast(message, kind) {
  toastEl.hidden = false;
  toastEl.className = "toast" + (kind === "error" ? " error" : "");
  toastEl.textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toastEl.hidden = true; }, 4000);
}

function fmtTime(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    return d.toLocaleString("en-US", {
      timeZone: "America/Phoenix",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    }) + " Phoenix";
  } catch {
    return iso;
  }
}

function emptyState(text) {
  const div = document.createElement("div");
  div.className = "empty";
  div.textContent = text;
  return div;
}

function card(item) {
  const el = document.createElement("article");
  el.className = "card " + (item.item_type === "bot" ? "bot" : "vault");
  el.dataset.id = item.id;

  const kicker = document.createElement("div");
  kicker.className = "kicker";
  const tag = document.createElement("span");
  tag.className = "tag";
  tag.textContent = item.item_type === "bot" ? (item.bot || "Bot") : (item.tag || "Item");
  kicker.append(tag);
  if (item.note_path) {
    const note = document.createElement("span");
    const name = item.note_path.split("/").pop().replace(/\.md$/, "");
    note.textContent = name;
    kicker.append(note);
  }
  if (item.asked || item.asked_iso) {
    const when = document.createElement("span");
    when.textContent = item.asked || fmtTime(item.asked_iso);
    kicker.append(when);
  }
  if (item.deadline) {
    const due = document.createElement("span");
    due.textContent = "Due " + item.deadline;
    kicker.append(due);
  }
  if (item.waiting_on_owner) {
    const wait = document.createElement("span");
    wait.textContent = "Waiting on you";
    kicker.append(wait);
  }

  const title = document.createElement("p");
  title.className = "title";
  title.textContent = item.title || "Open item";

  const actions = document.createElement("div");
  actions.className = "actions";

  const clearBtn = document.createElement("button");
  clearBtn.className = "quiet danger";
  clearBtn.type = "button";
  clearBtn.textContent = "Clear";
  clearBtn.addEventListener("click", () => act(item, el, { action: "clear" }));

  const taskBtn = document.createElement("button");
  taskBtn.className = "primary";
  taskBtn.type = "button";
  taskBtn.textContent = "Make Task";
  taskBtn.addEventListener("click", () => act(item, el, { action: "make_task" }));

  actions.append(clearBtn, taskBtn);

  if (item.item_type === "vault") {
    const row = document.createElement("div");
    row.className = "answer-row";
    const input = document.createElement("input");
    input.type = "text";
    input.maxLength = 240;
    input.placeholder = "Short answer (name, yes/no, spelling)";
    input.setAttribute("aria-label", "Answer");
    const go = document.createElement("button");
    go.type = "button";
    go.textContent = "Answer";
    const submit = () => {
      const answer = input.value.trim();
      if (!answer) {
        input.focus();
        toast("Type a short answer first.");
        return;
      }
      act(item, el, { action: "answer", answer });
    };
    go.addEventListener("click", submit);
    input.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") submit();
    });
    row.append(input, go);
    actions.append(row);
  }

  el.append(kicker, title, actions);
  return el;
}

async function act(item, el, extra) {
  el.classList.add("busy");
  const body = {
    action: extra.action,
    item_id: item.id,
    item_type: item.item_type,
    title: item.title || "",
    note_path: item.note_path || "",
    item_index: item.item_index || null,
    tag: item.tag || "",
    bot: item.bot || "",
    agent_id: item.agent_id || "",
    asked_iso: item.asked_iso || "",
    answer: extra.answer || "",
    task_title: extra.task_title || item.title || "",
  };
  try {
    const res = await fetch("/api/actions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      el.classList.remove("busy");
      toast(data.error || "That didn't go through.", "error");
      return;
    }
    el.classList.add("gone");
    toast(extra.action === "make_task" ? "Task requested." : extra.action === "answer" ? "Answer sent." : "Cleared.");
    refreshCounts();
  } catch {
    el.classList.remove("busy");
    toast("Couldn't reach the server.", "error");
  }
}

function refreshCounts() {
  const vaultCards = vaultList.querySelectorAll(".card:not(.gone)").length;
  const botCards = botsList.querySelectorAll(".card:not(.gone)").length;
  const vaultEmpty = vaultList.querySelector(".empty");
  const botsEmpty = botsList.querySelector(".empty");
  vaultCount.textContent = String(vaultCards);
  botsCount.textContent = String(botCards);
  if (vaultCards === 0 && !vaultEmpty) vaultList.replaceChildren(emptyState("Nothing in your notes is waiting on you."));
  if (botCards === 0 && !botsEmpty) botsList.replaceChildren(emptyState("Nothing is waiting on you from your bots."));
}

function snapshotDrafts() {
  const drafts = {};
  document.querySelectorAll(".card").forEach((el) => {
    const input = el.querySelector(".answer-row input");
    if (!input || !el.dataset.id) return;
    if (input.value.trim().length > 0) drafts[el.dataset.id] = input.value;
  });
  return drafts;
}

function restoreDrafts(drafts) {
  document.querySelectorAll(".card").forEach((el) => {
    const input = el.querySelector(".answer-row input");
    const value = drafts[el.dataset.id];
    if (input && value) input.value = value;
  });
}

function hasInProgressAnswer() {
  const active = document.activeElement;
  if (active && active.tagName === "INPUT") return true;
  return Array.from(document.querySelectorAll(".answer-row input")).some(
    (input) => input.value.trim().length > 0
  );
}

function render(data) {
  const drafts = snapshotDrafts();
  const vault = data.vault || [];
  const bots = data.bots || [];
  vaultCount.textContent = String(vault.length);
  botsCount.textContent = String(bots.length);
  vaultList.replaceChildren(...(vault.length ? vault.map(card) : [emptyState("Nothing in your notes is waiting on you.")]));
  botsList.replaceChildren(...(bots.length ? bots.map(card) : [emptyState("Nothing is waiting on you from your bots.")]));
  restoreDrafts(drafts);
  const parts = [];
  if (data.generated) parts.push("Updated " + fmtTime(data.generated));
  if (data.waiting_synced) parts.push("Bot list " + fmtTime(data.waiting_synced));
  meta.textContent = parts.join(" · ") || "Ready";
}

async function load() {
  try {
    const res = await fetch("/api/items", { cache: "no-store" });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      meta.textContent = "Couldn't load the queue.";
      toast(data.error || "Couldn't load the queue.", "error");
      return;
    }
    render(data);
  } catch {
    meta.textContent = "Couldn't reach the server.";
    toast("Couldn't reach the server.", "error");
  }
}

load();
setInterval(() => {
  if (hasInProgressAnswer()) return;
  load();
}, 60000);
