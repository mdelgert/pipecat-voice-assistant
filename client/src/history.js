/** The left panel: saved chats, newest first, with rename and delete. */
import { api, el } from "./api.js";

export function createHistory({ list, open, removed, renamed, failed }) {
  let chats = [];
  let active = null;
  let editing = null;

  function item(chat) {
    const row = el("li", { className: chat.id === active ? "active" : "" });
    if (editing === chat.id) {
      const input = el("input", { value: chat.title, maxLength: 200, ariaLabel: "Chat title" });
      const finish = async (save) => {
        if (editing !== chat.id) return;
        editing = null;
        const title = input.value.trim();
        if (save && title && title !== chat.title) {
          try {
            const saved = await api("PATCH", `chats/${chat.id}`, { title });
            chat.title = saved.title;
            renamed(saved);
          } catch (error) {
            failed(error.message);
          }
        }
        render();
      };
      input.onkeydown = (event) => {
        if (event.key === "Enter") finish(true);
        if (event.key === "Escape") finish(false);
      };
      input.onblur = () => finish(true);
      row.append(input);
      queueMicrotask(() => input.select());
      return row;
    }
    const title = el("button", { className: "title", textContent: chat.title, title: chat.title });
    if (chat.id === active) title.ariaCurrent = "true";
    title.onclick = () => open(chat.id);
    const rename = el("button", { className: "rename", textContent: "✎", title: "Rename", ariaLabel: `Rename ${chat.title}` });
    rename.onclick = () => {
      editing = chat.id;
      render();
    };
    const remove = el("button", { className: "delete", textContent: "✕", title: "Delete", ariaLabel: `Delete ${chat.title}` });
    remove.onclick = async () => {
      if (!confirm(`Delete “${chat.title}”? This can't be undone.`)) return;
      try {
        await api("DELETE", `chats/${chat.id}`);
        chats = chats.filter((c) => c.id !== chat.id);
        render();
        removed(chat.id);
      } catch (error) {
        failed(error.message);
      }
    };
    row.append(title, rename, remove);
    return row;
  }

  function render() {
    list.replaceChildren(...chats.map(item));
  }

  return {
    async load() {
      try {
        chats = (await api("GET", "chats")).chats;
      } catch {
        failed("Could not load the chat history.");
      }
      if (!editing) render();
    },
    select(id) {
      active = id;
      if (!editing) render();
    },
  };
}
