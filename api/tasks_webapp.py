# api/tasks_webapp.py
# Telegram Mini App (WebApp) for RobixLab Tasks Board
# Validated via Telegram WebApp initData HMAC-SHA256 signature.

import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl

from api.webapp_ui import render_app


def validate_telegram_init_data(
    init_data: str,
    bot_token: str,
    max_age_seconds: int = 86400,
) -> Optional[Dict[str, Any]]:
    """Verify Telegram Mini App initData signature and return parsed user dict if valid."""
    if not init_data or not bot_token:
        return None
    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    except Exception:
        return None

    received_hash = parsed.pop("hash", None)
    if not received_hash:
        return None

    auth_date_raw = parsed.get("auth_date")
    if auth_date_raw:
        try:
            auth_date = int(auth_date_raw)
            if abs(int(time.time()) - auth_date) > max_age_seconds:
                return None
        except ValueError:
            return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    computed_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        return None

    user_raw = parsed.get("user")
    if not user_raw:
        return None
    try:
        user = json.loads(user_raw)
    except Exception:
        return None

    if not isinstance(user, dict) or not user.get("id"):
        return None
    return user


TASKS_WEBAPP_HTML = render_app("tasks", r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<title>RobixLab Tasks</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<script>{{boot}}</script>
<style>
{{style}}
  .progress { margin-bottom:14px }
  #progVal { display:block; margin:4px 0 10px; font-size:28px; line-height:1.2; letter-spacing:-.04em }
  .track { width:60%; height:6px; border-radius:10px; background:#ffffff47; overflow:hidden }
  #progFill { width:0; height:100%; border-radius:inherit; background:currentColor; transition:width .28s }
  .filters { display:flex; gap:5px; padding:3px 1px 12px; flex-wrap:wrap }
  .filters button { flex:1 0 auto; padding:7px 9px; background:var(--card); border:1px solid var(--line); min-height:41px; font-size:13px; color:var(--hint); border-radius:12px }
  .filters .active { border-color:var(--accent); color:var(--accent); background:var(--soft) }
  .cnt { font-size:12px; font-weight:500 }
  .list { display:grid; gap:9px }
  .card { background:var(--card); border-radius:16px; border:1px solid var(--line); display:flex; align-items:center; padding:10px 4px; gap:2px; transition:opacity .18s }
  .card-body { flex:1; min-width:0; overflow-wrap:anywhere }
  .desc { font-size:15px; font-weight:600; white-space:pre-wrap }
  .card-meta { display:flex; align-items:center; flex-wrap:wrap; column-gap:9px; color:var(--hint); font-size:12px }
  .tid { font-size:12px; color:var(--hint) }
  .chk,.edit-btn,.done-mark { display:grid; place-items:center; flex:0 0 44px; height:44px; color:var(--hint) }
  .chk::before { content:""; width:19px; height:19px; border:1.5px solid currentColor; border-radius:7px }
  .done-mark { color:var(--green) }
  .edit-btn .ico { width:17px }
  [data-theme=dark] .card { background:none; border:0; border-bottom:1px solid var(--line); border-radius:0; padding-inline:0 }
  [data-theme=dark] .list { gap:1px }
  [data-theme=dark] .chk::before { border-radius:50% }
  .p-pill { min-height:31px; display:inline-flex; align-items:center; gap:6px; font-weight:550 }
  .C { --status:var(--red) }
  .H { --status:var(--amber) }
  .N { --status:var(--green) }
  .p-pill::before,.prio-opt::before { content:""; flex:none; width:8px; height:8px; background:var(--status); border-radius:50% }
  .completing { opacity:.55; pointer-events:none }
  .spin svg,.completing .chk::before { animation:spin .85s linear infinite }
  .completing .chk::before { border-radius:50%; border-right-color:transparent; color:var(--accent) }
  @keyframes spin { to { transform:rotate(360deg) } }
  .empty { padding:26px 10px; text-align:center; overflow-wrap:anywhere }
  .em { margin-bottom:8px; color:var(--accent) }
  .em .ico { width:34px; height:34px }
  .et { font-size:17px; font-weight:650 }
  .es { margin-top:6px; color:var(--hint); font-size:14px }
  .skeleton { height:78px; border-radius:16px }
  .field-lbl { margin-top:15px }
  #taskInput { min-height:114px; resize:vertical }
  .prio-grid { display:grid; grid-template-columns:repeat(3,1fr); gap:5px; margin-bottom:18px }
  .prio-opt { border:1px solid var(--line); background:var(--card); min-height:50px; border-radius:14px; font-size:13px; overflow-wrap:anywhere; padding:5px }
  .prio-opt.sel { border-color:var(--accent); background:var(--soft); color:var(--accent) }
  @media(max-width:385px) { .prio-opt { flex-direction:column; font-size:12px } .filters button { font-size:12px; padding-inline:7px } }
  @media(max-width:415px) { :lang(hy) .filters button { font-size:12px; padding-inline:5px; gap:4px } }
  @media(max-width:354px) { .filters { display:grid; grid-template-columns:1fr 1fr } }
  dialog .feedback { color:var(--red); margin-bottom:12px; overflow-wrap:anywhere }
  dialog .feedback:empty { display:none }
</style>
</head>
<body class="loading">
{{header}}
<nav class="segments">
  <button id="activeBtn" class="active">Активные</button>
  <button id="historyBtn" disabled>История</button>
</nav>
<section id="progress" class="feature progress">
  <span class="caption" id="progLabel">Выполнено с открытия</span>
  <strong id="progVal">0 / 0</strong>
  <div class="track"><div id="progFill"></div></div>
</section>
<nav class="filters" id="tabs">
  <button class="tab active" data-f="A"><span id="tAll">Все</span> <span class="cnt" id="cA"></span></button>
  <button class="tab" data-f="C"><span id="tCritical">Срочно</span> <span class="cnt" id="cC"></span></button>
  <button class="tab" data-f="H"><span id="tHigh">Важно</span> <span class="cnt" id="cH"></span></button>
  <button class="tab" data-f="N"><span id="tNormal">Обычно</span> <span class="cnt" id="cN"></span></button>
</nav>
<main class="list" id="list">
  <div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>
</main>

<footer class="dock">
  <button class="fab" id="openAddBtn" disabled>{{plus}} <span id="fabText">Новая задача</span></button>
  {{nav}}
</footer>

<dialog id="modal" aria-labelledby="modalTitle">
  <div class="sheet-hd">
    <h3 id="modalTitle">Новая задача</h3>
    <button class="icon-btn close" id="closeModalBtn">{{close}}</button>
  </div>
  <label class="field-lbl" for="taskInput" id="lblDesc">Описание</label>
  <textarea id="taskInput" maxlength="1000" placeholder="Опишите задачу..."></textarea>
  <div class="field-lbl" id="lblPrio">Приоритет</div>
  <div class="prio-grid" id="prioGrid">
    <button class="prio-opt sel N" data-p="N"></button>
    <button class="prio-opt H" data-p="H"></button>
    <button class="prio-opt C" data-p="C"></button>
  </div>
  <div id="taskError" class="feedback" role="alert"></div>
  <button class="submit-btn" id="submitTaskBtn">Добавить задачу</button>
</dialog>
<script>
{{controls}}
const urlParams = new URLSearchParams(window.location.search);
const forcedLoc = urlParams.get("loc") || "";

const I18N = {
  ru: {
    title: "Задачи",
    all: "Все",
    prog: "Выполнено с открытия",
    history: "История",
    active: "Активные",
    edit: "Изменить",
    save: "Сохранить",
    saved: "Задача обновлена ✓",
    historyEmpty: "Выполненных задач пока нет",
    completedAt: "Выполнено",
    completedBy: "Кто",
    completeTask: "Отметить выполненной",
    critical: "Срочно",
    high: "Важно",
    normal: "Обычно",
    addBtn: "Новая задача",
    modalTitle: "Новая задача",
    desc: "Описание",
    descPh: "Опишите задачу...",
    prio: "Приоритет",
    create: "Добавить задачу",
    creating: "Сохранение...",
    emptyTitle: "Все задачи выполнены!",
    emptySub: "Нажмите «Новая задача», чтобы добавить первую.",
    emptyFltTitle: "Пусто в этой категории",
    emptyFltSub: "Нет задач с выбранным приоритетом.",
    doneToast: "выполнено ✓",
    addedToast: "Задача добавлена ✓",
    errAuth: "Откройте доску через кнопку в Telegram-боте.",
    errNet: "Ошибка соединения. Попробуйте ещё раз.",
    errBranch: "У вас нет доступа к этому филиалу.",
    errRegistered: "Сначала зарегистрируйтесь в боте командой /start.",
    errNotFound: "Задача не найдена в этом филиале.",
    tapPrioHint: "Изменить приоритет"
  },
  hy: {
    title: "Առաջադրանքներ",
    all: "Բոլորը",
    prog: "Կատարված է բացելուց հետո",
    history: "Պատմություն",
    active: "Ակտիվ",
    edit: "Փոխել",
    save: "Պահպանել",
    saved: "Առաջադրանքը թարմացվեց ✓",
    historyEmpty: "Կատարված առաջադրանքներ դեռ չկան",
    completedAt: "Կատարված է",
    completedBy: "Կատարեց",
    completeTask: "Նշել կատարված",
    critical: "Շտապ",
    high: "Բարձր",
    normal: "Սովորական",
    addBtn: "Նոր առաջադրանք",
    modalTitle: "Նոր առաջադրանք",
    desc: "Նկարագրություն",
    descPh: "Գրեք առաջադրանքի նկարագրությունը...",
    prio: "Կարևորություն",
    create: "Ավելացնել առաջադրանք",
    creating: "Պահպանում...",
    emptyTitle: "Բոլոր առաջադրանքները կատարված են",
    emptySub: "Սեղմեք «Նոր առաջադրանք»՝ նորը ավելացնելու համար։",
    emptyFltTitle: "Այս բաժինը դատարկ է",
    emptyFltSub: "Ընտրված կարևորությամբ առաջադրանքներ չկան։",
    doneToast: "կատարված է ✓",
    addedToast: "Առաջադրանքը ավելացվեց ✓",
    errAuth: "Բացեք տախտակը Telegram բոտի կոճակից։",
    errNet: "Կապի սխալ։ Փորձեք կրկին։",
    errBranch: "Դուք մուտք չունեք այս մասնաճյուղ։",
    errRegistered: "Նախ գրանցվեք բոտում՝ /start հրամանով։",
    errNotFound: "Առաջադրանքը այս մասնաճյուղում չի գտնվել։",
    tapPrioHint: "Սեղմեք՝ կարևորությունը փոխելու համար"
  }
};

const PRIO_KEYS = { C: "critical", H: "high", N: "normal" };
const PRIO_NEXT = { N: "H", H: "C", C: "N" };

let state = {
  lang: "ru",
  locCode: forcedLoc || "GN",
  locName: "...",
  tasks: [],
  history: [],
  view: "active",
  editId: null,
  filter: "A",
  sessionDone: 0,
  sessionTotal: 0,
  sessionInitialized: false,
  newPrio: "N"
};

function t(k) { return (I18N[state.lang] || I18N.ru)[k] || k; }
function prioLabel(p) { return t(PRIO_KEYS[p] || "normal"); }

function haptic(type) {
  try {
    if (!tg || !tg.HapticFeedback) return;
    if (type === "success") tg.HapticFeedback.notificationOccurred("success");
    else if (type === "error") tg.HapticFeedback.notificationOccurred("error");
    else tg.HapticFeedback.impactOccurred("light");
  } catch (e) {}
}

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2000);
}

async function apiFetch(path, opts = {}) {
  const initData = tg ? tg.initData : "";
  const headers = Object.assign(
    { "Content-Type": "application/json", "X-Telegram-Init-Data": initData },
    opts.headers || {}
  );
  const res = await fetch(path, Object.assign({}, opts, { headers }));
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    let message = data.detail || t("errNet");
    if (message === "Unauthorized") message = t("errAuth");
    else if (state.lang === "hy") {
      if (message.includes("Нет доступа")) message = t("errBranch");
      else if (message.includes("не зарегистрирован") || message.includes("Сначала зарегистрируйте")) message = t("errRegistered");
      else if (message.includes("Задача не найдена")) message = t("errNotFound");
      else message = t("errNet");
    }
    throw new Error(message);
  }
  return data;
}

function applyLang() {
  localizeShell(state.lang, state.locCode);
  document.getElementById("refreshBtn").setAttribute("aria-label", state.lang === "hy" ? "Թարմացնել" : "Обновить");
  document.getElementById("pageTitle").textContent = t("title");
  document.getElementById("tAll").textContent = t("all");
  document.getElementById("progLabel").textContent = t("prog");
  document.getElementById("fabText").textContent = t("addBtn");
  document.getElementById("lblDesc").textContent = t("desc");
  document.getElementById("taskInput").placeholder = t("descPh");
  document.getElementById("lblPrio").textContent = t("prio");
  document.getElementById("activeBtn").textContent = t("active") + " · " + state.tasks.length;
  document.getElementById("historyBtn").textContent = t("history");
  document.getElementById("activeBtn").classList.toggle("active", state.view === "active");
  document.getElementById("historyBtn").classList.toggle("active", state.view === "history");
  document.getElementById("progress").hidden = state.view === "history";
  document.getElementById("tCritical").textContent = t("critical");
  document.getElementById("tHigh").textContent = t("high");
  document.getElementById("tNormal").textContent = t("normal");
  document.querySelectorAll(".prio-opt").forEach(btn => btn.textContent = prioLabel(btn.dataset.p));
}

function escapeHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function render() {
  applyLang();
  document.getElementById("locPill").textContent = state.locName;

  const counts = { C: 0, H: 0, N: 0 };
  const source = state.view === "history" ? state.history : state.tasks;
  for (const item of source) {
    const p = item.priority || "N";
    counts[p] = (counts[p] || 0) + 1;
  }
  document.getElementById("cA").textContent = source.length;
  document.getElementById("cC").textContent = counts.C;
  document.getElementById("cH").textContent = counts.H;
  document.getElementById("cN").textContent = counts.N;

  const denom = Math.max(1, state.sessionTotal);
  const doneVal = state.sessionDone;
  const pct = state.sessionTotal === 0 ? 0 : Math.min(100, Math.round((doneVal / denom) * 100));
  document.getElementById("progVal").textContent = `${doneVal} / ${state.sessionTotal}`;
  document.getElementById("progFill").style.width = `${pct}%`;

  document.querySelectorAll(".tab").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.f === state.filter);
  });

  const shown = state.filter === "A"
    ? source
    : source.filter(x => (x.priority || "N") === state.filter);

  const listEl = document.getElementById("list");
  if (shown.length === 0) {
    const isFiltered = state.filter !== "A" && source.length > 0;
    listEl.innerHTML = `
      <div class="empty">
        <div class="em">${isFiltered ? '{{search}}' : '{{robot}}'}</div>
        <div class="et">${isFiltered ? t("emptyFltTitle") : (state.view === "history" ? t("historyEmpty") : t("emptyTitle"))}</div>
        <div class="es">${isFiltered ? t("emptyFltSub") : (state.view === "history" ? "" : t("emptySub"))}</div>
      </div>`;
    return;
  }

  listEl.innerHTML = shown.map(item => {
    const p = item.priority || "N";
    return `
      <article class="card p${p}" data-id="${item.id}">
        ${state.view === "active" ? `<button class="chk" data-act="done" data-id="${item.id}" aria-label="${t("completeTask")}"></button>` : '<span class="done-mark">✓</span>'}
        <div class="card-body">
          <div class="desc">${escapeHtml(item.description)}</div>
          <div class="card-meta">
            ${state.view === "active" ? `<button class="p-pill ${p}" data-act="prio" data-id="${item.id}" data-p="${p}" title="${t("tapPrioHint")}">${prioLabel(p)}</button>` : `<span class="p-pill ${p}">${prioLabel(p)}</span>`}
            <span class="tid">№ ${item.id}</span>
          </div>
          ${state.view === "history" ? `<div class="tid">${t("completedAt")}: ${item.completed_at ? new Date(item.completed_at).toLocaleString(state.lang === "hy" ? "hy-AM" : "ru-RU") : "—"} · ${t("completedBy")}: ${escapeHtml(item.completed_by || "—")}</div>` : ""}
        </div>
        ${state.view === "active" ? `<button class="edit-btn" data-act="edit" data-id="${item.id}" aria-label="${t("edit")}">{{pen}}</button>` : ""}
      </article>`;
  }).join("");
}

async function loadTasks(showSpin = true) {
  const btn = document.getElementById("refreshBtn");
  if (showSpin) btn.classList.add("spin");
  try {
    const qs = forcedLoc ? `?loc=${encodeURIComponent(forcedLoc)}` : "";
    const data = await apiFetch("/api/webapp/tasks" + qs);
    state.lang = data.lang || "ru";
    state.locCode = data.location_code || state.locCode;
    state.locName = data.location_name || state.locCode;
    state.tasks = data.tasks || [];
    document.getElementById("openAddBtn").disabled = false;
    document.getElementById("historyBtn").disabled = false;
    if (!state.sessionInitialized) {
      state.sessionTotal = state.tasks.length;
      state.sessionInitialized = true;
    }
    render();
  } catch (e) {
    haptic("error");
    document.getElementById("list").innerHTML = `
      <div class="empty">
        <div class="em">🔒</div>
        <div class="et">${escapeHtml(e.message || t("errAuth"))}</div>
        <div class="es">${t("errAuth")}</div>
      </div>`;
  } finally {
    document.body.classList.remove("loading");
    btn.classList.remove("spin");
  }
}

async function completeTask(id) {
  const card = document.querySelector(`.card[data-id="${id}"]`);
  if (card) {
    card.classList.add("completing");
    card.querySelector(".chk").disabled = true;
  }
  try {
    const data = await apiFetch(`/api/webapp/tasks/${id}/complete`, {
      method: "POST",
      body: JSON.stringify({ location: state.locCode })
    });
    if (!data.ok) throw new Error(t("errNet"));
    haptic("success");
    state.sessionDone += 1;
    state.tasks = data.tasks || state.tasks.filter(x => x.id !== id);
    showToast(`#${id} ${t("doneToast")}`);
    render();
  } catch (e) {
    if (card) {
      card.classList.remove("completing");
      const chk = card.querySelector(".chk");
      if (chk) chk.disabled = false;
    }
    haptic("error");
    showToast(e.message || t("errNet"));
  }
}

async function cyclePriority(id, curPrio) {
  const nextP = PRIO_NEXT[curPrio] || "N";
  haptic("light");
  try {
    const data = await apiFetch(`/api/webapp/tasks/${id}/priority`, {
      method: "PATCH",
      body: JSON.stringify({ priority: nextP, location: state.locCode })
    });
    state.tasks = data.tasks || state.tasks;
    showToast(prioLabel(nextP));
    render();
  } catch (e) {
    haptic("error");
    showToast(e.message || t("errNet"));
  }
}

document.getElementById("list").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-act]");
  if (!btn) return;
  const id = Number(btn.dataset.id);
  if (btn.dataset.act === "done") completeTask(id);
  else if (btn.dataset.act === "prio") cyclePriority(id, btn.dataset.p || "N");
  else if (btn.dataset.act === "edit") openEditTask(id);
});

let historyRequest = 0;
async function loadTaskHistory() {
  const seq = ++historyRequest;
  const btn = document.getElementById("refreshBtn");
  btn.classList.add("spin");
  try {
    const data = await apiFetch(`/api/webapp/tasks/history?loc=${encodeURIComponent(state.locCode)}`);
    if (seq !== historyRequest) return;
    state.history = data.tasks || [];
    if (state.view !== "history") state.filter = "A";
    state.view = "history";
    render();
  } catch (e) { showToast(e.message || t("errNet")); }
  finally { if (seq === historyRequest) btn.classList.remove("spin"); }
}
document.getElementById("historyBtn").addEventListener("click", loadTaskHistory);
document.getElementById("activeBtn").addEventListener("click", () => {
  historyRequest++;
  document.getElementById("refreshBtn").classList.remove("spin");
  if (state.view === "active") return;
  state.view = "active";
  state.filter = "A";
  render();
  loadTasks();
});

document.getElementById("tabs").addEventListener("click", (e) => {
  const btn = e.target.closest(".tab");
  if (!btn) return;
  haptic("light");
  state.filter = btn.dataset.f;
  render();
});

document.getElementById("refreshBtn").addEventListener("click", () => {
  haptic("light");
  if (state.view === "history") loadTaskHistory();
  else loadTasks(true);
});

const modal = document.getElementById("modal");
const taskInput = document.getElementById("taskInput");

function openModal() {
  haptic("light");
  state.editId = null;
  document.getElementById("modalTitle").textContent = t("modalTitle");
  document.getElementById("submitTaskBtn").textContent = t("create");
  taskInput.value = "";
  state.newPrio = "N";
  document.querySelectorAll(".prio-opt").forEach(b => b.classList.toggle("sel", b.dataset.p === "N"));
  document.getElementById("taskError").textContent = "";
  modal.showModal();
  taskInput.focus();
}
function openEditTask(id) {
  const task = state.tasks.find(x => x.id === id);
  if (!task) return;
  state.editId = id;
  state.newPrio = task.priority || "N";
  document.getElementById("modalTitle").textContent = t("edit");
  document.getElementById("submitTaskBtn").textContent = t("save");
  taskInput.value = task.description;
  document.querySelectorAll(".prio-opt").forEach(b => b.classList.toggle("sel", b.dataset.p === state.newPrio));
  document.getElementById("taskError").textContent = "";
  modal.showModal();
  taskInput.focus();
}
function closeModal() {
  modal.close();
}

document.getElementById("openAddBtn").addEventListener("click", openModal);
document.getElementById("closeModalBtn").addEventListener("click", closeModal);
modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });

document.getElementById("prioGrid").addEventListener("click", (e) => {
  const btn = e.target.closest(".prio-opt");
  if (!btn) return;
  haptic("light");
  state.newPrio = btn.dataset.p;
  document.querySelectorAll(".prio-opt").forEach(b => b.classList.toggle("sel", b.dataset.p === state.newPrio));
});

document.getElementById("submitTaskBtn").addEventListener("click", async () => {
  const desc = taskInput.value.trim();
  if (!desc) { haptic("error"); taskInput.focus(); return; }
  const submitBtn = document.getElementById("submitTaskBtn");
  const editing = state.editId !== null;
  submitBtn.disabled = true;
  submitBtn.textContent = t("creating");
  try {
    const data = await apiFetch(editing ? `/api/webapp/tasks/${state.editId}` : "/api/webapp/tasks", {
      method: editing ? "PATCH" : "POST",
      body: JSON.stringify({
        description: desc,
        priority: state.newPrio,
        location: state.locCode
      })
    });
    state.tasks = data.tasks || state.tasks;
    if (!editing) state.sessionTotal += 1;
    if (!editing) {
      historyRequest++;
      document.getElementById("refreshBtn").classList.remove("spin");
      state.view = "active";
      state.filter = "A";
    }
    taskInput.value = "";
    state.newPrio = "N";
    document.querySelectorAll(".prio-opt").forEach(b => b.classList.toggle("sel", b.dataset.p === "N"));
    closeModal();
    haptic("success");
    showToast(editing ? t("saved") : t("addedToast"));
    state.editId = null;
    render();
  } catch (e) {
    haptic("error");
    document.getElementById("taskError").textContent = e.message || t("errNet");
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = editing ? t("save") : t("create");
  }
});

applyLang();
loadTasks(false);
</script>
</body>
</html>
""")
