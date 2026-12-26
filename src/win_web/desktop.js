"use strict";

const $ = (selector, parent = document) => parent.querySelector(selector);
const send = (action, value) => window.chrome.webview.postMessage({ action, value });
const search = $("#search");
const table = $("#table");
const rows = $("#rows");
const dialog = $("#dialog");
const formatLabel = { epub: "EPUB", markdown: "Markdown", txt: "TXT", pdf: "PDF" };
const labelFor = category => category === "全部" ? "全部书籍" : category;
const actionButton = action => $(`[data-action="${action}"]`);
const menuButton = name => $(`[data-menu="${name}"]`);
let state;
let criteria = { category: "全部", search: "", sort: "未导出优先" };
let pendingQuery = false;
let selected;
let rowSignature;
let activeMenu;

function changeQuery(values) {
  Object.assign(criteria, values);
  pendingQuery = true;
  actionButton("export-list").disabled = true;
  send("query", criteria);
}

function clearSearch() {
  search.value = "";
  $("#clear").hidden = true;
  changeQuery({ search: "" });
}

function render(next) {
  const query = { category: next.category, search: next.search, sort: next.sort };
  if (pendingQuery && Object.keys(query).some(key => query[key] !== criteria[key])) return;
  pendingQuery = false;
  const resetScroll = !state || Object.keys(query).some(key => query[key] !== state[key]) ||
    next.format !== state.format || next.output !== state.output;
  const filtersChanged = !state || next.category !== state.category ||
    JSON.stringify(next.filters) !== JSON.stringify(state.filters);
  if (!state && document.activeElement === menuButton("file")) document.body.focus({ preventScroll: true });
  state = next;
  criteria = query;
  if (search.value !== state.search) search.value = state.search;
  $("#clear").hidden = !search.value;
  $("#heading").textContent = labelFor(state.category);
  $("#count").textContent = `${state.books.length} 本`;
  $("#summary").textContent = `共 ${state.total} 本 · 已导出 ${state.exported} 本`;
  if (filtersChanged) renderFilters();
  for (const action of ["refresh", "folder"]) actionButton(action).disabled = state.blocked;
  actionButton("open-folder").disabled = false;
  const batch = actionButton("export-list");
  batch.disabled = state.blocked || state.cacheNeeded || !state.candidates;
  batch.textContent = `导出当前列表（${state.candidates}）`;
  $("#auto").textContent = `自动导出 · ${state.auto ? "开启" : "关闭"}`;
  $("#auto").setAttribute("aria-pressed", state.auto);
  $("#auto").disabled = false;
  menuButton("sort").textContent = `排序 · ${state.sort}`;
  menuButton("limit").textContent = `同时导出 · ${state.limit} 本`;
  menuButton("limit").disabled = false;
  menuButton("format").textContent = `导出格式 · ${formatLabel[state.format]}`;
  menuButton("format").disabled = state.blocked;

  renderBooks(resetScroll);
  $("#empty").hidden = state.books.length > 0;
  $("#empty").textContent = state.empty;
  $("#message").textContent = state.message;
  $("#location").title = state.output;
  $("#location").textContent = `导出位置  ${state.output}`;
  $("#checked").textContent = state.checked ? `上次检查  ${state.checked}` : "";
  $("#checked").hidden = !state.checked;
  $("#error").hidden = !state.error;
  $("#error-text").textContent = state.error;
  actionButton("error").hidden = !state.errorAction;
  actionButton("error").textContent = state.errorAction;
  actionButton("error").disabled = state.cacheNeeded && state.blocked;
  actionButton("show-app").hidden = !state.permissionNeeded;
  const progress = state.progress;
  $("#progress").hidden = !progress;
  if (progress) {
    $("#progress-bar").max = progress.total;
    $("#progress-bar").value = progress.completed;
    $("#progress-text").textContent = `已完成 ${progress.completed}/${progress.total} · 同时导出 ${progress.active} 本`;
  }
}

function renderFilters() {
  const filters = $("#filters");
  for (const { label, count } of state.filters) {
    let button = Array.from(filters.children).find(item => item.dataset.filter === label);
    if (!button) {
      button = document.createElement("button");
      button.dataset.filter = label;
      filters.append(button);
    }
    button.textContent = `${label}  ${count}`;
    button.setAttribute("aria-current", label === criteria.category);
  }
}

function renderBooks(resetScroll) {
  const signature = JSON.stringify(state.books);
  if (signature !== rowSignature) {
    const restoreFocus = rows.contains(document.activeElement);
    const fragment = document.createDocumentFragment();
    const template = $("#book-row");
    for (const book of state.books) {
      const row = template.content.firstElementChild.cloneNode(true);
      row.dataset.id = book.id;
      $(".book-title", row).textContent = book.title;
      $(".book-title", row).title = book.title;
      $(".book-author", row).textContent = book.author;
      $(".book-author", row).title = book.author;
      const status = $(".status", row);
      status.textContent = book.status;
      status.dataset.status = book.status;
      $(".book-download", row).textContent = book.download;
      const button = $(".book-action", row);
      button.textContent = book.action;
      button.disabled = !book.enabled;
      button.setAttribute("aria-label", `${book.action}《${book.title}》`);
      fragment.append(row);
    }
    rows.replaceChildren(fragment);
    rowSignature = signature;
    if (restoreFocus) table.focus({ preventScroll: true });
  }
  if (resetScroll) table.scrollTop = 0;
  selectBook(state.books.find(book => book.id === selected));
}

function selectBook(book) {
  selected = book?.id;
  $(".selected", rows)?.classList.remove("selected");
  const detail = $("#detail");
  detail.hidden = !book;
  if (book) {
    $(`[data-id="${CSS.escape(book.id)}"]`, rows)?.classList.add("selected");
    detail.textContent = `《${book.title}》  ${book.detail}`;
  }
}

function notice(title, text, release = "", updates = false) {
  $("#dialog-title").textContent = title;
  $("#dialog-text").textContent = text;
  const releaseButton = $("#dialog-release");
  releaseButton.dataset.action = release;
  releaseButton.hidden = !release;
  dialog.dataset.updates = updates;
  if (!dialog.open) dialog.showModal();
}

function menuEntries(name) {
  const command = (label, action, disabled = false) => ({ label, run: () => send(action), disabled });
  const choice = (label, checked, run) => ({ label, checked, run });
  if (name === "file") return [
    command("刷新书籍", "refresh", !state || state.blocked),
    command("导出当前列表", "export-list", actionButton("export-list").disabled), null,
    command("更改导出位置", "folder", !state || state.blocked), command("打开导出文件夹", "open-folder"), null,
    command("选择缓存文件…", "cache", !state || state.blocked),
    command("自动查找缓存", "automatic-cache", !state || state.blocked), null,
    command("退出", "close"),
  ];
  if (name === "edit") return [
    { label: "搜索书名或作者", shortcut: "Ctrl+F", run: () => search.focus() },
    { label: "清除搜索", disabled: !search.value, run: clearSearch },
  ];
  if (name === "help") return [
    { label: "关于本应用", run: () => notice("微信读书导出助手", `Windows 版 · ${state?.version ?? ""}\n界面引擎 WebView2`, "releases") },
    command("检查更新", "updates"), null, command("打开发布页", "releases"),
  ];
  if (!state) return [];
  const sorts = state.sorts.map(sort => choice(sort, sort === criteria.sort, () => changeQuery({ sort })));
  if (name === "sort") return sorts;
  if (name === "view") return [
    ...state.filters.map(({ label }) => choice(labelFor(label), label === criteria.category, () => changeQuery({ category: label }))),
    null, ...sorts,
  ];
  if (name === "limit") return Array.from({ length: 8 }, (_, index) =>
    choice(`${index + 1} 本`, state.limit === index + 1, () => send("limit", index + 1)));
  return state.formats.map(format => choice(format === "markdown" ? "Markdown（含配图）" : formatLabel[format],
    state.format === format, () => send("format", format)));
}

function closeMenu(returnFocus = false) {
  if (!activeMenu) return;
  const { trigger, menu } = activeMenu;
  activeMenu = undefined;
  trigger.setAttribute("aria-expanded", "false");
  menu.remove();
  if (returnFocus) trigger.focus();
}

function openMenu(trigger, keyboard = false) {
  closeMenu();
  const entries = menuEntries(trigger.dataset.menu);
  if (!entries.length || trigger.disabled) return;
  const menu = document.createElement("div");
  menu.className = "menu";
  menu.setAttribute("role", "menu");
  for (const entry of entries) {
    if (!entry) {
      const separator = document.createElement("hr");
      separator.setAttribute("role", "separator");
      menu.append(separator);
      continue;
    }
    const item = document.createElement("button");
    const radio = typeof entry.checked === "boolean";
    item.setAttribute("role", radio ? "menuitemradio" : "menuitem");
    if (radio) {
      item.setAttribute("aria-checked", entry.checked);
      const mark = document.createElement("span");
      mark.className = "mark";
      mark.setAttribute("aria-hidden", "true");
      mark.textContent = entry.checked ? "✓" : "";
      item.append(mark);
    }
    item.append(entry.label);
    item.disabled = Boolean(entry.disabled);
    if (entry.shortcut) {
      const shortcut = document.createElement("span");
      shortcut.className = "shortcut";
      shortcut.textContent = entry.shortcut;
      item.append(shortcut);
    }
    item.addEventListener("click", event => {
      event.stopPropagation();
      closeMenu(true);
      entry.run();
    });
    menu.append(item);
  }
  trigger.parentElement.append(menu);
  trigger.setAttribute("aria-expanded", "true");
  activeMenu = { trigger, menu };
  if (keyboard) $("button:not(:disabled)", menu)?.focus();
}

document.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (button?.dataset.menu) {
    if (activeMenu?.trigger === button) closeMenu();
    else openMenu(button);
    return;
  }
  closeMenu();
  if (button?.dataset.action) {
    send(button.dataset.action);
  } else if (button?.dataset.filter) {
    changeQuery({ category: button.dataset.filter });
  } else if (button?.id === "auto" && state) {
    send("auto", !state.auto);
  } else if (button?.id === "clear") {
    clearSearch();
    search.focus();
  } else if (state && event.target.closest(".book")) {
    const id = event.target.closest(".book").dataset.id;
    selectBook(state.books.find(book => book.id === id));
    if (button) send("book", id);
    else table.focus({ preventScroll: true });
  }
});

document.addEventListener("pointerover", event => {
  const button = event.target.closest(".top-menu");
  if (button && activeMenu?.trigger.classList.contains("top-menu") && button !== activeMenu.trigger) openMenu(button);
});

window.addEventListener("resize", () => closeMenu());

document.addEventListener("keydown", event => {
  if (dialog.open) return;
  const key = event.key;
  if (event.ctrlKey && key.toLowerCase() === "f") {
    event.preventDefault();
    closeMenu();
    search.focus();
  } else if (activeMenu && key === "Escape") {
    event.preventDefault();
    closeMenu(true);
  } else if (activeMenu && key === "Tab") {
    closeMenu(true);
  } else if (activeMenu && ["ArrowDown", "ArrowUp"].includes(key)) {
    event.preventDefault();
    const items = Array.from(activeMenu.menu.querySelectorAll("button:not(:disabled)"));
    const index = items.indexOf(document.activeElement);
    const next = index < 0 && key === "ArrowUp" ? items.length - 1 : index + (key === "ArrowDown" ? 1 : -1);
    items[(next + items.length) % items.length]?.focus();
  } else if (key === "ArrowDown" && event.target.dataset.menu) {
    event.preventDefault();
    openMenu(event.target, true);
  } else if (key === "Escape" && event.target === search && search.value) {
    event.preventDefault();
    clearSearch();
  }
});

table.addEventListener("keydown", event => {
  if (event.target !== table || !state?.books.length || !["ArrowUp", "ArrowDown", "Enter"].includes(event.key)) return;
  event.preventDefault();
  const current = state.books.findIndex(book => book.id === selected);
  if (event.key === "Enter") {
    if (state.books[current]?.enabled) send("book", selected);
    return;
  }
  const next = Math.min(state.books.length - 1, Math.max(0, current + (event.key === "ArrowDown" ? 1 : -1)));
  selectBook(state.books[next]);
  $(".selected", rows)?.scrollIntoView({ block: "nearest" });
});

search.addEventListener("input", () => {
  $("#clear").hidden = !search.value;
  changeQuery({ search: search.value });
});

window.chrome.webview.addEventListener("message", ({ data }) => {
  if (data.kind === "state") render(data.view);
  if (data.kind === "caption") {
    const maximize = $("#maximize");
    maximize.classList.toggle("restored", data.maximized);
    maximize.setAttribute("aria-label", data.maximized ? "还原" : "最大化");
  }
  if (data.kind === "dialog") notice(data.title, data.text, data.release, data.updates);
  if (data.kind === "update-result" && dialog.open && dialog.dataset.updates === "true") {
    notice("检查更新", data.text, "update-release", true);
  }
});

send("ready");
