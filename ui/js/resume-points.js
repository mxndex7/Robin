import { call } from "./bridge.js";
import { confirmOnSecondClick } from "./confirm.js";
import { openLayer, trapFocus } from "./overlay.js";

export function resumeActionFor(text) {
  const command = text.toLocaleLowerCase("pt-BR").trim()
    .replace(/^robin[,\s]+/, "").replace(/[.!?]+$/, "").trim();
  if (["guarda onde a gente parou", "guarde onde a gente parou", "guarda onde paramos", "guarde onde paramos"].includes(command)) {
    return "draft";
  }
  if (["vamos continuar o projeto", "retomar projeto", "pontos de retomada"].includes(command)) return "list";
  return "";
}

const fileStatuses = {
  unchanged: "Igual",
  changed: "Mudou",
  missing: "Não encontrado",
  unavailable: "Indisponível para leitura",
};

export function createResumePoints({ context, folder, canDraft, onUse, onChanged }) {
  const get = (name) => document.getElementById(`resume-${name}`);
  const overlay = get("overlay");
  const modal = get("modal");
  const form = get("form");
  const list = get("list");
  const empty = get("empty");
  const project = get("project");
  const summary = get("summary");
  const draft = get("draft");
  const save = get("save");
  const use = get("use");
  const remove = get("delete");
  const error = get("error");
  const status = get("status");
  const newPoint = get("new");
  const track = get("track");
  const compare = get("compare");
  const untrack = get("untrack");
  const tracked = get("files");
  const folderHint = get("folder-hint");
  let close = null;
  let epoch = 0;
  let busy = false;
  let items = [];
  let selected = null;

  function showError(message = "") {
    error.textContent = message;
    error.hidden = !message;
  }

  function update() {
    project.disabled = summary.disabled = newPoint.disabled = busy;
    save.disabled = busy || !project.value.trim() || !summary.value.trim();
    draft.disabled = busy || !canDraft();
    use.disabled = busy || !selected || selected.project !== project.value || selected.summary !== summary.value;
    remove.disabled = busy;
    const activeFolder = folder();
    track.disabled = busy || !activeFolder;
    track.textContent = selected?.tracked_files?.length ? "Escolher arquivos" : "Acompanhar arquivos";
    compare.disabled = busy || !activeFolder || !selected?.tracked_files?.length;
    untrack.hidden = !selected?.tracked_files?.length;
    untrack.disabled = busy;
    folderHint.textContent = activeFolder
      ? `Pasta selecionada no chat: ${activeFolder.name}`
      : "Escolha a pasta do projeto pelo ícone ao lado do clipe no chat.";
    get("existing").hidden = !selected;
    for (const button of list.children) button.disabled = busy;
  }

  function renderList() {
    list.replaceChildren(...items.map((item) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn--secondary btn--sm";
      button.textContent = item.project;
      button.setAttribute("aria-pressed", String(item.id === selected?.id));
      button.addEventListener("click", () => { select(item); summary.focus(); });
      return button;
    }));
    empty.hidden = busy || items.length > 0;
  }

  function renderFiles(files = (selected?.tracked_files ?? []).map((path) => ({ path }))) {
    tracked.hidden = !files.length;
    tracked.replaceChildren(...files.map(({ path, status: fileStatus }) => {
      const row = document.createElement("li");
      const name = document.createElement("span");
      name.className = "mono";
      name.textContent = path;
      row.append(name);
      if (fileStatus) row.append(` · ${fileStatuses[fileStatus]}`);
      return row;
    }));
  }

  function select(item) {
    selected = item;
    project.value = item?.project ?? "";
    summary.value = item?.summary ?? "";
    showError();
    renderList();
    renderFiles();
    update();
  }

  function updateReference(item, message) {
    selected = item;
    items = [selected, ...items.filter((entry) => entry.id !== selected.id)];
    renderList();
    renderFiles();
    status.textContent = message;
    onChanged?.();
  }

  async function run(message, action, apply) {
    if (busy || !close) return;
    const ticket = epoch;
    busy = true;
    status.textContent = message;
    showError();
    update();
    const result = await action().catch(() => ({ error: "O Robin não conseguiu concluir a operação." }));
    if (ticket !== epoch) return;
    busy = false;
    status.textContent = "";
    if (result?.ok) apply(result);
    else showError(result?.error || "O Robin não conseguiu concluir a operação.");
    update();
  }

  function prepare(requestedContext = context()) {
    if (requestedContext !== context()) {
      showError("A conversa ou o provedor mudou. Peça um novo rascunho.");
      return;
    }
    if (!canDraft()) {
      showError("Abra uma conversa com um provedor conectado para gerar um rascunho.");
      return;
    }
    return run("Preparando rascunho com o provedor ativo…", () => call("prepare_resume_point", requestedContext), (result) => {
      if (requestedContext !== context()) {
        showError("A conversa ou o provedor mudou. Peça um novo rascunho.");
        return;
      }
      if (!project.value.trim()) project.value = result.project.slice(0, project.maxLength);
      summary.value = result.summary;
      status.textContent = "Revise o rascunho antes de salvar.";
      summary.focus();
    });
  }

  async function open(mode = "list", requestedContext = context(), pointId = null) {
    if (close) return;
    const ticket = ++epoch;
    items = [];
    busy = false;
    overlay.hidden = false;
    close = openLayer({ element: modal, onClose: () => { epoch += 1; close = null; overlay.hidden = true; } });
    select(null);
    get("close").focus();
    await run("Carregando pontos…", () => call("list_resume_points"), (result) => {
      items = result.items;
      const preferred = mode === "list" ? items.find((item) => item.id === pointId) : null;
      select(preferred ?? (mode === "list" && items.length === 1 ? items[0] : null));
    });
    if (ticket === epoch && mode === "draft") await prepare(requestedContext);
  }

  get("close").addEventListener("click", () => close?.());
  modal.addEventListener("keydown", (event) => trapFocus(modal, event));
  newPoint.addEventListener("click", () => { select(null); status.textContent = ""; project.focus(); });
  draft.addEventListener("click", () => prepare());
  project.addEventListener("input", update);
  summary.addEventListener("input", update);

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const previous = selected;
    run("Salvando ponto…", () => call("save_resume_point", project.value, summary.value, previous?.id || "", previous?.revision || 0), (result) => {
      items = [result.item, ...items.filter((item) => item.id !== result.item.id)];
      select(result.item);
      status.textContent = "Ponto salvo neste PC.";
      onChanged?.();
      use.focus();
    });
  });

  use.addEventListener("click", () => {
    if (!selected) return;
    const { project: name, summary: content } = selected;
    close?.();
    onUse(`Vamos retomar o projeto “${name}”. Use este ponto de retomada como contexto:\n\n${content}`);
  });

  track.addEventListener("click", () => {
    const activeFolder = folder();
    if (!selected || !activeFolder) return;
    const args = [selected.id, selected.revision, context(), activeFolder.id];
    run("Escolhendo arquivos…", () => call("choose_resume_files", ...args), (result) => {
      if (result.cancelled) return;
      updateReference(result.item, "Referência salva neste PC.");
    });
  });

  compare.addEventListener("click", () => {
    const activeFolder = folder();
    if (!selected || !activeFolder) return;
    const requestedContext = context();
    const args = [selected.id, selected.revision, requestedContext, activeFolder.id];
    renderFiles();
    run("Conferindo arquivos neste PC…", () => call("compare_resume_files", ...args), (result) => {
      if (context() !== requestedContext || folder()?.id !== activeFolder.id) {
        showError("A pasta ou a conversa mudou. Confira novamente.");
        return;
      }
      renderFiles(result.files);
      status.textContent = "Conferência concluída.";
    });
  });

  confirmOnSecondClick(untrack, () => {
    if (!selected) return;
    const { id, revision } = selected;
    run("Desvinculando arquivos…", () => call("clear_resume_files", id, revision), (result) => {
      updateReference(result.item, "Arquivos desvinculados.");
      (folder() ? track : summary).focus();
    });
  }, { restore: () => document.createTextNode("Desvincular"), label: "Desvincular arquivos?" });

  confirmOnSecondClick(remove, () => {
    const previous = selected;
    if (!previous) return;
    run("Excluindo ponto…", () => call("delete_resume_point", previous.id, previous.revision), () => {
      items = items.filter((item) => item.id !== previous.id);
      select(null);
      status.textContent = "Ponto excluído.";
      onChanged?.();
      newPoint.focus();
    });
  }, { restore: () => document.createTextNode("Excluir"), label: "Excluir ponto?" });

  return { open };
}
