"""Shared presentation for the two inline Telegram Mini Apps."""

_ICONS = {
    "pin": "M19 10q0 5-7 12Q5 15 5 10a7 7 0 1 1 14 0 M14.4 10a2.4 2.4 0 1 1-4.8 0a2.4 2.4 0 1 1 4.8 0",
    "arrow": "M4 12h16m-7-7 7 7-7 7",
    "cash": "M2 5h20v14H2zM15 12a3 3 0 1 1-6 0a3 3 0 1 1 6 0M5 11v2m14-2v2",
    "card": "M5 4h14q3 0 3 3v10q0 3-3 3H5q-3 0-3-3V7q0-3 3-3M2 9h20M6 15h4",
    "send": "M3 8h17l-4-4m5 12H4l4 4",
    "wallet": "M20 8V6a2 2 0 0 0-2-2H5C2 4 2 8 5 8h16v12H5q-2 0-2-2V6m18 6h-5v4h5",
    "tasks": "M9 4h6v4H9zM9 6H5v15h14V6h-4m-6 8 2 2 4-5",
    "pen": "m4 16 13-13 4 4-13 13-5 1zM14 6l4 4",
    "history": "M3 5v5h5M3 10a9 9 0 1 1 1 7m8-10v6l3 2",
    "close": "M6 6l12 12M6 18 18 6",
    "plus": "M4 12h16M12 4v16",
    "back": "M9 5h13v14H9l-7-7zM12 9l6 6m-6 0 6-6",
    "auto": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 2v20a10 10 0 0 0 0-20Z",
    "light": "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
    "dark": "M21 13A9 9 0 0 1 11 3a9.3 9.3 0 1 0 10 10Z",
    "pad": "M5 2h14v20H5zM8 6h8M9 11h.1M15 11h.1M9 15h.1M15 15h.1M9 18h.1M15 18h.1",
    "search": "M17 10A7 7 0 1 1 3 10a7 7 0 1 1 14 0Zm-2 5 6 6",
    "refresh": "M20 4v6h-6M4 20v-6h6M20 10a8 8 0 0 0-15-2m-1 6a8 8 0 0 0 15 2",
}


def _icon(name: str) -> str:
    return f'<svg aria-hidden="true" class="ico" viewBox="0 0 24 24"><use href="#i-{name}"/></svg>'


_SYMBOLS = '<svg aria-hidden="true" width="0" height="0" style="position:absolute"><defs>' + "".join(
    f'<path id="i-{name}" d="{path}"/>' for name, path in _ICONS.items()
) + '</defs></svg>'

_ROBOT = r"""<svg aria-hidden="true" class="robot" viewBox="0 0 110 94" fill="#fa754b" stroke="#39251c" stroke-width="2.6" stroke-linecap="round"><g transform="rotate(9 53 51)"><path d="M53 26V13"/><circle cx="53" cy="10" r="5" fill="#ffcb49"/><rect x="9" y="41" width="87" height="22" rx="6"/><rect x="17" y="24" width="71" height="53" rx="15"/><rect x="24" y="32" width="55" height="34" rx="10" fill="#fff9e8"/><path d="M38 43v7m24-7v7" stroke-width="5"/><path d="M46 55q5 6 10 0" fill="none"/><path d="M31 80h40l5 8H27z" stroke-linejoin="round" fill="#ffbf41"/></g><path d="M91 14v14m-7-7h14M8 69v9m-4-4h8" stroke="#cf4820"/></svg>"""

_STYLE = r"""
  :root {
    --brick: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 145 115' fill='none' stroke='%23cdeaff' stroke-width='1.1'%3E%3Cpath d='M30 16l140 81M23 36l132 77M10 53l117 67M4 84l130-75M18 99l130-75M28 115l130-75' opacity='.27'/%3E%3Cg transform='translate(82 20) rotate(-8)' stroke-linejoin='round'%3E%3Cpath d='m-42 28 48-26 47 26L5 55z' fill='%2375a8ff'/%3E%3Cpath d='M-42 28 5 55v31l-47-27z' fill='%234073f8'/%3E%3Cpath d='M5 55l48-27v31L5 86z' fill='%232155df'/%3E%3Cg transform='translate(5 14)'%3E%3Cpath d='M-10-6v7a10 5 0 0 0 20 0v-7' fill='%23497efc'/%3E%3Cellipse cy='-6' rx='10' ry='5' fill='%23a1c7ff'/%3E%3C/g%3E%3Cg transform='translate(-18 27)'%3E%3Cpath d='M-10-6v7a10 5 0 0 0 20 0v-7' fill='%23497efc'/%3E%3Cellipse cy='-6' rx='10' ry='5' fill='%23a1c7ff'/%3E%3C/g%3E%3Cg transform='translate(29 27)'%3E%3Cpath d='M-10-6v7a10 5 0 0 0 20 0v-7' fill='%23497efc'/%3E%3Cellipse cy='-6' rx='10' ry='5' fill='%23a1c7ff'/%3E%3C/g%3E%3Cg transform='translate(5 40)'%3E%3Cpath d='M-10-6v7a10 5 0 0 0 20 0v-7' fill='%23497efc'/%3E%3Cellipse cy='-6' rx='10' ry='5' fill='%23a1c7ff'/%3E%3C/g%3E%3Cpath d='m-22 55 8 5m-22-13 8 5' stroke-width='2'/%3E%3C/g%3E%3C/svg%3E");
    --wave: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 310 90' fill='none' stroke='%23bfff59'%3E%3Cpath opacity='0.1' d='M0 28 Q27 70 50 39T100 34M210 17 C245 100 263 -50 315 53'/%3E%3Cpath opacity='0.14300000000000002' d='M0 31 Q27 71 50 42T100 37M210 20 C245 100 263 -46 315 55'/%3E%3Cpath opacity='0.186' d='M0 34 Q27 72 50 45T100 40M210 23 C245 100 263 -42 315 57'/%3E%3Cpath opacity='0.229' d='M0 37 Q27 73 50 48T100 43M210 26 C245 100 263 -38 315 59'/%3E%3Cpath opacity='0.272' d='M0 40 Q27 74 50 51T100 46M210 29 C245 100 263 -34 315 61'/%3E%3Cpath opacity='0.31499999999999995' d='M0 43 Q27 75 50 54T100 49M210 32 C245 100 263 -30 315 63'/%3E%3Cpath opacity='0.358' d='M0 46 Q27 76 50 57T100 52M210 35 C245 100 263 -26 315 65'/%3E%3Cpath opacity='0.401' d='M0 49 Q27 77 50 60T100 55M210 38 C245 100 263 -22 315 67'/%3E%3Cpath opacity='0.44399999999999995' d='M0 52 Q27 78 50 63T100 58M210 41 C245 100 263 -18 315 69'/%3E%3Cpath opacity='0.487' d='M0 55 Q27 79 50 66T100 61M210 44 C245 100 263 -14 315 71'/%3E%3Cpath opacity='0.5299999999999999' d='M0 58 Q27 80 50 69T100 64M210 47 C245 100 263 -10 315 73'/%3E%3Cpath opacity='0.573' d='M0 61 Q27 81 50 72T100 67M210 50 C245 100 263 -6 315 75'/%3E%3Cpath opacity='0.616' d='M0 64 Q27 82 50 75T100 70M210 53 C245 100 263 -2 315 77'/%3E%3Cpath opacity='0.6589999999999999' d='M0 67 Q27 83 50 78T100 73M210 56 C245 100 263 2 315 79'/%3E%3Cpath opacity='0.702' d='M0 70 Q27 84 50 81T100 76M210 59 C245 100 263 6 315 81'/%3E%3Cpath opacity='0.7449999999999999' d='M0 73 Q27 85 50 84T100 79M210 62 C245 100 263 10 315 83'/%3E%3C/svg%3E");
  }
  :root {
    color-scheme: light;
    --bg: #f5f8fe;
    --card: #fff;
    --text: #101e35;
    --hint: #596a84;
    --accent: #2055e8;
    --ink: #fff;
    --soft: #e6edff;
    --line: #dbe3f1;
    --rail: #e6ecf7;
    --red: #b62d39;
    --amber: #96520c;
    --green: #117452;
    --bottom: max(env(safe-area-inset-bottom), var(--tg-content-safe-area-inset-bottom, 0px), var(--tg-safe-area-inset-bottom, 0px));
    --footer: calc(144px + var(--bottom));
    --pad: clamp(12px, 4.6vw, 22px);
  }
  :root[data-theme=dark] {
    color-scheme: dark;
    --bg: #131514;
    --card: #212422;
    --text: #f6f8f5;
    --hint: #b0b9b1;
    --accent: #c4fa68;
    --ink: #151a12;
    --soft: #303c24;
    --line: #383e39;
    --rail: #212422;
    --red: #ff948d;
    --amber: #ffc47c;
    --green: #73deb0;
  }
  * { box-sizing:border-box; -webkit-tap-highlight-color:transparent }
  [hidden] { display:none !important }
  html {
    background:var(--bg);
    scroll-padding-block:12px calc(var(--footer) + 16px);
    -webkit-text-size-adjust:100%;
    text-size-adjust:100%;
    touch-action:pan-x pan-y;
  }
  body {
    margin:auto; max-width:600px; color:var(--text);
    padding:calc(10px + var(--tg-content-safe-area-inset-top, 0px)) var(--pad) calc(var(--footer) + 18px);
    font:15px/1.36 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
    letter-spacing:-.015em; font-variant-numeric:tabular-nums;
  }
  button,input,select,textarea { min-width:0; font:inherit; color:inherit; letter-spacing:inherit; background:none; border:0 }
  /* Keep form controls at least 16px to avoid focus zoom in mobile WebViews. */
  input,textarea,select { font-size:16px }
  button,a,summary,select { cursor:pointer; touch-action:manipulation }
  button,a { padding:0; display:flex; align-items:center; justify-content:center; gap:7px; font-weight:600; text-decoration:none; transition:transform .14s,background-color .15s }
  button:active:not(:disabled),a:active { transform:scale(.97) }
  button:disabled { opacity:.58; cursor:default }
  :focus-visible { outline:3px solid var(--accent); outline-offset:2px }
  input,textarea { display:block; width:100%; padding:14px; border-radius:16px; border:1px solid var(--line); background:var(--card) }
  ::placeholder { color:var(--hint); opacity:.9 }
  .ico { width:20px; height:20px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; flex:none }
  .top,.title,.sheet-hd { display:flex; align-items:center; justify-content:space-between; gap:10px }
  .top { font-size:13px; font-weight:600; gap:6px }
  .branch { display:flex; align-items:center; gap:5px; min-width:0 }
  .branch svg { color:var(--accent); width:17px }
  #locPill,#execPill { overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
  .tools { display:flex; align-items:center; flex:none; gap:4px }
  #execPill { color:var(--hint); margin-left:auto; max-width:36%; font-weight:500 }
  .icon-btn { width:42px; height:42px; flex:none; border-radius:50%; background:var(--card); border:1px solid var(--line) }
  .theme { position:relative; display:grid; place-items:center; color:var(--accent) }
  .theme select { position:absolute; inset:0; opacity:0; width:100%; height:100% }
  .theme:focus-within { outline:2px solid var(--accent) }
  .theme use[href="#i-auto"] { fill:currentColor; fill-rule:evenodd }
  .title { margin:0 0 10px; min-height:62px }
  h1 { margin:0; font-size:clamp(24px,7.7vw,33px); line-height:1.12; letter-spacing:-.04em; overflow-wrap:anywhere }
  :lang(hy) h1 { font-size:clamp(21px,7vw,32px) }
  .robot { width:clamp(55px,19vw,78px); flex:none; transform:rotate(-4deg) }
  :root[data-theme=dark] .robot { filter:drop-shadow(0 0 1px #ffdfad) }
  .segments { display:flex; background:var(--rail); padding:4px; gap:3px; border-radius:16px; margin-bottom:16px }
  .segments button { flex:1; min-height:40px; border-radius:12px; color:var(--hint); font-size:14px; overflow-wrap:anywhere }
  .segments .active { background:var(--card); color:var(--text); box-shadow:0 1px 5px #16244917 }
  [data-theme=dark] .segments .active { background:var(--soft); color:var(--accent) }
  .feature { isolation:isolate; position:relative; overflow:hidden; border-radius:21px; padding:16px 18px; color:white; background:linear-gradient(115deg,#1848e3,#3e78ff) }
  .feature::before { content:""; position:absolute; z-index:-1; inset:0; background:var(--brick) right center / auto 100% no-repeat; pointer-events:none }
  [data-theme=dark] .feature { background:var(--card); color:var(--accent); box-shadow:inset 0 0 0 1px var(--line) }
  [data-theme=dark] .feature::before { background-image:var(--wave); mask-image:linear-gradient(90deg,transparent 60%,black 80%) }
  .feature .caption { font-size:13px; font-weight:550; display:block; max-width:66%; opacity:.95 }
  [data-theme=dark] .feature .caption { color:var(--text) }
  .dock { position:fixed; z-index:5; background:var(--bg); bottom:0; left:50%; transform:translateX(-50%); width:min(100%,600px); padding:10px var(--pad) var(--bottom); box-shadow:0 -8px 14px var(--bg) }
  .primary-btn,.submit-btn,.fab { width:100%; min-height:52px; padding:12px; border-radius:16px; font-size:16px; background:var(--accent); color:var(--ink); font-weight:650 }
  .nav { display:flex; margin:12px calc(-1 * var(--pad)) 0; background:var(--card); padding:4px; border-top:1px solid var(--line) }
  .nav>* { flex:1; font-weight:600; font-size:14px; min-height:48px; display:flex; align-items:center; justify-content:center; gap:7px; color:var(--hint) }
  .nav [aria-current] { color:var(--accent) }
  [data-theme=dark] .nav { background:var(--bg) }
  .toast { position:fixed; bottom:calc(12px + var(--footer)); z-index:30; left:50%; transform:translate(-50%,8px); width:max-content; max-width:min(92vw,530px); border-radius:16px; background:var(--text); color:var(--bg); padding:13px 17px; font-weight:550; font-size:14px; opacity:0; pointer-events:none; transition:.18s; overflow-wrap:anywhere }
  .toast.show { opacity:1; transform:translate(-50%,0) }
  dialog { width:min(100%,600px); max-width:100%; border:0; border-radius:24px 24px 0 0; background:var(--bg); color:var(--text); margin:auto auto 0; padding:18px var(--pad) calc(18px + var(--bottom)); max-height:92dvh; overflow:auto; overscroll-behavior:contain }
  dialog[open] { animation:rise .18s ease-out }
  dialog::backdrop { background:#08112680 }
  body:has(dialog[open]) { overflow:hidden }
  h3 { font-size:21px; line-height:1.2; margin:0; letter-spacing:-.025em }
  .field-lbl,.lbl { color:var(--hint); font-size:13px; font-weight:600; display:flex; justify-content:space-between; gap:8px; margin-bottom:7px }
  .loading .feature,.skeleton { background:linear-gradient(100deg,var(--rail) 30%,var(--card),var(--rail) 70%); background-size:300% 100%; animation:shine 1.4s infinite }
  .loading .feature>* { visibility:hidden }
  .loading .feature::before { display:none }
  @keyframes shine { to { background-position:-150% 0 } }
  @keyframes rise { from { opacity:0; transform:translateY(9px) } }
  @media(max-width:360px) { .segments button,.nav>* { font-size:12px } }
  @media(prefers-reduced-motion:reduce) { * { animation:none!important; transition:none!important } }
"""

_BOOT = r"""
const tg = window.Telegram?.WebApp;
const themeKey = "robixlab.theme";
const prefersDark = window.matchMedia("(prefers-color-scheme: dark)");
let themeMode = "auto";
try {
  const saved = localStorage.getItem(themeKey);
  if (["light", "dark"].includes(saved)) themeMode = saved;
} catch {}
function applyTheme() {
  const automatic = tg?.initData ? tg.colorScheme : (prefersDark.matches ? "dark" : "light");
  const theme = themeMode === "auto" ? automatic : themeMode;
  document.documentElement.dataset.theme = theme;
  const icon = document.querySelector(".theme use");
  if (icon) icon.setAttribute("href", "#i-" + themeMode);
  const color = theme === "dark" ? "#131514" : "#f5f8fe";
  try {
    if (tg?.isVersionAtLeast("6.9")) tg.setHeaderColor(color);
    if (tg?.isVersionAtLeast("6.1")) tg.setBackgroundColor(color);
    if (tg?.isVersionAtLeast("7.10")) tg.setBottomBarColor(color);
  } catch {}
}
applyTheme();
tg?.onEvent("themeChanged", applyTheme);
prefersDark.addEventListener?.("change", applyTheme);
"""

_HEADER = r"""
<div class="toast" id="toast" role="status"></div>
<header>
  <div class="top">
    <div class="branch">{{pin}}<span id="locPill">…</span></div>
    {{context}}
    <div class="tools">
      {{refreshButton}}
      <label class="icon-btn theme">
        {{auto}}
        <select id="themeSelect" aria-label="Тема">
          <option value="auto">Как в Telegram</option>
          <option value="light">Светлая</option>
          <option value="dark">Тёмная</option>
        </select>
      </label>
    </div>
  </div>
  <div class="title"><h1 id="pageTitle">{{title}}</h1>{{robot}}</div>
</header>
"""

_NAV = r"""
<nav class="nav">
  {{cashNav}}{{taskNav}}
</nav>
"""

_CONTROLS = r"""
const themeSelect = document.getElementById("themeSelect");
themeSelect.value = themeMode;
themeSelect.addEventListener("change", () => {
  themeMode = themeSelect.value;
  try { localStorage.setItem(themeKey, themeMode); } catch {}
  applyTheme();
});
applyTheme();
function localizeShell(lang, locationCode) {
  document.documentElement.lang = lang;
  const hy = lang === "hy";
  themeSelect.setAttribute("aria-label", hy ? "Թեմա" : "Тема");
  const labels = hy ? ["Ինչպես Telegram-ում", "Բաց", "Մուգ"] : ["Как в Telegram", "Светлая", "Тёмная"];
  labels.forEach((label, i) => themeSelect.options[i].textContent = label);
  document.getElementById("navCash").textContent = hy ? "Դրամարկղ" : "Касса";
  document.getElementById("navTasks").textContent = hy ? "Առաջադրանքներ" : "Задачи";
  const link = document.querySelector(".nav a");
  link.href = link.pathname + (locationCode ? "?loc=" + encodeURIComponent(locationCode) : "");
  document.querySelectorAll(".close").forEach(btn => btn.setAttribute("aria-label", hy ? "Փակել" : "Закрыть"));
}
const dock = document.querySelector(".dock");
function sizeDock() {
  document.documentElement.style.setProperty("--footer", dock.offsetHeight + "px");
}
if (window.ResizeObserver) new ResizeObserver(sizeDock).observe(dock);
sizeDock();
tg?.ready();
tg?.expand();
"""


def render_app(page: str, content: str) -> str:
    """Expand only static template fragments, before any user data is loaded."""
    cash = page == "kassa"
    title = "Касса" if cash else "Задачи"
    cash_nav = '{{wallet}}<span id="navCash">Касса</span>'
    task_nav = '{{tasks}}<span id="navTasks">Задачи</span>'
    fragments = {
        "style": _STYLE,
        "boot": _BOOT,
        "header": _SYMBOLS + _HEADER,
        "nav": _NAV,
        "controls": _CONTROLS,
        "title": title,
        "robot": _ROBOT,
        "context": '<span id="execPill"></span>' if cash else "",
        "refreshButton": "" if cash else '<button id="refreshBtn" class="icon-btn" aria-label="Обновить">{{refresh}}</button>',
        "cashNav": f'<span aria-current="page">{cash_nav}</span>' if cash else f'<a href="/webapp/kassa">{cash_nav}</a>',
        "taskNav": f'<a href="/webapp/tasks">{task_nav}</a>' if cash else f'<span aria-current="page">{task_nav}</span>',
    }
    for name, value in fragments.items():
        content = content.replace("{{" + name + "}}", value)
    for name in _ICONS:
        content = content.replace("{{" + name + "}}", _icon(name))
    return content
