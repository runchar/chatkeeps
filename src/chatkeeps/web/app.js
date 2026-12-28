"use strict";
let token = location.hash.slice(1);
history.replaceState(null, "", location.pathname);
let zh = navigator.language.startsWith("zh"),
  page = "review",
  status = "pending",
  info = null,
  selected = "",
  pageOffset = 0,
  query = "",
  filter = "",
  version = 0,
  locked = false,
  idleTimer,
  toastTimer;
const t = (en, cn) => (zh ? cn : en);
const $ = (s) => document.querySelector(s);
const main = $("#main"),
  dialog = $("#dialog"),
  side = $("#sidebar");
const paths = {
  inbox: "M3 13 6 5h12l3 8v6H3z M3 13h5l2 3h4l2-3h5",
  chat: "M4 4h16v13H9l-5 4z M8 9h8M8 13h5",
  book: "M4 5a2 2 0 0 1 2-2h13v18H6a2 2 0 0 1 0-4h13M4 5v14M8 7h7",
  link: "M10 13a5 5 0 0 0 7 .4l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7-.4l-3 3a5 5 0 0 0 7 7l2-2",
  store: "M4 4h16v5H4zM4 9v11h16V9M10 13h4",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  check: "m5 12 4 4L19 6",
  plus: "M12 5v14M5 12h14",
  x: "M6 6l12 12M18 6 6 18",
  add: "M4 16v4h16v-4M12 16V4M7 9l5-5 5 5",
  arrow: "M5 12h14M13 6l6 6-6 6",
  back: "M19 12H5M11 6l-6 6 6 6",
  chevron: "m9 6 6 6-6 6",
  search: "M18 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM16 15l5 6",
  shield: "m12 3 8 3v6q0 5-8 9-8-4-8-9V6z M8.5 11.5l2.5 2.5 4.5-5",
  code: "m7 6-5 6 5 6m10-12 5 6-5 6M14 4l-4 16",
  terminal: "M4 5h16v14H4zM7 9l3 3-3 3m6 0h3",
  quote: "M4 12h6v6H4v-7a6 6 0 0 1 6-6M15 12h6v6h-6v-7a6 6 0 0 1 6-6",
  globe: "M3 12a9 9 0 1 1 18 0 9 9 0 1 1-18 0ZM3 12h18M12 3q-7 9 0 18 7-9 0-18",
  file: "M5 3h9l5 5v13H5zM14 3v6h5M9 13h6M9 17h4",
  edit: "M4 16 16 4l4 4L8 20H4zM13 7l4 4",
  bookmark: "M6 3h12v18l-6-4-6 4z",
  spark: "m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z",
};
const providerNames = {
  chatgpt: "ChatGPT",
  claude: "Claude",
  codex: "Codex",
  "claude-code": "Claude Code",
  generic: "JSON",
};
const providerIcons = {
  chatgpt: "chat",
  claude: "spark",
  codex: "terminal",
  "claude-code": "code",
  generic: "file",
};
const kinds = () => ({
  preference: t("Preference", "偏好"),
  fact: t("Personal fact", "个人背景"),
  decision: t("Decision", "决定"),
  other: t("Note", "笔记"),
});
const states = () => ({
  pending: t("Inbox", "待确认"),
  approved: t("Saved", "已保存"),
  dismissed: t("Dismissed", "已略过"),
  withdrawn: t("Withdrawn", "已收回"),
});
const format = (n) => Number(n || 0).toLocaleString(zh ? "zh-CN" : "en-US");
const date = (v) =>
  v
    ? new Date(typeof v === "number" ? v * 1000 : v).toLocaleDateString(
        zh ? "zh-CN" : "en-US",
        { month: "short", day: "numeric", year: "numeric" },
      )
    : "";
const icon = (k) => {
  const ns = "http://www.w3.org/2000/svg",
    s = document.createElementNS(ns, "svg"),
    p = document.createElementNS(ns, "path");
  for (const [a, b] of Object.entries({
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": 1.8,
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": true,
  }))
    s.setAttribute(a, b);
  p.setAttribute("d", paths[k] || paths.book);
  s.append(p);
  return s;
};
function el(tag, cls, ...children) {
  const x = document.createElement(tag);
  if (cls) x.className = cls;
  for (const c of children) {
    if (c !== undefined && c !== null && c !== false)
      x.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return x;
}
const div = (cls, ...c) => el("div", cls, ...c),
  span = (cls, ...c) => el("span", cls, ...c),
  title = (n, text) => el("h" + n, "", text),
  sub = (text) => el("p", "sub", text),
  panel = (...c) => div("panel", ...c),
  stack = (...c) => div("stack", ...c),
  flex = (...c) => div("flex", ...c);
const field = (label, control) => el("label", "field", label, control);
function button(text, fn, cls = "btn", ic) {
  const b = el("button", cls, ic && icon(ic), text);
  b.type = "button";
  b.onclick = async () => {
    if (b.disabled) return;
    b.disabled = true;
    try {
      await fn();
    } catch (e) {
      problem(e);
    } finally {
      b.disabled = false;
    }
  };
  return b;
}
function input(value = "", placeholder = "") {
  const x = el("input");
  x.value = value;
  x.placeholder = placeholder;
  return x;
}
function select(options, value) {
  const x = el("select");
  for (const [key, label] of Object.entries(options)) {
    const o = el("option", "", label);
    o.value = key;
    x.append(o);
  }
  if (Object.hasOwn(options, value)) x.value = value;
  return x;
}
function provider(p) {
  return span(
    "provider",
    span(
      "emblem " + (Object.hasOwn(providerNames, p) ? p : ""),
      icon(providerIcons[p] || "bookmark"),
    ),
    providerNames[p] || p,
  );
}
function tag(text, cls = "", ic) {
  return span("tag " + cls, ic && icon(ic), text);
}
function notice(text) {
  return div("notice", text);
}
function logo() {
  const img = el("img");
  img.alt = "";
  img.src = "/mark.svg";
  return img;
}
function toast(text) {
  if (locked) return;
  const node = $("#toast");
  node.textContent = text;
  node.className = "show";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (node.className = ""), 4200);
}
function problem(err) {
  if (locked) return;
  if (dialog.open && $(".error")) $(".error").textContent = err.message;
  else toast(err.message);
}
function onTimeout(seconds) {
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => lock(true), seconds * 1000);
}
function commandLine(...examples) {
  const app = info?.portable
    ? info.windows
      ? ".\\chatkeeps.exe"
      : "./chatkeeps"
    : "chatkeeps";
  return examples.map((args) => app + " " + args).join("\n");
}
function lock(notify) {
  if (locked) return;
  locked = true;
  clearTimeout(idleTimer);
  if (notify && token)
    fetch("/api", {
      method: "POST",
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
      body: '{"op":"lock"}',
      keepalive: true,
    }).catch(() => {});
  const reopen = commandLine("open");
  token = "";
  info = null;
  query = "";
  selected = "";
  dialog.close();
  dialog.replaceChildren();
  $("#toast").replaceChildren();
  const note = div(
    "locked",
    logo(),
    title(1, t("Archive locked", "档案已锁定")),
    sub(
      t(
        "Start a new session from your terminal.",
        "在终端重新打开，即可开始一次新会话。",
      ),
    ),
    el("code", "mono", reopen),
  );
  $("#shell").replaceWith(note);
}
async function request(path, body, mime, headers = {}) {
  if (locked) throw Error("Locked");
  const response = await fetch(path, {
    method: "POST",
    cache: "no-store",
    credentials: "omit",
    headers: {
      "Content-Type": mime,
      Authorization: "Bearer " + token,
      ...headers,
    },
    body,
  });
  if (response.status === 403) {
    lock(false);
    throw Error("Locked");
  }
  const result = await response.json();
  if (!response.ok)
    throw Error(
      result.error || t("Unable to complete operation.", "操作未完成。"),
    );
  if (info) onTimeout(info.idle);
  return result;
}
const api = (op, params = {}) =>
  request("/api", JSON.stringify({ op, ...params }), "application/json");
function modal(heading, ...content) {
  const h = title(2, heading);
  h.id = "dialog-title";
  const close = button("", () => dialog.close(), "close", "x");
  close.setAttribute("aria-label", t("Close", "关闭"));
  dialog.replaceChildren(
    div("dialogContent", div("rowhead", h, close), ...content, div("error")),
  );
  if (!dialog.open) dialog.showModal();
}
dialog.addEventListener("close", () => dialog.replaceChildren());
window.addEventListener("pagehide", () => lock(true));
function sidebar() {
  const nav = el("nav");
  nav.setAttribute("aria-label", t("Main", "主导航"));
  const sections = {
    review: [t("Memories", "记忆"), "inbox", info.pending],
    archive: [t("Conversations", "对话"), "chat", info.threads],
    clients: [t("Assistants", "助手"), "link"],
    backup: [t("Backups", "备份"), "store"],
  };
  for (const [k, [label, ic, count]] of Object.entries(sections)) {
    const b = button(
      label,
      () => go(k),
      "navitem" + (page === k ? " active" : ""),
      ic,
    );
    if (count) b.append(span("count", format(count)));
    if (page === k) b.setAttribute("aria-current", "page");
    nav.append(b);
  }
  const sourceBox = div("sideSub", div("sectionlabel", t("Sources", "来源")));
  for (const [id, s] of Object.entries(info.providers)) {
    sourceBox.append(
      div("providerline", provider(id), span("", format(s.threads))),
    );
  }
  const change = button(
    t("中文", "English"),
    async () => {
      zh = !zh;
      await render();
    },
    "textbtn",
    "globe",
  );
  const foot = div(
    "foot",
    div(
      "device",
      div("status", icon("shield"), t("Encrypted locally", "本机加密")),
      el(
        "small",
        "",
        info.demo
          ? t("Temporary demo", "临时演示库")
          : t("Private archive", "私人档案"),
      ),
    ),
    div(
      "navfoot",
      change,
      button(t("Lock", "锁定"), () => lock(true), "textbtn", "lock"),
    ),
  );
  side.replaceChildren(
    div("brand", logo(), "ChatKeeps"),
    nav,
    info.threads ? sourceBox : div(""),
    foot,
  );
}
function header(text, description, ...ctrl) {
  return div(
    "header",
    div(
      "",
      div(
        "eyebrow",
        info.demo
          ? t("Sample archive", "示例档案")
          : t("Private archive", "私人档案"),
      ),
      title(1, text),
      el("p", "", description),
    ),
    div("buttons", ...ctrl),
  );
}
function empty(ic, heading, body, action) {
  return div(
    "panel empty",
    span("emblem", icon(ic)),
    title(2, heading),
    sub(body),
    action,
  );
}
function searchbar(placeholder, action) {
  const control = input(query, placeholder);
  control.type = "search";
  control.setAttribute("aria-label", placeholder);
  let timer;
  control.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!control.isConnected) return;
      query = control.value;
      pageOffset = 0;
      selected = "";
      action().catch(problem);
    }, 230);
  });
  return div("search", icon("search"), control);
}
async function go(next) {
  page = next;
  query = "";
  pageOffset = 0;
  filter = "";
  selected = "";
  status = "pending";
  window.scrollTo(0, 0);
  await render();
}
async function render() {
  const ticket = ++version;
  const data = await api("state");
  if (ticket !== version || locked) return;
  if (!info && data.lang) zh = data.lang === "zh";
  info = data;
  onTimeout(info.idle);
  document.documentElement.lang = zh ? "zh" : "en";
  sidebar();
  if (page === "review") await reviewPage();
  else if (page === "archive") await archivePage();
  else if (page === "clients") clientsPage();
  else backupPage();
}
function addMemory() {
  const box = el("textarea");
  box.maxLength = 450;
  box.placeholder = t(
    "One lasting fact, preference or decision",
    "写下一条长期偏好、个人背景或决定",
  );
  const kind = select(kinds(), "preference"),
    project = input();
  const save = button(
    t("Add to inbox", "加入待确认"),
    async () => {
      const result = await api("remember", {
        text: box.value,
        kind: kind.value,
        project: project.value,
      });
      if (!result.added)
        throw Error(t("This memory already exists.", "已存在相同的记忆。"));
      dialog.close();
      page = "review";
      status = "pending";
      selected = result.id;
      query = "";
      pageOffset = 0;
      await render();
    },
    "btn primary",
    "plus",
  );
  modal(
    t("New memory", "新建记忆"),
    field(t("Summary", "摘要"), box),
    div(
      "formrow",
      field(t("Type", "类型"), kind),
      field(t("Project", "项目"), project),
    ),
    sub(
      t(
        "Only you can see the draft until you review it.",
        "新建的候选只有本人可见。",
      ),
    ),
    div("buttons", save),
  );
  box.focus();
}
function importFiles() {
  if (info.demo) {
    modal(
      t("Start a private archive", "建立私人档案"),
      sub(
        t(
          "This sample workspace is temporary. Create a new personal vault in your terminal, then import your files there.",
          "演示库会在退出后清除。请先在终端建立私人档案，再导入自己的文件。",
        ),
      ),
      el("pre", "mono", commandLine("start")),
      sub(
        t(
          "Choose a strong passphrase. Keep it apart from the backup.",
          "设置独立密码，并与密文分开保管。",
        ),
      ),
    );
    return;
  }
  const source = select(
      {
        auto: t("Detect automatically", "自动识别"),
        ...providerNames,
        memories: t("Saved memories (JSON)", "已有记忆（JSON）"),
      },
      "auto",
    ),
    account = input("default");
  const pick = el("input");
  pick.type = "file";
  pick.accept = ".json,.zip,.jsonl,.zst";
  pick.multiple = true;
  const text = el(
    "strong",
    "",
    t("Drop exports here or choose files", "拖入导出包或选择文件"),
  );
  const drop = div(
    "drop",
    icon("add"),
    text,
    pick,
    sub("ZIP · JSON · JSONL · JSONL.ZST"),
  );
  let items = [];
  function assign(list) {
    items = Array.from(list);
    text.textContent = items.length
      ? t("Selected files · ", "已选文件 · ") + items.length
      : t("Choose a file", "选择文件");
  }
  pick.onchange = () => assign(pick.files);
  drop.ondragover = (e) => {
    e.preventDefault();
    drop.classList.add("over");
  };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    assign(e.dataTransfer.files);
  };
  const extract = el("input");
  extract.type = "checkbox";
  extract.checked = true;
  const child = el("input");
  child.type = "checkbox";
  const send = button(
    t("Import locally", "导入本机"),
    async () => {
      if (!items.length)
        throw Error(t("Choose at least one export.", "请先选择文件。"));
      let added = 0,
        duplicates = 0,
        skipped = 0;
      for (const [i, file] of items.entries()) {
        text.textContent =
          t("Importing ", "正在导入 ") + (i + 1) + " / " + items.length;
        const result = await request(
          "/import",
          file,
          "application/octet-stream",
          {
            "X-Filename": encodeURIComponent(file.name),
            "X-Provider": source.value,
            "X-Account": account.value,
            "X-Extract": extract.checked ? "1" : "0",
            "X-Child": child.checked ? "1" : "0",
          },
        );
        added += result.candidates;
        duplicates += result.duplicates;
        skipped += result.skipped || 0;
      }
      dialog.close();
      await go("review");
      toast(
        t("New candidates · ", "新候选 · ") +
          added +
          t("   Repeated files · ", "   重复文件 · ") +
          duplicates +
          (skipped ? t("   Skipped · ", "   已跳过 · ") + skipped : ""),
      );
    },
    "btn primary",
    "add",
  );
  modal(
    t("Import conversations", "导入对话"),
    drop,
    div(
      "formrow",
      field(t("Source", "来源"), source),
      field(t("Account label", "账号标签"), account),
    ),
    el(
      "label",
      "flex",
      extract,
      t("Suggest memories from my statements", "从我的发言提取候选记忆"),
    ),
    el(
      "label",
      "flex",
      child,
      t("Mark as subagent material", "标为子代理材料"),
    ),
    sub(
      t(
        "Files stay on this computer. Use a distinct account label per account.",
        "文件保存在本机。多个账号使用不同标签。",
      ),
    ),
    div("buttons", send),
  );
}
function paging(node, load, total, count, limit) {
  if (!pageOffset && count < limit) return;
  const bar = div("split");
  if (pageOffset)
    bar.append(
      button(
        t("Previous", "上一页"),
        async () => {
          pageOffset = Math.max(0, pageOffset - limit);
          selected = "";
          await load();
        },
        "textbtn",
        "back",
      ),
    );
  if (total !== null ? pageOffset + count < total : count >= limit)
    bar.append(
      button(
        t("Next", "下一页"),
        async () => {
          pageOffset += limit;
          selected = "";
          await load();
        },
        "textbtn",
        "arrow",
      ),
    );
  node.append(bar);
}
function onPhone() {
  return matchMedia("(max-width:735px)").matches;
}
function collectButton() {
  if (!info.relay) return null;
  return button(
    t("Collect proposals", "收取候选"),
    async () => {
      const result = await api("collect");
      page = "review";
      status = "pending";
      query = "";
      selected = "";
      pageOffset = 0;
      await render();
      toast(
        format(result.queued) +
          t(" new. ", " 条新候选。") +
          format(result.duplicates) +
          t(" duplicates.", " 条重复。") +
          (result.invalid ? t(" Check the receiver.", " 请检查接收端。") : "") +
          (result.more
            ? t(
                " Collect again for the next batch.",
                " 再收取一次可取回下一批。",
              )
            : ""),
      );
    },
    "btn",
    "inbox",
  );
}
async function reviewPage() {
  const workspace = div("workspace"),
    tabs = div("tabs");
  for (const [key, label] of Object.entries(states())) {
    const b = button(
      label,
      async () => {
        status = key;
        query = "";
        pageOffset = 0;
        selected = "";
        await render();
      },
      "tab" + (status === key ? " current" : ""),
    );
    if (info[key]) b.append(span("count", format(info[key])));
    b.setAttribute("aria-pressed", String(status === key));
    tabs.append(b);
  }
  const subtitle = info.pending
    ? t(
        "Review what your assistants can remember.",
        "对照原话，选择希望助手记住的内容。",
      )
    : t("Your saved memories and their sources.", "管理已保存的记忆与来源。");
  main.replaceChildren(
    header(
      t("Memories", "记忆"),
      subtitle,
      collectButton(),
      button(t("Add memory", "新建记忆"), addMemory, "btn", "plus"),
      button(t("Import", "导入对话"), importFiles, "btn primary", "add"),
    ),
    div("toolbar", tabs, searchbar(t("Search memories", "搜索记忆"), load)),
    workspace,
  );
  async function load() {
    const ticket = ++version,
      result = await api("cards", { status, q: query, offset: pageOffset });
    if (ticket !== version || !workspace.isConnected) return;
    const list = div("list"),
      detail = div("panel detail");
    if (!result.items.length) {
      workspace.className = "stack";
      workspace.replaceChildren(
        empty(
          "inbox",
          query
            ? t("No matches", "暂无匹配结果")
            : status === "pending"
              ? t("Inbox is clear", "待确认列表已清空")
              : t("Nothing here yet", "这里还没有记录"),
          query
            ? t("Try a shorter phrase.", "换个更短的关键词试试。")
            : t(
                "Import conversations or write a new memory. You choose what stays private.",
                "导入对话或新建一条记忆，由你决定哪些内容保留在私人档案。",
              ),
          button(
            t("Import conversations", "导入对话"),
            importFiles,
            "btn",
            "add",
          ),
        ),
      );
      return;
    }
    workspace.className = "workspace";
    workspace.replaceChildren(list, detail);
    let pick = result.items.find((r) => r.id === selected) || result.items[0];
    async function choose(row, focus) {
      selected = row.id;
      for (const b of list.querySelectorAll(".entry")) {
        const active = b.dataset.id === row.id;
        b.classList.toggle("selected", active);
        b.setAttribute("aria-pressed", String(active));
      }
      workspace.classList.toggle("focused", focus);
      if (focus && onPhone()) workspace.scrollIntoView({ block: "start" });
      const refs = await api("evidence", { id: row.id });
      if (selected !== row.id || !detail.isConnected) return;
      renderCard(detail, row, refs, () =>
        workspace.classList.remove("focused"),
      );
    }
    for (const row of result.items) {
      const who = provider(row.sources[0]);
      const b = button(null, () => choose(row, true), "entry");
      b.dataset.id = row.id;
      const stamp = row.at || row.updated;
      b.append(
        div("entrytop", who, span("date", date(stamp))),
        div("body", row.text),
        div(
          "tags",
          tag(kinds()[row.kind], row.kind),
          row.project ? tag(row.project) : null,
          row.sources.length > 1 ? tag("+" + (row.sources.length - 1)) : null,
          row.status === "approved"
            ? tag(
                row.audiences.length
                  ? t("Shared", "已共享")
                  : t("Private", "仅本人"),
                "",
                row.audiences.length ? "link" : "lock",
              )
            : null,
          span("cue", icon("chevron")),
        ),
      );
      list.append(b);
    }
    paging(list, load, result.total, result.items.length, 100);
    await choose(pick, false);
  }
  await load();
}
function renderCard(detail, row, refs, back) {
  const editable = ["pending", "approved"].includes(row.status);
  const text = el("textarea");
  text.value = row.text;
  text.maxLength = 450;
  text.rows = 3;
  const kind = select(kinds(), row.kind),
    project = input(row.project, t("Optional", "可选"));
  project.maxLength = 64;
  let target = row.audiences.length ? row.audiences.join(",") : "private";
  const options = {
    private: t("Only me", "仅本人"),
    all: info.web_recipient ? t("All local assistants", "全部本机助手") : t("All linked assistants", "全部已授权助手"),
  };
  for (const label of info.clients) options[label] = label;
  if (info.web_recipient)
    options[info.web_recipient] = t("ChatGPT on the web", "ChatGPT 网页版");
  if (!Object.hasOwn(options, target)) options[target] = target;
  const audience = select(options, target);
  const source = div("excerpt");
  let pos = 0;
  function showSource() {
    const r = refs[pos];
    if (!r?.thread) {
      source.replaceChildren(
        flex(
          icon("bookmark"),
          title(3, r?.provider || t("Manual entry", "手动录入")),
        ),
        sub(
          t(
            "A manually submitted draft. Review it carefully before sharing.",
            "这条候选为手动录入或助手提议。请核对后再共享。",
          ),
        ),
      );
      return;
    }
    const number =
      refs.length > 1
        ? button(
            pos + 1 + " / " + refs.length,
            () => {
              pos = (pos + 1) % refs.length;
              showSource();
            },
            "textbtn",
            "arrow",
          )
        : el("small", "", date(r.at));
    source.replaceChildren(
      div(
        "labelrow",
        flex(icon("quote"), t("Your original words", "我的原话")),
        number,
      ),
      el("blockquote", "", r.text),
      button(
        t("View conversation", "查看对话") +
          " · " +
          (providerNames[r.provider] || r.provider),
        () => readThread(r.thread),
        "textbtn",
        "chat",
      ),
    );
  }
  showSource();
  async function act(action, extra = {}) {
    const saved = await api("decide", { id: row.id, version: row.version, action, ...extra });
    selected = "";
    pageOffset = 0;
    if (action === "reopen") status = "pending";
    await render();
    if (saved.web?.pending) {
      toast(t("Saved locally. Web update pending. The previous view may still be available.", "已保存到本机，网页更新待同步，旧版可能仍可读。"));
      return;
    }
    const note = {
      dismiss: t("Dismissed. Reopen it anytime.", "已略过，可随时重新审核。"),
      withdraw: t("Withdrawn from future reads.", "已收回，后续读取立即生效。"),
      reopen: t("Returned to the inbox.", "已回到待确认列表。"),
    };
    toast(
      note[action] ||
        (extra.audiences === "private"
          ? t("Saved privately.", "已保存，仅本人可见。")
          : t("Approved for the selected assistants.", "已共享给选定的助手。")),
    );
  }
  const heading = div(
    "rowhead",
    title(
      2,
      row.status === "pending"
        ? t("Review memory", "审核记忆")
        : t("Memory details", "记忆详情"),
    ),
    span("legend", icon("lock"), t("Local only", "本机处理")),
  );
  const footer = div("operation");
  const save = button(
    "",
    () =>
      act(row.status === "approved" ? "edit" : "approve", {
        text: text.value,
        kind: kind.value,
        project: project.value,
        audiences: audience.value,
      }),
    "btn primary",
  );
  const note = sub("");
  function visibility() {
    const justMe = audience.value === "private";
    note.textContent = info.web_recipient && audience.value.split(",").includes(info.web_recipient)
      ? t("Publish this summary to the server for ChatGPT to read. Your conversation stays private.", "服务器将可解密这条摘要，供 ChatGPT 检索。原始对话仅本人可见。")
      : justMe
      ? t("Only you can read this memory.", "这条记忆仅本人可见。")
      : audience.value === "all"
        ? t(
            "Current and future local assistants can read this summary. The conversation stays private.",
            "当前和今后授权的本机助手都能读取摘要，原始对话仅本人可见。",
          )
        : t(
            "The selected assistant can read this summary and its metadata. The conversation stays private.",
            "指定助手可读取摘要和相关标签，原始对话仅本人可见。",
          );
    save.replaceChildren(
      icon("check"),
      row.status === "approved"
        ? t("Save changes", "保存修改")
        : justMe
          ? t("Save privately", "仅本人保存")
          : t("Approve & share", "确认共享"),
    );
  }
  audience.onchange = visibility;
  visibility();
  if (editable) {
    const second =
      row.status === "pending"
        ? button(t("Dismiss", "略过"), () => act("dismiss"), "btn")
        : button(t("Withdraw", "收回"), () => act("withdraw"), "btn danger");
    footer.append(div("buttons", second, save));
  } else {
    footer.append(
      div(
        "buttons",
        button(
          t("Return to inbox", "重新审核"),
          () => act("reopen"),
          "btn primary",
          "back",
        ),
      ),
    );
  }
  const summary = field(t("Memory summary", "记忆摘要"), text);
  detail.replaceChildren(
    button(t("Back to list", "返回列表"), back, "textbtn mobileBack", "back"),
    heading,
    editable
      ? div(
          "form",
          summary,
          div(
            "formrow",
            field(t("Type", "类别"), kind),
            field(t("Project", "项目"), project),
          ),
        )
      : el("p", "body", row.text),
    source,
    editable
      ? stack(field(t("Who can read this?", "谁可以读取？"), audience), note)
      : notice(
          t(
            "This entry is outside the active memory list.",
            "这条记忆已移出当前授权范围。",
          ),
        ),
    footer,
  );
}
async function readThread(id, offset = 0) {
  const data = await api("thread", { id, offset });
  const transcript = stack();
  for (const m of data.messages) {
    const who = m.role === "user" ? t("You", "本人") : t("Assistant", "助手");
    transcript.append(
      div(
        "bubble " + m.role,
        div("messageMeta", who, el("small", "", date(m.at))),
        el("p", "", m.text),
      ),
    );
  }
  const pager = div("split");
  if (offset > 0)
    pager.append(
      button(
        t("Previous", "上一页"),
        () => readThread(id, Math.max(0, offset - 40)),
        "textbtn",
        "back",
      ),
    );
  if (data.total > offset + 40)
    pager.append(
      button(
        t("Next", "下一页"),
        () => readThread(id, offset + 40),
        "textbtn",
        "arrow",
      ),
    );
  modal(
    data.title,
    div(
      "split",
      provider(data.provider),
      tag(t("Private transcript", "私人对话"), "", "lock"),
    ),
    transcript,
    pager,
  );
  dialog.scrollTop = 0;
}
async function archivePage() {
  const list = div("grid"),
    pages = div("");
  const providerFilter = select(
    { "": t("All sources", "全部来源"), ...providerNames },
    filter,
  );
  providerFilter.className = "input";
  providerFilter.setAttribute("aria-label", t("Source", "来源"));
  providerFilter.onchange = () => {
    filter = providerFilter.value;
    pageOffset = 0;
    load().catch(problem);
  };
  async function load() {
    const ticket = ++version;
    const rows = await api("threads", {
      q: query,
      provider: filter,
      offset: pageOffset,
    });
    if (ticket !== version || !list.isConnected) return;
    pages.replaceChildren();
    list.replaceChildren();
    for (const row of rows) {
      const item = button(null, () => readThread(row.id), "entry");
      item.append(
        div(
          "entrytop",
          provider(row.provider),
          el("small", "", date(row.updated)),
        ),
        div("body", row.title),
        row.snippet ? sub(row.snippet) : null,
        div(
          "tags",
          tag(format(row.count) + t(" messages", " 条消息")),
          row.child || row.blocked
            ? tag(t("Archive only", "仅归档"), "decision")
            : null,
          span("cue", icon("chevron")),
        ),
      );
      list.append(item);
    }
    if (!rows.length)
      list.append(
        empty(
          "chat",
          t("No matches", "暂无匹配结果"),
          t(
            "Try a different search or import more conversations.",
            "换个关键词，或导入新对话。",
          ),
        ),
      );
    paging(pages, load, null, rows.length, 60);
  }
  const filters = div(
    "split",
    searchbar(t("Search private text", "搜索私人对话"), load),
    div("", providerFilter),
  );
  main.replaceChildren(
    header(
      t("Conversations", "对话档案"),
      t(
        "Search your own words and assistant replies on this device.",
        "在本机搜索历次提问与助手回复。",
      ),
      button(t("Import", "导入对话"), importFiles, "btn primary", "add"),
    ),
    stack(statsBar(), filters, list, pages),
  );
  await load();
}
function statsBar() {
  const items = [
    [info.originals, t("Original files", "原始文件")],
    [info.threads, t("Conversations", "对话")],
    [info.messages, t("Messages", "消息")],
  ];
  return div(
    "stats",
    ...items.map(([v, k]) => panel(sub(k), el("strong", "", format(v)))),
  );
}
async function showPair(settings) {
  const pause = button(
    settings.enabled
      ? t("Pause collection", "暂停收取")
      : t("Resume collection", "恢复收取"),
    async () => {
      await api(settings.enabled ? "pause" : "resume");
      dialog.close();
      await render();
    },
    "btn",
  );
  modal(
    t("Remote inbox settings", "远程收件箱设置"),
    sub(t("MCP endpoint", "MCP 服务地址")),
    el("pre", "mono", settings.url),
    settings.folder
      ? stack(
          sub(t("Private setup folder on this computer", "本机的私有配置目录")),
          el("pre", "mono", settings.folder),
        )
      : null,
    sub(
      t(
        "1. Put only receiver.json on your HTTPS host. Follow docs/remote.md to start the service.",
        "1. 只把 receiver.json 传到自己的 HTTPS 服务器，按 docs/remote.zh-CN.md 启动服务。",
      ),
    ),
    sub(
      t(
        "2. Add your MCP URL in ChatGPT with OAuth and CIMD. Enter the key from submit.ckkey on your own domain's sign-in page.",
        "2. 在 ChatGPT 添加上述 MCP 地址，选择 OAuth 和 CIMD。在你自己域名的授权页填写 submit.ckkey 里的提交密钥。",
      ),
    ),
    sub(
      t(
        "3. Ask ChatGPT to propose a preference. Click Collect proposals or run daily sync to review it here.",
        "3. 让 ChatGPT 提交一条偏好，点「收取候选」或等待每日同步，回到本机审核。",
      ),
    ),
    notice(
      t(
        "Pausing stops this computer from fetching proposals. The server can still receive them.",
        "暂停后，这台电脑停止收取，服务器仍可接收新候选。",
      ),
    ),
    div(
      "buttons",
      pause,
      button(t("Done", "完成"), () => dialog.close(), "btn primary"),
    ),
  );
}

function setupPair() {
  const addr = input("", "https://example.org/chatkeeps/mcp");
  addr.type = "url";
  addr.autocomplete = "off";
  addr.spellcheck = false;
  const create = button(
    t("Create setup files", "生成配置文件"),
    async () => {
      const url = addr.value.trim();
      if (!url.startsWith("https://") || !url.endsWith("/mcp"))
        throw Error(
          t(
            "Enter your HTTPS address ending in /mcp.",
            "请填写以 /mcp 结尾的 HTTPS 地址。",
          ),
        );
      const settings = await api("pair", { url });
      await render();
      await showPair(settings);
    },
    "btn primary",
    "link",
  );
  modal(
    t("Connect ChatGPT", "连接 ChatGPT"),
    sub(
      t(
        "Use a server you control. ChatGPT can submit a short proposal, and you review it on this device.",
        "使用你控制的服务器。ChatGPT 只提交简短的记忆候选，你在本机审核。",
      ),
    ),
    field(t("Your HTTPS MCP address", "你的 HTTPS MCP 地址"), addr),
    sub(
      t(
        "ChatKeeps creates a private setup folder next to this vault. It includes receiver.json, a submission key and a private OAuth plugin. Daily sync collects proposals from this address.",
        "ChatKeeps 会在档案旁生成私有配置目录，内含接收端配置、提交密钥和私人 OAuth 插件。每日同步从这个地址收取候选。",
      ),
    ),
    div("buttons", create),
  );
  addr.focus();
}

function remotePanel() {
  const configure = info.demo
    ? null
    : info.paired
      ? button(
          t("Connection settings", "连接设置"),
          async () => showPair(await api("relay-info")),
          "btn",
          "link",
        )
      : button(
          t("Connect ChatGPT", "连接 ChatGPT"),
          setupPair,
          "btn primary",
          "link",
        );
  return panel(
    stack(
      title(2, t("Remote MCP inbox", "远程 MCP 收件箱")),
      info.relay
        ? sub(
            info.relay +
              t(
                " can submit proposals. Collect them now or with your daily sync, then choose recipients here.",
                " 可以提交候选。点此收取或等到每日同步，再在本机选择共享对象。",
              ),
          )
        : info.paired
          ? notice(
              t("Collection is paused on this device.", "这台设备已暂停收取。"),
            )
          : sub(
              t(
                "Use your own HTTPS service to receive new summaries from a web assistant. Keep the original conversation in your private archive.",
                "通过自己的 HTTPS 服务接收网页助手提炼的新记忆。完整对话仍由你单独归档。",
              ),
            ),
      info.demo ? null : div("buttons", collectButton(), configure),
    ),
  );
}

function clientsPage() {
  const links = stack();
  for (const label of info.clients)
    links.append(
      div(
        "linkrow",
        flex(icon("link"), title(3, label)),
        tag(t("Linked", "已授权")),
      ),
    );
  if (!info.clients.length)
    links.append(
      sub(
        t(
          "Link an assistant with the command below.",
          "用下方命令为助手生成授权。",
        ),
      ),
    );
  main.replaceChildren(
    header(
      t("Assistants", "助手接入"),
      t(
        "Every client gets its own access file.",
        "每个客户端使用单独的授权文件。",
      ),
    ),
    stack(
      info.demo
        ? notice(
            t(
              "Studio is a fictional client in this demo. Personal links belong in your own archive.",
              "studio 是演示用的虚构客户端。请在自己的档案中创建正式授权。",
            ),
          )
        : null,
      panel(stack(title(2, t("Linked clients", "已授权客户端")), links)),
      remotePanel(),
      panel(
        stack(
          title(2, t("Connect an MCP client", "接入 MCP 客户端")),
          sub(
            t(
              "In a terminal, choose a name and a private file outside your vault. Paste the printed configuration into your assistant.",
              "在终端里选一个名称和档案外的私有文件，将打印的配置复制到助手设置。",
            ),
          ),
          el("pre", "mono", commandLine("link studio --out ~/studio.ckclient")),
          sub(
            t(
              "The default connection is read-only. Add --proposals to let an assistant submit drafts for your review.",
              "默认仅允许读取。添加 --proposals 可以让助手提交待确认的候选。",
            ),
          ),
          sub(t("Remove access for future reads with", "收回后续访问权限")),
          el("pre", "mono", commandLine("unlink studio")),
        ),
      ),
      panel(
        stack(
          title(2, t("Take your memory with you", "把记忆带到新助手")),
          sub(
            t(
              "Export an editable copy for one recipient. Copies already handed to another service stay with that service.",
              "为单个接收端导出可读副本。已交给第三方的副本由对应服务管理。",
            ),
          ),
          el("pre", "mono", commandLine("handoff --to studio --out studio.md")),
        ),
      ),
    ),
  );
}
function backupPage() {
  const sources = stack();
  if (info.sources.length)
    for (const row of info.sources)
      sources.append(
        div(
          "linkrow",
          provider(row.provider),
          sub(format(row.indexed) + t(" indexed files", " 个已索引文件")),
        ),
      );
  else
    sources.append(
      sub(
        t(
          "Use a dedicated export folder for each account or select your local session logs.",
          "为每个账号指定专用导出目录，或选择本机会话日志目录。",
        ),
      ),
    );
  const verify = button(
    t("Verify archive", "校验档案"),
    async () => {
      const result = await api("verify");
      toast(
        format(result.verified_blocks) +
          t(" encrypted blocks verified.", " 个加密数据块已通过校验。"),
      );
    },
    "btn",
    "shield",
  );
  const scan = button(
    t("Scan locally", "仅整理本机"),
    async () => {
      const result = await api("scan");
      await render();
      toast(
        format(result.files) +
          t(" files imported. ", " 个文件已导入。") +
          format(result.failed) +
          t(" need attention.", " 个待核对。"),
      );
    },
    "btn",
    "inbox",
  );
  scan.disabled = !info.sources.length || info.demo;
  main.replaceChildren(
    header(
      t("Backups", "备份与恢复"),
      t(
        "You choose the sources and the destination.",
        "由本人选择来源和备份位置。",
      ),
      verify,
    ),
    stack(
      statsBar(),
      panel(
        stack(
          div("split", title(2, t("Registered sources", "已登记来源")), scan),
          sources,
          el(
            "pre",
            "mono",
            commandLine(
              "source add chatgpt ~/Exports/ChatGPT",
              "source add codex ~/.codex/sessions",
              "source add claude-code ~/.claude/projects",
            ),
          ),
        ),
      ),
      panel(
        stack(
          title(2, t("Encrypted copy", "加密副本")),
          sub(
            t(
              "Run this command with your own backup folder. Save the passphrase separately.",
              "把下面的路径换成自己的备份目录。恢复密码需另行保管。",
            ),
          ),
          el(
            "pre",
            "mono",
            commandLine(
              info.windows
                ? "backup --to D:/Backups"
                : "backup --to /path/to/backups",
            ),
          ),
          sub(
            t(
              "Keep this command running for a daily batch. Unchanged backups skip SSH. A paired inbox is checked once per run.",
              "保持以下命令运行，每天处理一次。档案没变化时跳过 SSH 备份，已配对的收件箱每轮检查一次。",
            ),
          ),
          el(
            "pre",
            "mono",
            commandLine("sync --daily --to sftp://storage/backups"),
          ),
        ),
      ),
      panel(
        stack(
          title(2, t("Restore into a new vault", "恢复到新档案")),
          sub(
            t(
              "Use the backup subfolder from the receipt and the original passphrase.",
              "使用回执上的备份子目录和原始密码。",
            ),
          ),
          el(
            "pre",
            "mono",
            commandLine(
              info.windows
                ? "--vault ~/restored restore D:/Backups/VaultID"
                : "--vault ~/restored restore /path/to/backup/VaultID",
            ),
          ),
        ),
      ),
    ),
  );
}
if (!token) lock(false);
else
  render().catch((e) => {
    if (!locked) {
      main.replaceChildren(notice(e.message));
      onTimeout(30);
    }
  });
