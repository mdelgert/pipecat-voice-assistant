/** The Models, MCP Servers, Instructions and Access tabs of Settings.
 *
 * Keys and tokens only ever go to the server. Edits not yet saved are tracked, so
 * closing the panel or picking something else never drops them without asking.
 */
import { api, el } from "./api.js";

// What can be added. A preset's id is used for its first model.
const TYPES = [
  ["ollama", "Ollama (this computer)"],
  ["openai", "OpenAI"],
  ["anthropic", "Claude"],
  ["litellm", "LiteLLM"],
  ["custom-openai", "Custom endpoint (OpenAI compatible)"],
  ["custom-anthropic", "Custom endpoint (Anthropic compatible)"],
];
const HOSTED = ["ollama", "openai", "anthropic"]; // their address is under Advanced
// How each state of a server looks, and the one thing to do about it.
const SERVER_STATE = {
  connected: { kind: "ok" },
  command: { kind: "", action: "Test" },
  signin: { kind: "warn", action: "Sign in" },
  expired: { kind: "warn", action: "Sign in again" },
  token: { kind: "warn", action: "Add token" },
  refused: { kind: "bad", action: "Replace token" },
  unreachable: { kind: "bad", action: "Retry" },
  error: { kind: "bad", action: "Retry" },
};
const LOOPBACK = ["localhost", "127.0.0.1", "[::1]"];

/** Why this browser cannot complete a server's sign-in, or "". */
function signInElsewhere(state, port) {
  if (LOOPBACK.includes(location.hostname)) return "";
  if (location.protocol !== "https:") return "Sign in over https, or on the computer running the assistant.";
  const at = state.signin_at ? new URL(state.signin_at).hostname : "";
  return LOOPBACK.includes(at)
    ? `This server signs you in on the computer running the assistant. Open http://127.0.0.1:${port}/client/ in a browser there and sign in; your other devices then use that sign-in.`
    : "";
}

export function createSettings({ changed }) {
  const $ = (id) => document.getElementById(id);
  const dirty = new Set(); // "model", "instructions", "server:name"
  let providers = { default: "", providers: [] };
  let adder = null; // the add-a-model form: { source, type, id (once saved), fields }
  let instructions = { text: "" };

  const say = (id, text, bad = false) => {
    $(id).textContent = text;
    $(id).classList.toggle("error", bad);
  };
  const path = (kind, id, more = "") => `${kind}/${encodeURIComponent(id)}${more}`;
  const guard = (target, work) => async (event) => {
    event?.preventDefault();
    try {
      await work();
    } catch (error) {
      say(target, error.message, true);
    }
  };
  const discard = (key) =>
    !dirty.has(key) || (confirm("Discard your unsaved changes?") && dirty.delete(key));

  /* ---------- models ---------- */

  const byId = (id) => providers.providers.find((p) => p.id === id);
  // Presets nobody has touched are not rows; "Add a model" offers them. One with anything
  // saved is a row, so adding and cancelling can never overwrite or delete it.
  const isSetUp = (p) =>
    p.saved || p.offered || !p.builtin || p.has_key || p.id === "env" || providers.default === p.id;
  const loopback = (address) => {
    try {
      return LOOPBACK.includes(new URL(address).hostname);
    } catch {
      return false;
    }
  };
  const field = (label, input) => el("label", { className: "field" }, el("span", {}, label), input);
  const box = (input, label) => el("label", { className: "check" }, input, ` ${label}`);

  function readiness(p) {
    if (!p.model) return ["warn", "Needs a model"];
    if (p.problem) return ["warn", "Needs a key"];
    if (!p.enabled) return ["", "Off"];
    // "Ready" means set up. Nothing is tested until you ask.
    return p.local
      ? ["ok", "Ready · stays on this computer"]
      : ["warn", `Ready · sends chats to ${new URL(p.base_url).host}`];
  }

  /** The inputs for one model, and what they send to the server. */
  function modelFields(p, { custom, advanced, keyless, keyHint }) {
    const inputs = {
      name: el("input", { value: p.name, maxLength: 200 }),
      kind: el("select", {}, new Option("OpenAI compatible", "openai"), new Option("Anthropic (Claude)", "anthropic")),
      url: el("input", { type: "url", value: p.base_url }),
      model: el("input", { value: p.model, autocomplete: "off", placeholder: "Test to list models, or type a name" }),
      key: el("input", { type: "password", autocomplete: "off",
        placeholder: p.has_key ? "Saved. Leave empty to keep it" : keyHint }),
      off: el("input", { type: "checkbox", checked: p.off_machine }),
    };
    inputs.kind.value = p.kind;
    const models = el("datalist", { id: `models-${Math.random().toString(36).slice(2)}` });
    inputs.model.setAttribute("list", models.id);
    const address = field("Address", inputs.url);
    const more = el("button", { type: "button", className: "link", textContent: "Advanced: change the address" });
    address.hidden = advanced;
    more.hidden = !advanced;
    more.onclick = () => {
      address.hidden = false;
      more.hidden = true;
      inputs.url.focus();
    };
    const off = box(inputs.off, "Sends data off this computer, even though its address is local");
    off.hidden = !loopback(p.base_url);
    inputs.url.addEventListener("input", () => (off.hidden = !loopback(inputs.url.value)));
    const key = field("API key", inputs.key);
    key.hidden = keyless && !p.has_key;
    const body = () => ({
      ...(custom ? { name: inputs.name.value.trim(), kind: inputs.kind.value } : {}),
      base_url: inputs.url.value,
      off_machine: inputs.off.checked,
      ...(inputs.key.value ? { key: inputs.key.value } : {}),
    });
    const connection = [
      ...(custom ? [field("Name", inputs.name), field("Protocol", inputs.kind)] : []),
      address, key, off, more,
    ];
    const model = [field("Model", inputs.model), models];
    const offer = (names) => models.replaceChildren(...names.map((m) => new Option(m, m)));
    return { inputs, connection, model, body, offer };
  }

  const test = (id) => api("POST", path("providers", id, "/test"), {});

  function modelCard(p, open) {
    const key = `model:${p.id}`;
    const fields = modelFields(p, {
      custom: !p.builtin,
      advanced: p.builtin && HOSTED.includes(p.id),
      keyless: p.id === "ollama",
      keyHint: "None saved",
    });
    const enabled = el("input", { type: "checkbox", checked: p.enabled });
    const result = el("p", { className: "hint", role: "status" });
    const show = (text, bad = false) => {
      result.textContent = text;
      result.classList.toggle("error", bad);
    };
    const [kind, words] = readiness(p);
    const badge = el("span", { className: "badge", textContent: words });
    badge.dataset.kind = kind;
    const save = async (extra = {}) => {
      providers = await api("PUT", path("providers", p.id),
        { ...fields.body(), model: fields.inputs.model.value, enabled: enabled.checked, ...extra });
      dirty.delete(key);
      changed();
    };
    const button = (label, work, props = {}) => {
      const node = el("button", { type: "button", textContent: label, ...props });
      node.onclick = async () => {
        try {
          await work();
        } catch (error) {
          show(error.message, true);
        }
      };
      return node;
    };
    const forget = p.has_key
      ? button("Forget key", async () => {
          await save({ forget_key: true });
          listModels(p.id, "Key removed.");
        }, { className: "link" })
      : null;
    // An environment or Ollama entry stays listed after its settings are cleared.
    const stays = p.id === "ollama" || p.id === "env";
    const node = el("details", { className: "server", open },
      el("summary", {}, el("span", { className: "what" },
        el("b", {}, p.model ? `${p.name} · ${p.model}` : p.name), badge)),
      ...fields.model, ...fields.connection, forget,
      box(enabled, "Offer in chats"),
      el("div", { className: "actions" },
        button("Save", async () => {
          await save();
          listModels(p.id, "Saved.");
        }, { className: "primary" }),
        button("Test", async () => {
          await save();
          show("Testing…");
          const found = await test(p.id);
          fields.offer(found.models);
          show(found.detail, !found.ok);
          const now = byId(p.id);
          badge.textContent = found.ok ? readiness(now)[1] : found.detail;
          badge.dataset.kind = found.ok ? readiness(now)[0] : "bad";
        }),
        button("Add another model", async () => openAdder(p)),
        button(stays ? "Reset" : "Remove", async () => {
          if (!confirm(`${stays ? "Reset" : "Remove"} ${p.name} and forget its saved key?`)) return;
          providers = await api("DELETE", path("providers", p.id));
          dirty.delete(key);
          changed();
          listModels();
        }, { className: "remove" })),
      result);
    node.addEventListener("input", () => dirty.add(key));
    node.dataset.id = p.id;
    node.show = show;
    return node;
  }

  /** Draw the rows and the default picker. `message` is shown on the row `open`. */
  function listModels(open = null, message = "") {
    const kept = new Map([...$("p-list").children].map((n) => [n.dataset.id, n]));
    const rows = providers.providers.filter((p) => isSetUp(p) && p.id !== adder?.id).map((p) => {
      const old = kept.get(p.id);
      if (old && dirty.has(`model:${p.id}`)) return old; // unsaved edits stay
      const node = modelCard(p, p.id === open || !!old?.open);
      if (p.id === open) node.show(message);
      return node;
    });
    $("p-list").replaceChildren(...rows);
    const offered = providers.providers.filter((p) => p.offered);
    $("p-default").replaceChildren(
      ...offered.map((p) => new Option(`${p.name} · ${p.model}`, p.id)));
    $("p-default").value = providers.default;
    $("p-default-row").hidden = !offered.length;
  }

  $("p-default").onchange = guard("p-result", async () => {
    providers = await api("PUT", path("providers", $("p-default").value), { default: true });
    changed();
    listModels();
    say("p-result", "New chats will use it.");
  });

  /** A free id: the preset's own for its first model, else one made from the name. */
  function newId(type, name) {
    const preset = byId(type);
    if (preset && !isSetUp(preset)) return type;
    const base = preset
      ? type
      : name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 28) || "custom";
    if (!preset && !byId(base)) return base;
    let n = 2;
    while (byId(`${base}-${n}`)) n++;
    return `${base}-${n}`;
  }

  /** Forget an entry that "Connect" saved but Save never finished. */
  async function cancelAdder() {
    const pending = adder?.id;
    adder = null;
    dirty.delete("model:new");
    $("p-form").replaceChildren();
    $("p-form").hidden = true;
    $("p-add").hidden = false;
    if (!pending) return;
    providers = await api("DELETE", path("providers", pending));
    changed();
    listModels();
  }

  /** The add form. `source` is the model another is being added from. */
  async function openAdder(source = null) {
    if (adder && !discard("model:new")) return;
    await cancelAdder();
    adder = { source, id: null };
    $("p-form").hidden = false;
    $("p-add").hidden = true;
    say("p-result", "");
    const cancel = el("button", { type: "button", textContent: "Cancel" });
    cancel.onclick = guard("p-result", cancelAdder);
    if (source) return chooseType(source.builtin && byId(source.id) ? source.id : `custom-${source.kind}`, cancel);
    const type = el("select", {}, new Option("Choose…", ""), ...TYPES.map(([v, label]) => new Option(label, v)));
    type.onchange = () => type.value && chooseType(type.value, cancel, type);
    $("p-form").replaceChildren(field("Add a model from", type), el("div", { className: "actions" }, cancel));
    type.focus();
  }

  async function chooseType(type, cancel, picker = null) {
    if (adder.id) {
      // Another type after all: drop what was saved for the first.
      const { source } = adder;
      await cancelAdder();
      adder = { source, id: null };
      $("p-form").hidden = false;
      $("p-add").hidden = true;
    }
    const { source } = adder;
    const custom = type.startsWith("custom-") || !!source;
    const start = source ?? byId(type) ?? {
      name: "", kind: type.slice("custom-".length), base_url: "", model: "", off_machine: false,
    };
    const fields = modelFields(
      { ...start, has_key: false, ...(source ? { name: `${source.name} 2`, model: "" } : {}) },
      {
        custom,
        advanced: !source && HOSTED.includes(type),
        keyless: type === "ollama",
        keyHint: source?.has_key ? `Uses the key saved for ${source.name}` : "",
      });
    const model = el("div", { hidden: true }, ...fields.model);
    const body = () => ({
      ...fields.body(),
      ...(custom ? {} : { name: start.name }),
      ...(source ? { key_from: source.id } : {}),
    });
    const connect = el("button", { type: "button", className: "primary", textContent: "Connect" });
    const save = el("button", { type: "button", textContent: "Save", hidden: true });
    connect.onclick = guard("p-result", async () => {
      if (custom && !fields.inputs.name.value.trim()) throw new Error("Enter a name.");
      const mine = adder;
      const id = mine.id ?? newId(type, fields.inputs.name.value);
      // Only a preset's own id brings its protocol with it.
      const protocol = id === type || custom ? {} : { kind: start.kind };
      // Saved switched off, so it can be tested before chats may use it.
      providers = await api("PUT", path("providers", id), { ...body(), ...protocol, enabled: false });
      if (adder !== mine) {
        // Cancelled or closed while it was being saved.
        providers = await api("DELETE", path("providers", id));
        return listModels();
      }
      mine.id = id;
      changed();
      listModels();
      say("p-result", "Connecting…");
      const found = await test(id);
      if (adder !== mine) return;
      fields.offer(found.models);
      if (!fields.inputs.model.value) fields.inputs.model.value = byId(id).model || found.models[0] || "";
      model.hidden = save.hidden = false;
      connect.textContent = "Test again";
      connect.classList.remove("primary");
      save.classList.add("primary");
      // A listed model that is not yet chosen is not a failed connection.
      say("p-result", found.detail, !found.ok && !found.models.length);
    });
    save.onclick = guard("p-result", async () => {
      const name = fields.inputs.model.value.trim();
      if (!name) throw new Error("Choose a model.");
      const mine = adder;
      const id = mine.id;
      mine.id = null; // being kept: Cancel no longer deletes it
      try {
        providers = await api("PUT", path("providers", id), { ...body(), model: name, enabled: true });
      } catch (error) {
        mine.id = id;
        throw error;
      }
      if (adder === mine) await cancelAdder();
      changed();
      listModels(id, byId(id).problem || "Added.");
    });
    const chosen = picker ? [field("Add a model from", picker)] : [el("p", {}, `Another model from ${source.name}`)];
    $("p-form").replaceChildren(
      ...chosen, ...fields.connection, model,
      el("div", { className: "actions" }, connect, save, cancel));
    $("p-form").oninput = (event) => event.target !== picker && dirty.add("model:new");
    $("p-form").querySelector("input:not([type=checkbox])")?.focus();
  }

  $("p-add").onclick = guard("p-result", () => openAdder());

  /* ---------- MCP servers ---------- */

  const RULES = [["off", "Off"], ["confirm", "Ask first"], ["allow", "Run without asking"]];

  function card(server) {
    const key = `server:${server.name}`;
    const rules = { ...server.tools };
    let state = null; // the last answer about its sign-in
    let listed = false;
    let wantsToken = false;
    const result = el("p", { className: "hint", role: "status" });
    const show = (text, bad = false) => {
      result.textContent = text;
      result.classList.toggle("error", bad);
    };
    const enabled = el("input", { type: "checkbox", checked: server.enabled });
    const url = server.command
      ? null
      : el("input", { type: "url", value: server.url ?? "", ariaLabel: `Address of ${server.name}` });
    const token = server.command
      ? null
      : el("input", { type: "password", autocomplete: "off", ariaLabel: `Token for ${server.name}`,
          placeholder: server.has_token ? "Saved. Paste a new token to replace it" : "Token" });
    const useToken = server.command ? null : el("button", { type: "button", className: "link", textContent: "Use a token instead" });
    const blocked = el("p", { className: "callout", hidden: true });
    const tools = el("ul", { className: "tools" });
    const row = (name, description = "") => {
      const choice = el("select", { ariaLabel: `Permission for ${name}` },
        ...RULES.map(([value, label]) => new Option(label, value)));
      choice.value = rules[name] ?? "off";
      choice.dataset.tool = name;
      choice.onchange = () => {
        if (choice.value === "allow" && !confirm(`Let ${name} run without asking? Only do this for tools that just read.`)) {
          choice.value = rules[name] ?? "off";
        }
        rules[name] = choice.value;
      };
      return el("li", {}, el("div", {}, el("code", {}, name), el("small", {}, description)), choice);
    };
    tools.append(...Object.keys(rules).sort().map((name) => row(name)));

    // Sets every tool listed now, to be adjusted one by one and saved like any choice.
    // A tool the server adds later still starts off.
    const every = el("select", {}, new Option("Choose…", ""),
      ...RULES.map(([value, label]) => new Option(label, value)));
    const bulk = el("label", { className: "bulk", hidden: !tools.children.length },
      el("span", {}, "Apply to all tools"), every);
    every.addEventListener("input", (event) => event.stopPropagation()); // no change yet
    every.onchange = () => {
      const value = every.value;
      every.value = "";
      const choices = [...tools.querySelectorAll("select")];
      if (!value || (value === "allow" && !confirm(
        `Let all ${choices.length} listed tools of ${server.name} run without asking, `
        + "including any that change or delete things?"))) return;
      // Off also covers saved tools the server no longer lists, so none comes back on.
      if (value === "off") for (const name of Object.keys(rules)) rules[name] = "off";
      for (const choice of choices) choice.value = rules[choice.dataset.tool] = value;
      dirty.add(key);
      show("Not saved yet. Adjust any tool, then Save.");
    };

    const summary = el("span");
    const badge = el("span", { className: "badge" });
    const count = () => {
      const used = Object.values(rules).filter((r) => r !== "off").length;
      summary.textContent = ` ${enabled.checked ? "" : "(off) "}· ${used} ${used === 1 ? "tool" : "tools"}`;
    };
    count();

    const save = async () => {
      const body = { enabled: enabled.checked, tools: rules };
      if (url) body.url = url.value;
      if (token?.value) body.token = token.value;
      await api("PUT", path("tools", server.name), body);
      if (token) token.value = "";
      dirty.delete(key);
      count();
      changed();
    };
    const button = (label, work, props = {}) => {
      const node = el("button", { type: "button", textContent: label, ...props });
      node.onclick = async () => {
        try {
          await work();
        } catch (error) {
          show(error.message, true);
        }
      };
      return node;
    };
    const signIn = async () => {
      // Signing in leaves this page, and whatever else is being edited with it.
      const others = [...dirty].some((k) => k !== key) || $("t-name").value || $("t-url").value;
      if (others && !confirm("Discard your other unsaved changes and go to the sign-in page?")) return;
      await save();
      show("Opening the sign-in page…");
      const { url: address } = await api("POST", path("tools", server.name, "/signin"), {});
      location.assign(address);
    };
    const listTools = async () => {
      show("Connecting…");
      const found = await api("POST", path("tools", server.name, "/test"), {});
      status(found.status);
      if (found.problem) return show(found.problem, true);
      listed = true;
      tools.replaceChildren(...found.tools.map((t) => row(t.name, t.description)));
      bulk.hidden = !found.tools.length;
      show(`${found.tools.length} tools offered. Choose which to use, then Save.`);
    };
    // The one thing to do next, on the closed card.
    const action = button("", async () => {
      if (state.state === "signin" || state.state === "expired") return signIn();
      node.open = true;
      if (state.state === "token" || state.state === "refused") return token.focus();
      if (state.state === "command") return listTools();
      await check();
    }, { className: "action", hidden: true });
    const status = (next) => {
      state = next;
      const look = SERVER_STATE[next.state] ?? { kind: "" };
      badge.textContent = next.detail;
      badge.dataset.kind = look.kind;
      const signing = next.state === "signin" || next.state === "expired";
      const why = signing ? signInElsewhere(next, access?.port) : "";
      blocked.textContent = why;
      blocked.hidden = !why;
      action.textContent = look.action ?? "";
      action.hidden = !look.action;
      action.disabled = !!why;
      action.classList.toggle("primary", signing);
      if (token) {
        token.hidden = !(wantsToken || server.has_token || next.state === "token" || next.state === "refused");
        useToken.hidden = !token.hidden;
      }
    };
    if (token) {
      token.hidden = !server.has_token;
      useToken.hidden = !!server.has_token;
      useToken.onclick = () => {
        wantsToken = true;
        token.hidden = false;
        useToken.hidden = true;
        token.focus();
      };
    }
    const signOut = (server.has_token || server.oauth) && !server.command
      ? button(`Sign out of ${server.name}`, async () => {
          await api("PUT", path("tools", server.name), { forget_token: true });
          dirty.delete(key);
          changed();
          await loadServers();
        })
      : null;
    const node = el("details", { className: "server" },
      el("summary", {},
        el("span", { className: "what" }, el("b", {}, server.name), summary, badge),
        action),
      blocked,
      el("label", { className: "check" }, enabled, " Enabled"),
      url, token, useToken,
      server.command ? el("p", { className: "hint" }, `Runs the command ${server.command} (see mcp.json)`) : null,
      bulk,
      tools,
      el("p", { className: "hint" }, "“Ask first” needs your click. Use it for anything that changes something."),
      el("div", { className: "actions" },
        button("Save", async () => {
          await save();
          show("Saved.");
          await check();
        }, { className: "primary" }),
        button("Test", async () => {
          await save();
          await listTools();
        }),
        signOut,
        button("Remove", async () => {
          if (!confirm(`Remove ${server.name}?`)) return;
          await api("DELETE", path("tools", server.name));
          dirty.delete(key);
          node.remove();
          changed();
          await loadServers();
        }, { className: "remove" })),
      result);
    // A button on the summary must not also open or close the card.
    action.addEventListener("click", (event) => event.preventDefault());
    node.addEventListener("input", () => dirty.add(key));
    // Show what an address offers without having to ask. Commands run only on request.
    node.addEventListener("toggle", () => {
      if (node.open && !listed && !server.command && state?.state === "connected") {
        listTools().catch((error) => show(error.message, true));
      }
    });
    const check = async () => {
      badge.textContent = "Checking…";
      const answer = await api("GET", path("tools", server.name, "/status")).catch(() => null);
      if (answer) status(answer.status);
      else badge.textContent = "";
    };
    node.dataset.name = server.name;
    node.check = check;
    return node;
  }

  async function loadServers() {
    try {
      const { servers, file } = await api("GET", "tools");
      // Cards with unsaved edits are kept as they are.
      const kept = new Map([...$("t-list").children].map((n) => [n.dataset.name, n]));
      const nodes = servers.map((s) => (dirty.has(`server:${s.name}`) && kept.get(s.name)) || card(s));
      $("t-list").replaceChildren(...nodes);
      say("t-result", servers.length ? "" : "No MCP servers yet. Add one by its address.");
      $("t-file").textContent = file;
      for (const node of nodes) node.check();
    } catch (error) {
      $("t-list").replaceChildren();
      say("t-result", error.message, true);
    }
  }

  const adding = (open) => {
    $("t-form").hidden = !open;
    $("t-add").hidden = open;
    $("t-name").value = $("t-url").value = "";
    say("t-result", "");
  };
  $("t-add").onclick = () => {
    adding(true);
    $("t-name").focus();
  };
  $("t-cancel").onclick = () => adding(false);
  $("t-connect").onclick = guard("t-result", async () => {
    const name = $("t-name").value.trim();
    if (!name || !$("t-url").value) throw new Error("Enter a name and an address.");
    if ([...$("t-list").children].some((n) => n.dataset.name === name)) {
      throw new Error("That name is taken.");
    }
    await api("PUT", path("tools", name), { url: $("t-url").value });
    adding(false);
    changed();
    await loadServers();
    const added = [...$("t-list").children].find((n) => n.dataset.name === name);
    if (added) added.open = true;
    await added?.check();
    added?.dispatchEvent(new Event("toggle"));
  });

  /* ---------- instructions ---------- */

  function showInstructions() {
    dirty.delete("instructions");
    $("i-text").value = instructions.text;
    $("i-text").maxLength = instructions.limit;
    $("i-reset").disabled = !instructions.changed;
    say("i-result", "");
  }

  $("i-text").addEventListener("input", () => dirty.add("instructions"));
  $("i-save").onclick = guard("i-result", async () => {
    instructions = await api("PUT", "instructions", { text: $("i-text").value });
    changed();
    showInstructions();
    say("i-result", "Saved.");
  });
  $("i-reset").onclick = guard("i-result", async () => {
    if (!confirm("Replace your instructions with the default ones?")) return;
    instructions = await api("DELETE", "instructions");
    changed();
    showInstructions();
    say("i-result", "Default restored.");
  });

  /* ---------- access ---------- */

  let access = null;

  function fillAccess() {
    const a = access;
    dirty.delete("access");
    const where = !a.enabled
      ? "No sign-in. Only this computer can use the assistant."
      : a.listening
        ? `Sign-in required. On your network at ${a.address || `port ${a.port}`}`
        : "Sign-in required. Only this computer, or a proxy running on it, can connect.";
    $("a-state").textContent = a.editable
      ? where
      : `${where} Change this on the computer running the assistant, at http://localhost:${a.port}/client/`;
    $("a-fields").disabled = !a.editable;
    $("a-user").value = a.username;
    $("a-password").value = $("a-again").value = $("a-current").value = "";
    $("a-current-row").hidden = !a.enabled;
    $("a-remove").hidden = !a.enabled;
    $("a-lan").checked = a.fixed ? a.listening : a.lan;
    $("a-lan").disabled = !a.enabled || a.fixed;
    $("a-names").value = a.names.join(", ");
    $("a-names").disabled = $("a-network").disabled = !a.enabled;
    if (a.fixed) say("a-result", "VOICE_HOST is set, so it decides who can connect.");
    $("sign-out").hidden = !a.enabled;
    $("who").textContent = a.username;
  }

  /** After a change that restarts the server, wait until it answers again. */
  async function restarted(wanted) {
    const before = access.started;
    say("a-result", "Restarting…");
    for (let tries = 0; tries < 90; tries++) {
      await new Promise((done) => setTimeout(done, 1000));
      const next = await api("GET", "access").catch(() => null);
      if (next && next.started !== before) {
        access = next;
        changed();
        fillAccess();
        if (next.listening !== wanted) {
          say("a-result", "Could not listen on the network: is the port in use? See the log.", true);
        } else say("a-result", wanted ? "Open to your network." : "Only this computer now.");
        return;
      }
    }
    say("a-result", "The server did not come back. Check its log.", true);
  }

  async function saveAccess(method, resource, body) {
    const answer = await api(method, resource, { ...body, current: $("a-current").value });
    access = answer;
    changed();
    fillAccess();
    if (answer.restarting) await restarted(answer.lan && answer.enabled);
    else say("a-result", "Saved.");
  }

  $("tab-access").addEventListener("input", () => dirty.add("access"));
  $("a-save").onclick = guard("a-result", async () => {
    if ($("a-password").value !== $("a-again").value) throw new Error("The new passwords differ.");
    await saveAccess("PUT", "access/password", {
      username: $("a-user").value,
      password: $("a-password").value,
    });
  });
  $("a-remove").onclick = guard("a-result", async () => {
    if (!confirm("Remove the sign-in? Only this computer will be able to connect.")) return;
    await saveAccess("DELETE", "access/password", {});
  });
  $("a-network").onclick = guard("a-result", () =>
    saveAccess("PUT", "access/network", {
      lan: $("a-lan").checked,
      names: $("a-names").value.split(",").map((n) => n.trim()).filter(Boolean),
    }));

  return {
    async providers() {
      providers = await api("GET", "providers");
      return providers;
    },
    async open(provider) {
      dirty.clear();
      // Nothing from last time may be edited while this loads.
      $("p-list").replaceChildren();
      $("t-list").replaceChildren();
      $("i-text").value = "";
      await cancelAdder();
      say("p-result", "");
      adding(false);
      await this.providers();
      // Open the model in use if it still needs something.
      listModels(byId(provider)?.problem ? provider : null);
      instructions = await api("GET", "instructions");
      showInstructions();
      say("a-result", "");
      access = await api("GET", "access");
      fillAccess();
      await loadServers();
    },
    // Closing for good: nothing half added is left behind.
    closing: () => cancelAdder(),
    unsaved: () => dirty.size > 0 || !!adder?.id || !!$("t-name").value || !!$("t-url").value,
  };
}
