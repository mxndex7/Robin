import { call } from "./bridge.js";
import { toast } from "./toast.js";

const NAMED_KEYS = {
  Space: "Space", Tab: "Tab", PageUp: "PageUp", PageDown: "PageDown", Home: "Home", End: "End",
  Insert: "Insert", Delete: "Delete", ArrowUp: "Up", ArrowDown: "Down", ArrowLeft: "Left", ArrowRight: "Right",
};

function keyName(code) {
  const match = /^Key([A-Z])$/.exec(code) || /^Digit(\d)$/.exec(code);
  if (match) return match[1];
  if (/^F\d{1,2}$/.test(code)) return code;
  return NAMED_KEYS[code] || "";
}

export function createHotkeyEditor(id, method) {
  const input = document.getElementById(`${id}-input`);
  const button = document.getElementById(`${id}-save`);
  const error = document.getElementById(`${id}-error`);
  let saved = "";
  let captured = "";
  let saving = false;

  function showError(message = "") {
    error.hidden = !message;
    error.textContent = message;
  }

  function set(value, message) {
    saved = value || "";
    captured = "";
    input.value = saved;
    button.disabled = true;
    showError(message);
  }

  input.addEventListener("keydown", (event) => {
    const plainTab = event.key === "Tab" && !event.ctrlKey && !event.altKey && !event.metaKey;
    if (event.key === "Escape" || plainTab) return;
    event.preventDefault();
    event.stopPropagation();
    if (saving) return;
    const modifiers = [event.ctrlKey && "Ctrl", event.altKey && "Alt", event.shiftKey && "Shift", event.metaKey && "Win"].filter(Boolean);
    const key = keyName(event.code);
    if (!key) {
      input.value = modifiers.length ? `${modifiers.join("+")}+…` : captured || saved;
      return;
    }
    captured = [...modifiers, key].join("+");
    input.value = captured;
    button.disabled = captured === saved;
    showError();
  });

  input.addEventListener("keyup", () => {
    if (input.value.endsWith("…")) input.value = captured || saved;
  });

  button.addEventListener("click", async () => {
    if (saving || !captured || captured === saved) return;
    saving = true;
    button.disabled = true;
    const result = await call(method, captured).catch(() => null);
    saving = false;
    if (!result?.ok) {
      button.disabled = false;
      showError(result?.error || "Não foi possível trocar o atalho.");
      return;
    }
    set(result.hotkey, "");
    toast(`Atalho salvo · ${result.hotkey}`, { iconName: "key" });
  });

  return { set };
}
