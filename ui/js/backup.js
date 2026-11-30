import { call } from "./bridge.js";

const GROUPS = {
  conversations: "Conversas",
  memory: "Memória",
  core: "Núcleo",
  captures: "Capturas rápidas",
  resume_points: "Pontos de retomada",
};

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

export function createBackupSettings() {
  const get = (name) => document.getElementById(`backup-${name}`);
  const section = get("settings");
  const exportButton = get("export");
  const previewButton = get("preview");
  const cancelButton = get("cancel");
  const status = get("status");
  const previous = get("previous");
  const form = get("form");
  const groups = get("groups");
  const confirm = get("stage");
  const dismiss = get("close-preview");
  let available = false;
  let pending = false;
  let canRestore = true;
  let busy = false;
  let preview = null;

  function renderControls() {
    exportButton.disabled = busy;
    previewButton.disabled = busy || pending || !canRestore;
    cancelButton.hidden = !pending;
    cancelButton.disabled = busy;
    const adds = preview && Object.values(preview.summary).some((group) => group.new);
    const choices = [...groups.querySelectorAll("select")];
    confirm.disabled = busy || pending || !canRestore || !(adds || choices.some((select) => select.value === "backup"));
    dismiss.disabled = busy;
    for (const select of choices) select.disabled = busy;
  }

  function clearPreview() {
    preview = null;
    form.hidden = true;
    groups.replaceChildren();
    renderControls();
  }

  function showPreview(value) {
    preview = value;
    get("name").textContent = value.name;
    const date = new Date(value.created_at);
    get("date").hidden = !Number.isFinite(date.getTime());
    get("date").textContent = get("date").hidden ? "" : `Exportado em ${date.toLocaleString("pt-BR")}`;
    groups.replaceChildren();
    for (const [key, title] of Object.entries(GROUPS)) {
      const group = value.summary[key];
      if (!(group.new || group.same || group.conflicts || group.protected)) continue;
      const row = element("div", "", "backup-preview__group");
      const count = [
        group.new && `${group.new} a acrescentar`,
        group.same && `${group.same} ${group.same === 1 ? "item idêntico" : "itens idênticos"}`,
        group.conflicts && `${group.conflicts} com versões diferentes`,
        group.protected && `${group.protected} mantidos neste PC por conflito de identidade`,
      ].filter(Boolean);
      row.append(element("p", title, "setting-row__title"), element("p", count.join(" · "), "field-hint"));
      if (group.conflicts) {
        const select = element("select", "", "input");
        select.setAttribute("aria-label", `Versões diferentes em ${title}`);
        select.dataset.group = key;
        select.append(new Option("Manter versões deste PC", "local"), new Option("Usar versões do backup", "backup"));
        select.addEventListener("change", renderControls);
        row.append(select);

        const examples = element("details", "", "backup-preview__examples field-hint");
        examples.append(element("summary", group.conflicts > group.examples.length ? "Ver exemplos" : "Ver diferenças"));
        for (const [local, backup] of group.examples) {
          examples.append(element("p", `Neste PC — ${local || "(vazio)"}`),
            element("p", `No backup — ${backup || "(vazio)"}`));
        }
        row.append(examples);
      }
      groups.append(row);
    }
    if (!groups.childElementCount) groups.append(element("p", "Este backup não tem dados para acrescentar.", "field-hint"));
    form.hidden = false;
    renderControls();
    form.querySelector("select, #backup-close-preview").focus();
  }

  async function refresh(enabled = available, message = "") {
    available = Boolean(enabled);
    section.hidden = !available;
    if (!available) return;
    const result = await call("backup_status").catch(() => null);
    if (!result?.ok) {
      status.textContent = result?.error || "Não foi possível consultar o estado do backup.";
      return;
    }
    pending = result.pending;
    canRestore = result.can_restore;
    if (pending || !canRestore) clearPreview();
    previous.hidden = !result.previous;
    previous.textContent = result.previous ? `Cópia anterior — ${result.previous}` : "";
    status.textContent = message || result.result?.message || (pending
      ? "Restauração agendada. Saia pelo menu da bandeja e abra o Robin de novo."
      : canRestore ? "" : "Para restaurar localmente, desconecte o Supabase deste PC.");
    renderControls();
  }

  async function perform(method, ...args) {
    if (busy) return null;
    busy = true;
    renderControls();
    try {
      const result = await call(method, ...args);
      if (result?.ok) return result;
      status.textContent = result?.error || "Não foi possível concluir a operação.";
      return null;
    } catch {
      status.textContent = "Não foi possível concluir a operação.";
      return null;
    } finally {
      busy = false;
      renderControls();
    }
  }

  exportButton.addEventListener("click", async () => {
    const result = await perform("export_backup");
    if (result && !result.cancelled) status.textContent = `Backup exportado em ${result.name}.`;
  });

  previewButton.addEventListener("click", async () => {
    const result = await perform("preview_backup");
    if (result?.preview) {
      status.textContent = "";
      showPreview(result.preview);
    }
  });

  dismiss.addEventListener("click", () => {
    clearPreview();
    previewButton.focus();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!preview || confirm.disabled) return;
    const replace = [...groups.querySelectorAll("select")].filter((select) => select.value === "backup")
      .map((select) => select.dataset.group);
    if (await perform("stage_backup_restore", preview.token, replace)) {
      clearPreview();
      await refresh(true, "Restauração agendada. Saia pelo menu da bandeja e abra o Robin de novo.");
      cancelButton.focus();
    }
  });

  cancelButton.addEventListener("click", async () => {
    if (await perform("cancel_backup_restore")) {
      await refresh(true, "Restauração cancelada.");
      (previewButton.disabled ? exportButton : previewButton).focus();
    }
  });

  return { refresh };
}
