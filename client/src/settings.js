/** The Models and Tools tabs of Settings. Keys and tokens only ever go to the server. */
import { api, el } from "./api.js";

const NEW = "+new";

export function createSettings({ changed }) {
  const $ = (id) => document.getElementById(id);
  let providers = { default: "", providers: [] };
  let selected = null;

  const say = (id, text, bad = false) => {
    $(id).textContent = text;
    $(id).classList.toggle("error", bad);
  };

  /* ---------- models ---------- */

  const current = () => providers.providers.find((p) => p.id === selected);

  function fill() {
    const p = current();
    const custom = !p || !p.builtin;
    $("p-new-id-row").hidden = !!p;
    $("p-new-id").value = "";
    $("p-name").value = p?.name ?? "";
    $("p-kind").value = p?.kind ?? "openai";
    $("p-kind").disabled = !custom;
    $("p-url").value = p?.base_url ?? "";
    $("p-model").value = p?.model ?? "";
    $("p-key").value = "";
    $("p-key").placeholder = p?.has_key ? "Saved. Leave empty to keep it" : "None saved";
    $("p-forget").hidden = !p?.has_key;
    $("p-off").checked = !!p?.off_machine;
    $("p-default").checked = !!p && providers.default === p.id;
    $("p-remove").hidden = !p;
    $("p-remove").textContent = custom ? "Remove" : "Reset";
    $("p-models").replaceChildren();
    say("p-result", p?.problem ?? "");
  }

  function list() {
    $("p-list").replaceChildren(
      ...providers.providers.map((p) => new Option(p.name, p.id)),
      new Option("Add a custom endpoint…", NEW)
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
      default: $("p-default").checked,
      ...extra,
    };
    if (!$("p-kind").disabled) body.kind = $("p-kind").value;
    if ($("p-key").value) body.key = $("p-key").value;
    providers = await api("PUT", `providers/${encodeURIComponent(id)}`, body);
    selected = id;
    changed();
    list();
  }

  const guard = (target, work) => async (event) => {
    event?.preventDefault();
    try {
      await work();
    } catch (error) {
      say(target, error.message, true);
    }
  };

  $("p-list").onchange = () => {
    selected = $("p-list").value;
    fill();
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
    const result = await api("POST", `providers/${selected}/test`, {});
    $("p-models").replaceChildren(...result.models.map((m) => new Option(m, m)));
    say("p-result", result.detail, !result.ok);
  });
  $("p-remove").onclick = guard("p-result", async () => {
    if (!confirm("Remove these settings and the saved key?")) return;
    providers = await api("DELETE", `providers/${selected}`);
    selected = providers.default;
    changed();
    list();
  });

  /* ---------- tools ---------- */

  const RULES = [["off", "Off"], ["confirm", "Ask first"], ["allow", "Run without asking"]];

  function card(server) {
    const rules = { ...server.tools };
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
          placeholder: server.has_token ? "Signed in. Paste a new token to replace it" : "Token, if it needs one" });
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
    const count = () => {
      const used = Object.values(rules).filter((r) => r !== "off").length;
      summary.textContent = ` ${enabled.checked ? "" : "(off) "}· ${used} tools in use`;
    };
    count();

    const save = async () => {
      const body = { enabled: enabled.checked, tools: rules };
      if (url) body.url = url.value;
      if (token?.value) body.token = token.value;
      await api("PUT", `tools/${encodeURIComponent(server.name)}`, body);
      count();
      changed();
    };
    const button = (label, work) => {
      const node = el("button", { type: "button", textContent: label });
      node.onclick = async () => {
        try {
          await work();
        } catch (error) {
          show(error.message, true);
        }
      };
      return node;
    };
    const test = button("Test and list tools", async () => {
      await save();
      show("Connecting…");
      const found = await api("POST", `tools/${encodeURIComponent(server.name)}/test`, {});
      if (found.problem) return show(found.problem, true);
      tools.replaceChildren(...found.tools.map((t) => row(t.name, t.description)));
      show(`Connected. ${found.tools.length} tools offered. Choose which to use, then Save.`);
    });
    const forget = server.has_token && !server.command
      ? button("Sign out", async () => {
          await api("PUT", `tools/${encodeURIComponent(server.name)}`, { forget_token: true });
          changed();
          await loadTools();
        })
      : null;
    return el("details", { className: "server" },
      el("summary", {}, el("b", {}, server.name), summary),
      el("label", { className: "check" }, enabled, " Enabled"),
      url, token,
      server.command ? el("p", { className: "hint" }, `Runs: ${server.command} (change this in mcp.json)`) : null,
      tools,
      el("div", { className: "row" },
        test,
        button("Save", async () => {
          await save();
          show("Saved.");
        }),
        forget,
        button("Remove", async () => {
          if (!confirm(`Remove ${server.name}?`)) return;
          await api("DELETE", `tools/${encodeURIComponent(server.name)}`);
          changed();
          await loadTools();
        })),
      result);
  }

  async function loadTools() {
    try {
      const { servers, file } = await api("GET", "tools");
      $("t-list").replaceChildren(...servers.map(card));
      say("t-result", servers.length ? "" : "No tool servers yet.");
      $("t-file").textContent = file;
    } catch (error) {
      $("t-list").replaceChildren();
      say("t-result", error.message, true);
    }
  }

  $("t-add").onclick = guard("t-result", async () => {
    const name = $("t-name").value.trim();
    if (!name || !$("t-url").value) throw new Error("Enter a name and an address.");
    await api("PUT", `tools/${encodeURIComponent(name)}`, { url: $("t-url").value });
    $("t-name").value = $("t-url").value = "";
    changed();
    await loadTools();
    for (const node of $("t-list").children) {
      if (node.querySelector("b").textContent === name) node.open = true;
    }
  });

  return {
    async providers() {
      providers = await api("GET", "providers");
      return providers;
    },
    async open(provider) {
      await this.providers();
      selected = provider ?? providers.default;
      list();
      await loadTools();
    },
  };
}
