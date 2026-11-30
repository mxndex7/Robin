// Ponto de entrada da interface: liga os módulos e os atalhos globais.

import { call, on, ready } from "./bridge.js";
import { createCaptures } from "./captures.js";
import { createChat } from "./chat.js";
import { cloudNotice } from "./cloud.js";
import { createComposer } from "./composer.js";
import { createConversations } from "./conversations.js";
import { greetingAt, nameFromCore } from "./home-greeting.js";
import { playIntro } from "./intro.js";
import { createMemoryList } from "./memory-list.js";
import { createSettings } from "./modal.js";
import { createModelPicker } from "./models.js";
import { hasOpenLayer } from "./overlay.js";
import { createPalette } from "./palette.js";
import { measureSmoothness } from "./perf.js";
import { createResumePoints, resumeActionFor } from "./resume-points.js";
import { createSidebar } from "./sidebar.js";
import { PALETTES, initTheme, setPalette, toggleTheme } from "./theme.js";
import { initTitlebar, setStatus } from "./titlebar.js";
import { toast } from "./toast.js";

const $ = (selector) => document.querySelector(selector);

const DRAFT_PROMPTS = [
  ["Revisar um diff", "file-diff", "Revise este diff e aponte riscos, regressões e o que falta testar:"],
  ["Diagnosticar um erro", "bug", "Diagnostique este erro e aponte a causa raiz:"],
  ["Planejar um commit", "commit", "Me ajude a dividir estas mudanças em commits atômicos, com mensagens claras:"],
  ["Desenhar uma arquitetura", "network", "Desenhe a arquitetura para o seguinte requisito, com componentes, contratos e trade-offs:"],
];

function isTyping(target) {
  return target.closest("textarea, input, [contenteditable='true']");
}

// Soltar um arquivo na janela faria o WebView abri-lo fora do app. Só arrastes com arquivo são
// barrados: arrastar texto para o composer continua funcionando. (A outra camada é o
// AllowExternalDrop = False em window.py.)
function blockFileDrop() {
  const hasFiles = (event) => event.dataTransfer?.types.includes("Files");
  window.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "none";
  });
  window.addEventListener("drop", (event) => {
    if (hasFiles(event)) event.preventDefault();
  });
}

// Aba Conversas: a lista vem do Python (list_conversations) e é redesenhada a cada mudança
// (onConversationsChanged) ou busca. Só a resposta da chamada mais recente vale (uma busca digitada
// depressa não deixa a lista voltar para um resultado velho).
function wireConversations(chat, composer) {
  let current = null;
  let sequence = 0;

  async function refresh() {
    const ticket = ++sequence;
    const result = await call("list_conversations", conversations.query).catch(() => null);
    if (!result?.ok || ticket !== sequence) return;
    current = result.current;
    conversations.render(result.items, { current, query: conversations.query });
  }

  const conversations = createConversations({
    onSelect: async (id) => {
      if (id === current) {
        composer.focus();
        return;
      }
      if (await chat.openConversation(id) && !hasOpenLayer()) composer.focus();
    },
    onDelete: async (id) => {
      const result = await call("delete_conversation", id).catch((error) => ({ ok: false, error: String(error?.message || error) }));
      if (!result?.ok) {
        toast(result?.error || "Não foi possível apagar a conversa.", { tone: "error" });
        return;
      }
      if (result.was_current) await chat.newConversation();
      toast("Conversa apagada", { iconName: "trash" });
    },
    onSearch: refresh,
  });
  on("onConversationsChanged", refresh);
  // A conversa aberta foi apagada em outro PC (pull da nuvem): começa outra, como o Python já fez.
  on("onConversationRemoved", async ({ message }) => {
    await chat.newConversation();
    toast(message, { iconName: "alert" });
  });
  refresh();

  /** Nova conversa (Ctrl+L, cabeçalho, lateral): a atual continua guardada, sem confirmação. */
  return async function startNew() {
    if (chat.hasMessages || current || composer.hasFolder) await chat.newConversation();
    if (!hasOpenLayer()) composer.focus();
  };
}

async function init() {
  await ready();
  const [state, settingsState] = await Promise.all([call("get_state"), call("get_settings")]);

  initTitlebar(state);
  $("#model-label").textContent = state.model;
  $("#mock-badge").hidden = !state.mock;

  const emptyTitle = $("#empty-title");
  const emptySubtitle = $("#empty-subtitle");
  const homeActions = $("#home-actions");
  const resumeButton = $("#home-resume");
  const capturesButton = $("#home-captures");
  const capturesLabel = $("#home-captures-label");
  const capturesDescription = $("#home-captures-description");
  const resumeLabel = $("#home-resume-label");
  const resumeDescription = $("#home-resume-description");
  let exploring = false;
  let currentState = state;
  let greetingName = "";
  let greetingVariant = Math.floor(Math.random() * 3);
  let captureRead = 0;
  let resumeRead = 0;
  let latestProject = null;

  function renderGreeting() {
    const welcome = !currentState.has_key && !exploring;
    const title = welcome ? "Boas-vindas ao Robin" : greetingAt(new Date().getHours(), greetingVariant, greetingName);
    if (emptyTitle.textContent !== title) emptyTitle.textContent = title;
  }

  async function refreshHomeCaptures() {
    if (homeActions.hidden || capturesButton.hidden) return;
    const ticket = ++captureRead;
    const result = await call("list_captures", false).catch(() => null);
    if (ticket !== captureRead) return;
    const count = result?.ok && Array.isArray(result.items) ? result.items.length : null;
    const label = count === 1 ? "1 captura para revisar" : `${count} capturas para revisar`;
    capturesLabel.textContent = count ? label : "Revisar capturas";
    capturesDescription.textContent = count === 0 ? "Nenhuma captura pendente." : "Veja suas anotações pendentes.";
  }

  async function refreshHomeProject() {
    if (homeActions.hidden || resumeButton.hidden) return;
    const ticket = ++resumeRead;
    const result = await call("list_resume_points").catch(() => null);
    if (ticket !== resumeRead) return;
    latestProject = result?.ok ? result.items[0] ?? null : null;
    resumeLabel.textContent = latestProject ? `Continuar ${latestProject.project}` : "Retomar um projeto";
    resumeDescription.textContent = latestProject ? "Ponto de retomada mais recente." : "Abra ou crie um ponto de retomada.";
    resumeButton.title = latestProject?.project ?? "";
  }

  function renderHome({ has_key: connected, resume_points: canResume, capture_available: canCapture }) {
    const welcome = !connected && !exploring;
    const capturesWereVisible = !homeActions.hidden && !capturesButton.hidden;
    const resumeWasVisible = !homeActions.hidden && !resumeButton.hidden;
    renderGreeting();
    emptySubtitle.hidden = !welcome;
    emptySubtitle.textContent = welcome ? "Escolha um provedor para começar a conversar." : "";
    $("#first-use").hidden = !welcome;
    $("#first-use-resume").hidden = connected || !exploring;
    $("#first-use-chatgpt").hidden = !settingsState.chatgpt_enabled;
    capturesButton.hidden = !canCapture;
    resumeButton.hidden = !canResume;
    homeActions.hidden = welcome || !(canCapture || canResume);
    if (!capturesWereVisible) refreshHomeCaptures();
    if (!resumeWasVisible) refreshHomeProject();
  }

  const memoryList = createMemoryList();
  const sidebar = createSidebar({
    onPanelChange: (name) => memoryList.setVisible(name === "memory"),
    onCoreChanged: (content) => {
      greetingName = nameFromCore(content);
      renderGreeting();
    },
  });
  sidebar.setSyncEnabled(Boolean(settingsState.git_sync && settingsState.git_available));
  sidebar.setCloud(state.cloud);

  const composer = createComposer({
    onSubmit: (text, files, context, folderId) => {
      const action = state.resume_points && !files.length ? resumeActionFor(text) : "";
      if (!action) return chat.send(text, files, context, folderId);
      composer.clear();
      return resume.open(action, context);
    },
    onStop: () => chat.stop(),
    limits: state.attachments,
    changeFolder: async (context, removeId, isCurrent) => {
      const result = removeId ? await call("remove_chat_folder", removeId) : await call("pick_chat_folder", context);
      if (result?.ok && isCurrent()) applyProvider(result.state);
      return result;
    },
  });
  const modelPicker = createModelPicker();
  let chat;
  function applyProvider(next) {
    if (!next) return;
    currentState = next;
    if (next.model) modelPicker.setProvider(next.provider, next.model);
    composer.setAttachmentContext(next.attachments?.context);
    composer.setFolder(next.project_folder, next.folder_picker);
    if (next.can_regenerate !== undefined) chat?.setCanRegenerate(next.can_regenerate);
    renderHome(next);
  }
  applyProvider(state);
  chat = createChat({ composer, onModelChanged: (model) => modelPicker.setCurrent(model), onProviderChanged: applyProvider });
  const resume = createResumePoints({
    context: () => currentState.attachments?.context,
    folder: () => currentState.project_folder,
    canDraft: () => currentState.has_key && chat.hasMessages && !chat.generating,
    onUse: (text) => composer.setText(text, { append: true }),
    onChanged: refreshHomeProject,
  });
  resumeButton.addEventListener("click", () => resume.open("list", currentState.attachments?.context, latestProject?.id));
  const captures = createCaptures();
  capturesButton.addEventListener("click", captures.open);
  on("onCapturesChanged", refreshHomeCaptures);
  const settings = createSettings({
    onProviderChanged: applyProvider,
    onSyncChanged: (enabled) => sidebar.setSyncEnabled(enabled),
    onCloudChanged: (status) => applyCloud(status),
    onSetupComplete: () => { if (!hasOpenLayer()) composer.focus(); },
  });

  // Memória na nuvem: estado na lateral e nas Configurações, toast só quando o estado muda.
  let cloudState = state.cloud?.state ?? "off";
  function applyCloud(status) {
    sidebar.setCloud(status);
    settings.setCloudStatus(status);
    const notice = cloudNotice(cloudState, status);
    cloudState = status?.state ?? "off";
    if (notice) toast(notice.message, notice.tone ? { tone: notice.tone } : { iconName: "network" });
  }
  on("onCloudStatus", applyCloud);
  on("onCloudNotice", ({ message, tone }) => toast(message, tone === "error" ? { tone: "error" } : { iconName: "alert" }));

  const beginConversation = wireConversations(chat, composer);
  async function startNewConversation() {
    greetingVariant += 1;
    renderGreeting();
    await beginConversation();
  }
  $("#new-chat").addEventListener("click", startNewConversation);
  $("#header-new-chat").addEventListener("click", startNewConversation);

  initTheme({ theme: settingsState.theme, palette: settingsState.palette });

  const palette = createPalette([
    { label: "Nova conversa", iconName: "square-pen", shortcut: "Ctrl L", keywords: "limpar resetar começar", run: () => startNewConversation() },
    { label: "Trocar modelo", iconName: "cpu", keywords: "gemini modelo", run: () => modelPicker.open() },
    { label: "Alternar painel lateral", iconName: "panel-left", shortcut: "Ctrl B", keywords: "sidebar painel memória conversas", run: () => sidebar.toggle() },
    { label: "Ver conversas", iconName: "message", keywords: "lateral histórico antigas", run: () => sidebar.showPanel("conversations") },
    { label: "Ver memória", iconName: "save", keywords: "lateral guardado anotado lembrar tarefas", run: () => sidebar.showPanel("memory") },
    { label: "Retomar um projeto", iconName: "rotate-ccw", keywords: "pontos retomada continuar onde paramos", when: () => currentState.resume_points, run: () => resume.open() },
    { label: "Anotar rápido", iconName: "pencil", keywords: "captura ideia lembrete", when: () => currentState.capture_available, run: captures.quickCapture },
    { label: "Revisar capturas", iconName: "pencil", keywords: "capturas rápidas anotações rever pendências", when: () => currentState.capture_available, run: captures.open },
    { label: "Editar núcleo", iconName: "pencil", keywords: "lateral memory.md núcleo editar", run: () => sidebar.showPanel("core") },
    // Só depois de uma carga bem-sucedida: salvar um editor vazio apagaria o memory.md.
    { label: "Salvar memória", iconName: "save", shortcut: "Ctrl S", keywords: "memory.md", when: () => sidebar.canSave, run: () => sidebar.save() },
    { label: "Configurações", iconName: "settings", keywords: "api key chave git sync tema", run: () => settings.open() },
    { label: "Alternar tema", iconName: "sun", keywords: "claro escuro aparência cores", run: () => toggleTheme() },
    ...PALETTES.map(({ id, name }) => ({
      label: `Paleta ${name}`,
      iconName: "palette",
      keywords: "cores aparência tema",
      run: () => setPalette(id),
    })),
    { label: "Focar no composer", iconName: "message", shortcut: "/", keywords: "mensagem escrever", run: () => composer.focus() },
    { label: "Parar geração", iconName: "stop", shortcut: "Esc", when: () => chat.generating, run: () => chat.stop() },
    { label: "Regenerar última resposta", iconName: "refresh", when: () => chat.canRegenerate, run: () => chat.regenerate() },
    ...DRAFT_PROMPTS.map(([label, iconName, prompt]) => ({
      label,
      iconName,
      when: () => currentState.has_key,
      run: () => composer.setText(`${prompt}\n\n`, { append: true }),
    })),
    {
      label: "Medir fluidez (debug)",
      iconName: "cpu",
      keywords: "fps desempenho performance",
      when: () => state.debug,
      run: () => measureSmoothness({ sidebar, palette, models: modelPicker, chat, mock: state.mock }),
    },
  ]);

  $("#first-use-chatgpt").addEventListener("click", () => settings.open("chatgpt"));
  $("#first-use-gemini").addEventListener("click", () => settings.open("gemini"));
  $("#first-use-skip").addEventListener("click", () => {
    exploring = true;
    renderHome(currentState);
    $("#first-use-resume").focus();
    if (currentState.capture_available) captures.open();
  });
  $("#first-use-resume").addEventListener("click", () => {
    exploring = false;
    renderHome(currentState);
    $("#first-use button:not([hidden])").focus();
  });
  $("#open-settings").addEventListener("click", () => settings.open());
  $("#palette-hint").addEventListener("click", () => palette.open());
  window.addEventListener("robin:configure", () => settings.open());
  // Atalho global, bandeja ou segunda execução trouxeram a janela: pronto para digitar.
  on("onSummon", () => {
    renderGreeting();
    if (!hasOpenLayer()) composer.focus();
  });
  window.addEventListener("focus", renderGreeting);
  setInterval(renderGreeting, 60_000);

  // Atalhos. O Esc de camadas abertas (popover, modal, palette, confirmação) é tratado antes,
  // em overlay.js; aqui ele só para a geração.
  window.addEventListener("keydown", (event) => {
    const ctrl = event.ctrlKey || event.metaKey;
    const key = event.key.toLowerCase();

    if (ctrl && key === "k") {
      event.preventDefault();
      if (!hasOpenLayer() || palette.isOpen) palette.toggle();
      return;
    }
    if (hasOpenLayer()) return;

    if (ctrl && key === "b") {
      event.preventDefault();
      sidebar.toggle();
    } else if (ctrl && key === "s") {
      event.preventDefault();
      sidebar.save();
    } else if (ctrl && key === "l") {
      event.preventDefault();
      startNewConversation();
    } else if (event.key === "Escape" && chat.generating) {
      event.preventDefault();
      chat.stop();
    } else if (event.key === "/" && !ctrl && !isTyping(event.target)) {
      event.preventDefault();
      composer.focus();
    }
  });

  await sidebar.load();
  playIntro();
  setStatus("ready", "Pronto");
  if (settingsState.backup_result) {
    const { state: restoreState, message } = settingsState.backup_result;
    toast(message, restoreState === "failed" ? { tone: "error" } : { iconName: "save" });
  }
  if (!hasOpenLayer()) {
    if (currentState.has_key) composer.focus();
    else $("#first-use button:not([hidden])").focus();
  }
}

blockFileDrop();
init();
