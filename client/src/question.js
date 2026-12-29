// A question an MCP server asks, shown as it was sent. Only the person answers:
// Accept, Decline, or anything else (Cancel, Escape, a closed page), which is cancel.
// A link is shown in full and opened only by the button; nothing fetches it first.
import { el } from "./api.js";

const $ = (id) => document.getElementById(id);
const INPUT = { email: "email", uri: "url", date: "date", "date-time": "datetime-local" };

export function createQuestion(send) {
  const dialog = $("question");
  let asked = null; // what is on screen
  let inputs = []; // one reader per field of the form

  /** Nothing is chosen for the person, unless the server suggested it. */
  function control(field) {
    const { type, options } = field;
    if (type === "choices") {
      const boxes = options.map((o) => {
        const box = el("input", { type: "checkbox", value: o.value });
        box.checked = !!field.default?.includes(o.value);
        return box;
      });
      const picked = () => boxes.filter((b) => b.checked).map((b) => b.value);
      const check = () => {
        const n = picked().length;
        const least = Math.max(field.minItems ?? 0, field.required ? 1 : 0);
        boxes[0].setCustomValidity(
          (n || field.required) && n < least ? `Pick at least ${least}.`
          : n > (field.maxItems ?? n) ? `Pick at most ${field.maxItems}.` : "");
      };
      boxes.forEach((b) => (b.onchange = check));
      check();
      return {
        nodes: boxes.map((box, i) => el("label", { className: "pick" }, box, ` ${options[i].label}`)),
        read: () => (picked().length ? picked() : undefined),
      };
    }
    if (type === "boolean" || type === "choice") {
      const choices = type === "boolean"
        ? [{ value: "true", label: "Yes" }, { value: "false", label: "No" }] : options;
      const select = el("select", { required: field.required },
        el("option", { value: "", textContent: "Choose…" }),
        ...choices.map((o) => el("option", { value: o.value, textContent: o.label })));
      if (field.default !== undefined) select.value = String(field.default);
      const read = () => {
        if (select.selectedIndex < 1) return undefined;
        return type === "boolean" ? select.value === "true" : select.value;
      };
      return { nodes: [select], read };
    }
    const number = type === "number" || type === "integer";
    const input = el("input", {
      type: number ? "number" : INPUT[field.format] ?? "text",
      required: field.required,
      autocomplete: "off",
    });
    if (number) {
      input.step = type === "integer" ? "1" : "any";
      if (field.minimum !== undefined) input.min = field.minimum;
      if (field.maximum !== undefined) input.max = field.maximum;
    } else {
      if (field.minLength !== undefined) input.minLength = field.minLength;
      if (field.maxLength !== undefined) input.maxLength = field.maxLength;
    }
    // A date and time is typed in local time and sent with its zone.
    const local = (iso) => {
      const d = new Date(iso);
      return Number.isNaN(d.valueOf()) ? "" : new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    };
    if (field.default !== undefined) input.value = field.format === "date-time" ? local(field.default) : field.default;
    const read = () => {
      if (input.value === "") return undefined;
      if (number) return input.valueAsNumber;
      return field.format === "date-time" ? new Date(input.value).toISOString() : input.value;
    };
    return { nodes: [input], read };
  }

  function row(field) {
    const { nodes, read } = control(field);
    inputs.push([field.name, read]);
    const title = field.required ? field.title : `${field.title} (optional)`;
    const hint = field.description ? el("small", { textContent: field.description }) : null;
    // A label around one control names it; a group of boxes needs a fieldset.
    return field.type === "choices"
      ? el("fieldset", {}, el("legend", { textContent: title }), hint, ...nodes)
      : el("label", { className: "field" }, el("span", { textContent: title }), hint, ...nodes);
  }

  function close() {
    asked = null;
    if (dialog.open) dialog.close("");
  }

  function open(question) {
    close();
    asked = question;
    inputs = [];
    const link = question.mode === "url";
    $("question-server").textContent = question.server;
    $("question-message").textContent = question.message;
    $("question-fields").replaceChildren(...(question.fields ?? []).map(row));
    $("question-link").hidden = !link;
    $("question-host").textContent = link ? question.host : "";
    $("question-url").textContent = link ? question.url : "";
    $("question-plain").hidden = !link || question.url.startsWith("https:");
    $("question-secret").hidden = !question.fields?.length;
    $("question-minutes").textContent = Math.round(question.seconds / 60) || 1;
    const accept = $("question-accept");
    accept.textContent = link ? "Open link" : "Accept";
    // A click already on its way to another button must not answer anything.
    accept.disabled = true;
    setTimeout(() => asked === question && (accept.disabled = false), 700);
    dialog.returnValue = "";
    dialog.showModal();
  }

  for (const action of ["cancel", "decline"]) $(`question-${action}`).onclick = () => dialog.close(action);

  $("question-form").onsubmit = () => {
    // Here, in the click itself, or the browser blocks the new tab.
    if (asked?.mode === "url") window.open(asked.url, "_blank", "noopener,noreferrer");
  };

  dialog.onclose = () => {
    if (!asked) return;
    const action = ["accept", "decline"].includes(dialog.returnValue) ? dialog.returnValue : "cancel";
    const answer = { id: asked.id, action };
    if (action === "accept" && asked.mode === "form") {
      answer.content = Object.fromEntries(
        inputs.map(([name, read]) => [name, read()]).filter(([, value]) => value !== undefined));
    }
    asked = null;
    send(answer);
  };

  return { open, close, closed: (id) => asked?.id === id && close() };
}
