// The Events panel: a bounded, redacted log of what the client and server do.
// Callers pass states, counts and timings, never what anyone said.

const LIMIT = 500;
const SECRET_KEY = /token|secret|ticket|password|authorization|cookie|credential|key$/i;
const SECRET = /(Bearer\s+\S+|wsTicket=[^&\s"]+|eyJ[\w-]{10,}(\.[\w-]+)*|[A-Za-z0-9_+/=-]{40,})/g;

function redact(value, key = "") {
  if (SECRET_KEY.test(key)) return "[redacted]";
  if (typeof value === "string") return value.replace(SECRET, "[redacted]").slice(0, 300);
  if (Array.isArray(value)) return value.slice(0, 20).map((item) => redact(item));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, redact(v, k)]));
  }
  return value;
}

export function createEvents({ panel, list, filter, pause, clear }) {
  let entries = [];
  let paused = false;

  const matches = (entry) => entry.search.includes(filter.value.trim().toLowerCase());

  function row(entry) {
    const line = document.createElement("div");
    const time = document.createElement("time");
    const name = document.createElement("b");
    const detail = document.createElement("span");
    time.textContent = entry.time;
    name.textContent = entry.name;
    detail.textContent = entry.detail;
    line.append(time, name, detail);
    return line;
  }

  // Nothing is drawn while the panel is closed, so it costs the voice nothing.
  function render() {
    if (panel.hidden || paused) return;
    list.replaceChildren(...entries.filter(matches).map(row));
    list.scrollTop = list.scrollHeight;
  }

  filter.oninput = () => {
    const held = paused;
    paused = false;
    render();
    paused = held;
  };
  pause.onclick = () => {
    paused = !paused;
    pause.querySelector(".label").textContent = paused ? "Resume" : "Pause";
    pause.setAttribute("aria-pressed", String(paused));
    render();
  };
  clear.onclick = () => {
    entries = [];
    list.replaceChildren();
  };

  return {
    add(name, data) {
      const now = new Date();
      const time = `${now.toLocaleTimeString("en-GB")}.${String(now.getMilliseconds()).padStart(3, "0")}`;
      const detail = data === undefined ? "" : JSON.stringify(redact(data));
      const entry = { time, name, detail, search: `${name} ${detail}`.toLowerCase() };
      entries.push(entry);
      if (entries.length > LIMIT) entries.shift();
      if (panel.hidden || paused || !matches(entry)) return;
      const follow = list.scrollHeight - list.scrollTop - list.clientHeight < 24;
      list.append(row(entry));
      while (list.children.length > LIMIT) list.firstChild.remove();
      if (follow) list.scrollTop = list.scrollHeight;
    },
    toggle() {
      panel.hidden = !panel.hidden;
      render();
      return !panel.hidden;
    },
  };
}
