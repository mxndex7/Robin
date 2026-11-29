import { call, on } from "./bridge.js";
import { openLayer, trapFocus } from "./overlay.js";
import { toast } from "./toast.js";

export function createCaptures() {
  const get = (part) => document.getElementById(`captures-${part}`);
  const overlay = get("overlay");
  const modal = get("modal");
  const list = get("list");
  const status = get("status");
  const pending = get("pending");
  const complete = get("resolved");
  let close = null;
  let resolving = false;
  let resolved = false;
  let version = 0;

  async function quickCapture() {
    const result = await call("quick_capture").catch(() => null);
    if (!result?.ok) toast(result?.error || "Não foi possível abrir a barra de captura.", { tone: "error" });
  }

  async function refresh({ focus = false } = {}) {
    if (!close) return;
    const ticket = ++version;
    const filter = resolved;
    const result = await call("list_captures", filter).catch(() => null);
    if (ticket !== version || !close) return;
    if (!result?.ok) {
      status.textContent = result?.error || "Não foi possível listar as capturas.";
      list.replaceChildren();
      return;
    }
    status.textContent = result.items.length ? "" : filter ? "Nenhuma captura resolvida." : "Nenhuma captura para revisar.";
    list.replaceChildren(...result.items.map((item) => {
      const row = document.createElement("li");
      row.className = "captures-panel__entry";
      const text = document.createElement("p");
      text.textContent = item.text;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn--secondary btn--sm";
      button.textContent = filter ? "Reabrir" : "Resolver";
      button.setAttribute("aria-label", `${button.textContent} captura`);
      button.addEventListener("click", async () => {
        if (resolving) return;
        resolving = true;
        button.disabled = true;
        const mutation = await call("set_capture_resolved", item.id, !filter).catch(() => null);
        resolving = false;
        button.disabled = false;
        if (!mutation?.ok) {
          toast(mutation?.error || "Não foi possível atualizar a captura.", { tone: "error" });
          return;
        }
        refresh({ focus: true });
      });
      row.append(text, button);
      return row;
    }));
    if (focus) (list.querySelector("button") || (resolved ? complete : pending)).focus();
  }

  function setFilter(value) {
    resolved = value;
    pending.setAttribute("aria-pressed", String(!resolved));
    complete.setAttribute("aria-pressed", String(resolved));
    status.textContent = "Carregando capturas…";
    list.replaceChildren();
    refresh();
  }

  function open() {
    if (close) return;
    overlay.hidden = false;
    close = openLayer({ element: modal, onClose: () => {
      version += 1;
      close = null;
      overlay.hidden = true;
    } });
    setFilter(false);
    pending.focus();
  }

  get("close").addEventListener("click", () => close?.());
  get("add").addEventListener("click", quickCapture);
  pending.addEventListener("click", () => setFilter(false));
  complete.addEventListener("click", () => setFilter(true));
  modal.addEventListener("keydown", (event) => trapFocus(modal, event));
  on("onCapturesChanged", () => { if (!resolving) refresh(); });
  return { open, quickCapture };
}
