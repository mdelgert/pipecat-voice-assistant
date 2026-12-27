/** The Models, MCP Servers, Instructions and Access tabs of Settings.
 *
 * Keys and tokens only ever go to the server. Edits not yet saved are tracked, so
 * closing the panel or picking something else never drops them without asking.
 */
import { api, el } from "./api.js";

const NEW = "+new";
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
    ? `This server signs you in on the computer running the assistant. Open http://127.0.0.1:${port}/client/ in a browser there and sign in.`
    : "";
}

export function createSettings({ changed }) {
  const $ = (id) => document.getElementById(id);
  const dirty = new Set(); // "model", "instructions", "server:name"
  let providers = { default: "", providers: [] };
  let selected = null;
  let copying = null; // the provider a new model is being added from
  let instructions = { active: "default", profiles: [], always: "" };
  let profile = null;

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

  const current = () => providers.providers.find((p) => p.id === selected);

  function fill() {
    const p = current();
    const from = !p && copying;
    const shown = p ?? from;
    const custom = !p || !p.builtin;
    dirty.delete("model");
    $("p-new-id-row").hidden = !!p;
    $("p-new-id").value = "";
    $("p-name").value = p?.name ?? from?.name ?? "";
    $("p-kind").value = shown?.kind ?? "openai";
    $("p-kind").disabled = !custom;
    $("p-url").value = shown?.base_url ?? "";
    $("p-model").value = p?.model ?? "";
    $("p-key").value = "";
    $("p-key").placeholder = p?.has_key
      ? "Saved. Leave empty to keep it"
      : from?.has_key
        ? `Uses the key saved for ${from.name}`
        : "None saved";
    $("p-forget").hidden = !p?.has_key;
    $("p-off").checked = !!shown?.off_machine;
    $("p-enabled").checked = p ? p.enabled : true;
    $("p-default").checked = !!p && providers.default === p.id;
    $("p-remove").hidden = !p;
    $("p-remove").textContent = custom ? "Remove" : "Reset";
    $("p-copy").hidden = !p || !!p.problem;
    $("p-models").replaceChildren();
    say("p-result", p ? p.problem : "");
  }

  function list() {
    const group = (label, members) =>
      members.length
        ? el("optgroup", { label },
            ...members.map((p) => new Option(p.model ? `${p.name} · ${p.model}` : p.name, p.id)))
        : null;
    const all = providers.providers;
    $("p-list").replaceChildren(
      ...[
        group("Models offered in chats", all.filter((p) => p.offered)),
        group("Turned off", all.filter((p) => !p.problem && !p.enabled)),
        group("Available to set up", all.filter((p) => p.problem)),
        new Option("Add a custom endpoint…", NEW),
      ].filter(Boolean)
    );
    $("p-list").value = current() ? selected : NEW;
    fill();
  }

  async function save(extra = {}) {
    const id = current() ? selected : $("p-new-id").value.trim().toLowerCase();
    if (!id) throw new Error("Give the endpoint a short id.");
    if (!current() && providers.providers.some((p) => p.id === id)) throw new Error("That id is taken.");
    const body = {
      name: $("p-name").value || id,
      base_url: $("p-url").value,
      model: $("p-model").value,
      off_machine: $("p-off").checked,
      enabled: $("p-enabled").checked,
      default: $("p-default").checked,
      ...extra,
    };
    if (!$("p-kind").disabled) body.kind = $("p-kind").value;
    if ($("p-key").value) body.key = $("p-key").value;
    else if (!current() && copying) body.key_from = copying.id;
    providers = await api("PUT", path("providers", id), body);
    selected = id;
    copying = null;
    changed();
    list();
  }

  $("tab-models").addEventListener("input", (event) => {
    if (event.target.id !== "p-list") dirty.add("model");
  });
  $("p-list").onchange = () => {
    if (!discard("model")) {
      $("p-list").value = current() ? selected : NEW;
      return;
    }
    selected = $("p-list").value;
    copying = null;
    fill();
  };
  $("p-copy").onclick = () => {
    if (!discard("model")) return;
    copying = current();
    selected = NEW;
    list();
    $("p-new-id").focus();
    say("p-result", "Give it a short id and a model name, then Save and test.");
  };
  $("p-save").onclick = guard("p-result", async () => {
    await save();
    say("p-result", current().problem || "Saved.");
  });
  $("p-forget").onclick = guard("p-result", async () => {
    await save({ forget_key: true });
    say("p-result", "Key removed.");
  });
  $("p-test").onclick = guard("p-result", async () => {
    await save();
    say("p-result", "Testing…");
    const result = await api("POST", path("providers", selected, "/test"), {});
    $("p-models").replaceChildren(...result.models.map((m) => new Option(m, m)));
    say("p-result", result.detail, !result.ok);
  });
  $("p-remove").onclick = guard("p-result", async () => {
    if (!confirm("Remove these settings and the saved key?")) return;
    providers = await api("DELETE", path("providers", selected));
    selected = providers.default;
    changed();
    list();
  });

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
      choice.onchange = () => {
        if (choice.value === "allow" && !confirm(`Let ${name} run without asking? Only do this for tools that just read.`)) {
          choice.value = rules[name] ?? "off";
        }
        rules[name] = choice.value;
      };
      return el("li", {}, el("div", {}, el("code", {}, name), el("small", {}, description)), choice);
    };
    tools.append(...Object.keys(rules).sort().map((name) => row(name)));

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

  const chosen = () => instructions.profiles.find((p) => p.id === profile);

  function fillProfile() {
    const p = chosen();
    dirty.delete("instructions");
    $("i-name").value = p.name;
    $("i-text").value = p.text;
    $("i-text").maxLength = instructions.limit;
    $("i-always").textContent = instructions.always;
    $("i-use").disabled = p.id === instructions.active;
    $("i-reset").textContent = p.builtin ? "Reset" : "Remove";
    $("i-reset").disabled = p.builtin && !p.changed;
    say("i-result", p.id === instructions.active ? "In use." : "Not in use.");
  }

  function listProfiles() {
    $("i-list").replaceChildren(
      ...instructions.profiles.map(
        (p) => new Option(`${p.name}${p.id === instructions.active ? " (in use)" : ""}`, p.id))
    );
    if (!chosen()) profile = instructions.active;
    $("i-list").value = profile;
    fillProfile();
  }

  async function saveProfile(id, extra = {}) {
    instructions = await api("PUT", path("instructions", id), {
      name: $("i-name").value,
      text: $("i-text").value,
      ...extra,
    });
    profile = id;
    if (id === instructions.active) changed();
    listProfiles();
  }

  $("tab-instructions").addEventListener("input", (event) => {
    if (event.target.id !== "i-list") dirty.add("instructions");
  });
  $("i-list").onchange = () => {
    if (!discard("instructions")) {
      $("i-list").value = profile;
      return;
    }
    profile = $("i-list").value;
    fillProfile();
  };
  $("i-save").onclick = guard("i-result", async () => {
    await saveProfile(profile);
    say("i-result", "Saved.");
  });
  $("i-use").onclick = guard("i-result", async () => {
    await saveProfile(profile, { active: true });
    changed();
  });
  $("i-new").onclick = guard("i-result", async () => {
    const taken = new Set(instructions.profiles.map((p) => p.id));
    let n = 1;
    while (taken.has(`custom-${n}`)) n++;
    if (instructions.profiles.some((p) => p.name === $("i-name").value)) {
      $("i-name").value = `${$("i-name").value} ${n + 1}`.slice(0, 60);
    }
    await saveProfile(`custom-${n}`);
    say("i-result", "Saved as a new profile.");
  });
  $("i-reset").onclick = guard("i-result", async () => {
    const p = chosen();
    const question = p.builtin ? `Put "${p.name}" back as it was?` : `Remove "${p.name}"?`;
    if (!confirm(question)) return;
    const active = p.id === instructions.active;
    instructions = await api("DELETE", path("instructions", p.id));
    if (active) changed();
    listProfiles();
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
    const signOut = $("sign-out");
    signOut.hidden = !a.enabled;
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
      $("i-list").replaceChildren();
      $("t-list").replaceChildren();
      adding(false);
      await this.providers();
      selected = provider ?? providers.default;
      copying = null;
      list();
      instructions = await api("GET", "instructions");
      profile = instructions.active;
      listProfiles();
      say("a-result", "");
      access = await api("GET", "access");
      fillAccess();
      await loadServers();
    },
    unsaved: () => dirty.size > 0 || !!$("t-name").value || !!$("t-url").value,
  };
}
