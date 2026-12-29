/** The open chat: messages, the model that answered and the tools it used. */
import { el } from "./api.js";

const ICONS = {
  user: ["M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2", "M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z"],
  assistant: ["M4 10v4", "M8 6v12", "M12 3v18", "M16 7v10", "M20 10v4"],
};

function avatar(role) {
  const svg = (name) => document.createElementNS("http://www.w3.org/2000/svg", name);
  const icon = svg("svg");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("class", "icon");
  for (const d of ICONS[role] ?? ICONS.assistant) {
    const path = svg("path");
    path.setAttribute("d", d);
    icon.append(path);
  }
  return el("span", { className: "avatar", ariaHidden: "true" }, icon);
}

/** Time of day; the date too for an earlier day. `seconds` is missing on a live message. */
function when(seconds) {
  const at = seconds ? new Date(seconds * 1000) : new Date();
  const today = at.toDateString() === new Date().toDateString();
  const text = at.toLocaleString([], { ...(today ? {} : { month: "short", day: "numeric" }), hour: "numeric", minute: "2-digit" });
  return el("time", { dateTime: at.toISOString() }, text);
}

function copyButton(message) {
  const button = el("button", { type: "button", className: "link copy", textContent: "Copy" });
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(message().text);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Copy failed";
    }
    setTimeout(() => (button.textContent = "Copy"), 2000);
  };
  return button;
}

export function createTranscript(list) {
  const shown = new Map(); // id -> { message, node }

  // The list only grows; the pane around it is what scrolls.
  const pane = list.parentElement;
  let follow = true; // until you scroll up to read back
  let last = 0;
  const toBottom = () => {
    follow = true;
    pane.scrollTop = pane.scrollHeight;
  };
  pane.addEventListener("scroll", () => {
    const gap = pane.scrollHeight - pane.scrollTop - pane.clientHeight;
    // Any step up lets go, however small; arriving back near the end takes hold again.
    if (gap < 2) follow = true;
    else if (pane.scrollTop < last) follow = false;
    else if (gap < 60) follow = true;
    last = pane.scrollTop;
  });
  // Streaming words, tool activity, a taller composer, a smaller window: all change a size.
  const grew = new ResizeObserver(() => follow && toBottom());
  grew.observe(list);
  grew.observe(pane);

  function activity(node, calls) {
    let box = node.querySelector("details");
    if (!calls.length) return box?.remove();
    if (!box) {
      box = el("details", { className: "activity" }, el("summary"), el("ul"));
      node.querySelector(".bubble").append(box);
    }
    box.dataset.ok = String(calls.every((c) => c.status.startsWith("finished")));
    const running = calls.some((c) => /^(running|waiting)/.test(c.status));
    const names = [...new Set(calls.map((c) => c.server))].join(", ");
    box.querySelector("summary").textContent =
      `${calls.length} tool ${calls.length === 1 ? "call" : "calls"} · ${names}${running ? " · working" : ""}`;
    box.querySelector("ul").replaceChildren(
      ...calls.map((c) =>
        el("li", {}, el("b", {}, `${c.server} / ${c.tool}`), ` ${c.status}`,
          c.fields?.length ? el("span", {}, ` · sent: ${c.fields.join(", ")}`) : null)
      )
    );
  }

  function draw({ message, node }) {
    node.querySelector("p").textContent = message.text;
    node.querySelector(".note").textContent = message.note ?? "";
    node.querySelector(".note").hidden = !message.note;
    activity(node, message.activity ?? []);
  }

  function upsert(message) {
    let entry = shown.get(message.id);
    if (!entry) {
      if (message.role === "user") follow = true; // what you just said is shown
      const who = message.role === "user" ? "You" : "Assistant";
      const model = message.model ? `${message.provider} · ${message.model}` : "";
      // Sides and colour show who spoke; the words are for screen readers.
      entry = {};
      const copy = who === "Assistant" && navigator.clipboard ? copyButton(() => entry.message) : null;
      const node = el("article", { className: `message ${message.role}` },
        el("header", { className: "sr-only" }, el("strong", {}, who), el("span", { className: "model" }, ` ${model}`)),
        avatar(message.role),
        el("div", { className: "body" },
          el("div", { className: "bubble" }, el("p"), el("div", { className: "note", hidden: true }), copy),
          when(message.created)));
      if (model) node.title = model;
      entry.node = node;
      shown.set(message.id, entry);
      list.append(node);
    }
    entry.message = message;
    draw(entry);
  }

  return {
    upsert,
    /** Whether a tool is still at work for the newest reply. */
    working: () => /^(running|waiting)/.test([...shown.values()].at(-1)?.message.activity?.at(-1)?.status ?? ""),
    delta(id, text) {
      const entry = shown.get(id);
      if (!entry) return;
      entry.message.text += text;
      entry.node.querySelector("p").textContent = entry.message.text;
    },
    show(messages) {
      shown.clear();
      list.replaceChildren();
      // A reply that never got as far as a word, a tool or an error is not worth a bubble.
      for (const m of messages) if (m.text || m.note || m.activity?.length) upsert(m);
      toBottom();
    },
  };
}
