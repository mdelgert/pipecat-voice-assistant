/** The open chat: messages, the model that answered and the tools it used. */
import { el } from "./api.js";

export function createTranscript(list, empty) {
  const shown = new Map(); // id -> { message, node }

  const nearBottom = () => list.scrollHeight - list.scrollTop - list.clientHeight < 60;
  const toBottom = () => (list.scrollTop = list.scrollHeight);

  function activity(node, calls) {
    let box = node.querySelector("details");
    if (!calls.length) return box?.remove();
    if (!box) {
      box = el("details", { className: "activity" }, el("summary"), el("ul"));
      node.append(box);
    }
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
    const follow = nearBottom() || message.role === "user";
    let entry = shown.get(message.id);
    if (!entry) {
      const who = message.role === "user" ? "You" : "Assistant";
      const model = message.model ? ` ${message.provider} · ${message.model}` : "";
      const node = el("article", { className: `message ${message.role}` },
        el("header", {}, el("strong", {}, who), el("span", { className: "model" }, model)),
        el("p"), el("div", { className: "note", hidden: true }));
      entry = { node };
      shown.set(message.id, entry);
      list.append(node);
      empty.hidden = true;
    }
    entry.message = message;
    draw(entry);
    if (follow) toBottom();
  }

  return {
    upsert,
    delta(id, text) {
      const entry = shown.get(id);
      if (!entry) return;
      const follow = nearBottom();
      entry.message.text += text;
      entry.node.querySelector("p").textContent = entry.message.text;
      if (follow) toBottom();
    },
    show(messages) {
      shown.clear();
      list.replaceChildren();
      empty.hidden = messages.length > 0;
      // A reply that never got as far as a word, a tool or an error is not worth a bubble.
      for (const m of messages) if (m.text || m.note || m.activity?.length) upsert(m);
      toBottom();
    },
  };
}
