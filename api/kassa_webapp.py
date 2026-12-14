# api/kassa_webapp.py
# Telegram Mini App (WebApp) for RobixLab Kassa: Payments, Expenses (/rc), Cash Reconciliation (/check), Undo (/undo)

from api.webapp_ui import render_app


KASSA_WEBAPP_HTML = render_app("kassa", r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<title>RobixLab Касса</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<script>{{boot}}</script>
<style>
{{style}}
  .panel,.status-banner,.pref-notice,.clear-btn { display:none }
  .panel.active,.status-banner.show,.pref-notice.show { display:block }
  .box+.box,.status-banner { margin-top:16px }
  .inp-wrap { position:relative }
  .inp-wrap>.ico,.clear-btn { position:absolute; top:50%; transform:translateY(-50%); color:var(--hint) }
  .inp-wrap>.ico { left:14px; pointer-events:none }
  #studentQuery { padding-inline:42px }
  .clear-btn { right:0; width:44px; height:44px }
  .clear-btn.show { display:flex }
  .clear-btn:active:not(:disabled) { transform:translateY(-50%) scale(.9) }
  #searchStatus { font-weight:500; text-align:right; max-width:60%; color:var(--accent) }
  .results:not(:empty) { margin-top:8px; background:var(--card); border-radius:16px; border:1px solid var(--line); overflow:hidden }
  .c-item { display:flex; align-items:center; width:100%; justify-content:space-between; gap:8px; padding:12px; text-align:left }
  .c-item+.c-item { border-top:1px solid var(--line) }
  .c-item.sel { background:var(--soft); color:var(--accent) }
  .c-item.sel .c-main { margin-right:auto }
  .c-main { min-width:0 }
  .c-name,.c-sub { overflow-wrap:anywhere }
  .c-name { font-weight:650 }
  .c-sub,.date-hint { font-size:13px; color:var(--hint); font-weight:400; margin-top:4px }
  .c-tag { flex:none; font-size:13px; font-weight:650 }
  .warn,.pref-notice { color:var(--amber) }
  .pref-notice { font-size:13px; margin-top:8px }
  .money { position:relative; display:flex; gap:6px; align-items:center; margin-top:4px }
  .money input,.formatted { color:inherit; font-size:clamp(30px,9vw,42px); font-weight:700; padding:0; border:0; background:none; width:100%; appearance:textfield; border-radius:3px; line-height:1.25; letter-spacing:-.035em }
  .formatted { display:none; position:absolute; pointer-events:none }
  .money input.has-value:not(:focus) { color:transparent }
  .money input.has-value:not(:focus)+.formatted { display:block }
  .feature:has(.key-open)::before { right:62px; background-size:auto 83% }
  [data-theme=dark] .feature:has(.key-open)::before { right:0; background-size:auto 100% }
  @media(max-width:365px) { .feature:has(.key-open)::before { opacity:.32 } }
  .money input::-webkit-inner-spin-button,.money input::-webkit-outer-spin-button { appearance:none }
  .money input::placeholder { color:inherit; opacity:.86 }
  .money input:focus-visible { outline:none }
  .feature:focus-within { box-shadow:inset 0 0 0 2px currentColor,0 0 0 2px var(--accent) }
  .feature:focus-within::before,.feature.long::before { opacity:.1 }
  .feature.long input,.feature.long .formatted { font-size:clamp(20px,6vw,31px) }
  .key-open { width:44px; height:44px; position:absolute; right:0; top:calc(50% - 22px); background:#12204e70; color:white; border-radius:14px }
  [data-theme=dark] .key-open { background:var(--soft); color:var(--accent) }
  #payAmount,#rcAmount { padding-right:48px }
  .chips { display:flex; gap:6px; flex-wrap:wrap; margin-top:9px }
  .chip { min-height:41px; flex:auto; padding:6px 9px; border-radius:12px; font-size:13px; background:var(--card); border:1px solid var(--line) }
  #payChips,#rcChips { display:grid; grid-template-columns:repeat(5,1fr); gap:4px }
  .chip[data-v] { padding-inline:0; font-size:clamp(11px,3.4vw,14px); white-space:nowrap }
  .methods { display:grid; grid-template-columns:repeat(3,1fr); gap:7px }
  .m-btn { flex-direction:column; font-size:clamp(12px,3.55vw,15px); min-height:76px; border:1px solid var(--line); background:var(--card); border-radius:16px; overflow-wrap:anywhere }
  .m-btn .ico { width:23px; height:23px }
  .chip.active,.m-btn.sel { color:var(--accent); background:var(--soft); border-color:var(--accent) }
  #transferDateBox { padding-bottom:5px }
  .dds-card { display:flex; align-items:center; justify-content:space-between; padding:14px; gap:10px; border:1px solid var(--line); background:var(--card); border-radius:16px; margin-bottom:16px }
  .dds-val { font-size:22px; font-weight:700; overflow-wrap:anywhere }
  .switch-btn { background:var(--soft); color:var(--accent); font-size:13px; min-height:44px; border-radius:13px; padding:8px; flex:none }
  #lastPayBox { margin-top:16px; border-top:1px solid var(--line) }
  summary { padding:14px 0; font-size:14px; font-weight:600; color:var(--hint) }
  summary .ico { vertical-align:middle; margin:0 5px }
  #lastPayInfo { font-weight:600; overflow-wrap:anywhere }
  .danger-btn { color:var(--red); min-height:46px; font-size:14px }
  .status-banner { border:1px solid var(--line); background:var(--card); padding:15px; border-radius:16px; overflow-wrap:anywhere; white-space:pre-line; animation:rise .2s ease }
  .ok { color:var(--green) }
  .err { color:var(--red) }
  .pad { display:grid; grid-template-columns:repeat(3,1fr); gap:6px; margin-bottom:14px }
  .pad button { min-height:49px; border-radius:14px; background:var(--card); font-size:22px }
  #padValue { display:block; text-align:center; font-size:clamp(23px,7vw,34px); font-weight:650; color:var(--accent); margin:14px 0 }
  #reviewInfo { display:grid; gap:10px; margin:16px 0; overflow-wrap:anywhere }
  #reviewInfo strong { color:var(--accent); font-size:26px }
  #reviewInfo span { color:var(--hint) }
</style>
</head>
<body class="loading">
{{header}}
<nav class="segments" id="tabs">
  <button class="tab active" data-t="pay" type="button" id="tabPay">Оплата</button>
  <button class="tab" data-t="rc" type="button" id="tabRc">Расход</button>
  <button class="tab" data-t="check" type="button" id="tabCheck">Сверка</button>
</nav>

<!-- TAB 1: PAYMENT -->
<section class="panel active" id="panel-pay">
  <div class="box">
    <div class="lbl">
      <span id="lblStudent">Ученик (Alfa CRM)</span>
      <span id="searchStatus"></span>
    </div>
    <div class="inp-wrap">{{search}}
      <input type="text" id="studentQuery" aria-labelledby="lblStudent" placeholder="Имя, фамилия или CRM ID..." autocomplete="off">
      <button class="clear-btn" id="clearStudentBtn" aria-label="Очистить" type="button">{{close}}</button>
    </div>
    <div class="results" id="studentResults"></div>
    <div class="pref-notice" id="prefNotice"></div>
  </div>

  <div class="box">
    <div class="feature">
      <label class="caption" id="lblAmount" for="payAmount">Сумма оплаты · AMD</label>
      <div class="money">
        <input type="number" id="payAmount" inputmode="numeric" placeholder="0">
        <button type="button" class="key-open" data-input="payAmount" aria-label="Клавиатура">{{pad}}</button>
      </div>
    </div>
    <div class="chips" id="payChips">
      <button class="chip" data-v="2000" type="button">2 000</button>
      <button class="chip" data-v="25000" type="button">25 000</button>
      <button class="chip" data-v="30000" type="button">30 000</button>
      <button class="chip" data-v="40000" type="button">40 000</button>
      <button class="chip" data-v="50000" type="button">50 000</button>
    </div>
  </div>

  <div class="box">
    <div class="lbl"><span id="lblMethod">Способ оплаты</span></div>
    <div class="methods" id="methodGrid">
      <button class="m-btn sel n" data-m="n" type="button">{{cash}} <span id="mCash">Наличные</span></button>
      <button class="m-btn bn" data-m="b.n" type="button">{{card}} <span id="mTerm">Терминал</span></button>
      <button class="m-btn c" data-m="c" type="button">{{send}} <span id="mCard">Перевод</span></button>
    </div>
  </div>

  <div class="box" id="transferDateBox" style="display:none;">
    <div class="lbl"><span id="lblTransferDate">Дата перевода на карту</span></div>
    <input type="date" id="transferDate" aria-labelledby="lblTransferDate">
    <div class="chips" id="dateChips">
      <button class="chip" data-d="today" type="button" id="chipToday">Сегодня</button>
      <button class="chip" data-d="yesterday" type="button" id="chipYesterday">Вчера</button>
    </div>
    <div class="date-hint" id="transferDateHint">Эта дата запишется в ДДС, AlfaCRM и уведомление о переводе.</div>

    <div class="lbl" style="margin-top:14px;"><span id="lblTransferSource">Откуда был перевод</span></div>
    <div class="chips" id="sourceChips">
      <button class="chip" data-s="RocketLine" type="button">RocketLine</button>
      <button class="chip" data-s="Ameria Credit" type="button">Ameria Credit</button>
      <button class="chip" data-s="IDbank transfer" type="button">IDbank transfer</button>
      <button class="chip" data-s="AmeriaTransfer" type="button">AmeriaTransfer</button>
      <button class="chip" data-s="__custom__" type="button" id="chipSrcOther">Другое...</button>
    </div>
    <input type="text" id="transferSourceCustom" aria-labelledby="lblTransferSource" placeholder="Укажите банк или сервис..." style="display:none;margin-top:8px;">
  </div>

  <div class="status-banner" role="status" id="payResult"></div>

  <details id="lastPayBox" hidden>
    <summary>{{history}}<span id="lblLastPay">Последний платёж</span></summary>
    <div id="lastPayInfo"></div>
    <button class="danger-btn" id="undoPayBtn" type="button"><span id="btnUndoText">Отменить последний платёж</span></button>
  </details>
</section>

<!-- TAB 2: EXPENSE (/rc) -->
<section class="panel" id="panel-rc">
  <div class="box">
    <div class="feature">
      <label class="caption" id="lblRcAmount" for="rcAmount">Сумма расхода · AMD</label>
      <div class="money">
        <input type="number" id="rcAmount" inputmode="numeric" placeholder="0">
        <button type="button" class="key-open" data-input="rcAmount" aria-label="Клавиатура">{{pad}}</button>
      </div>
    </div>
    <div class="chips" id="rcChips">
      <button class="chip" data-v="1000" type="button">1 000</button>
      <button class="chip" data-v="2000" type="button">2 000</button>
      <button class="chip" data-v="5000" type="button">5 000</button>
      <button class="chip" data-v="10000" type="button">10 000</button>
      <button class="chip" data-v="20000" type="button">20 000</button>
    </div>
  </div>

  <div class="box">
    <div class="lbl"><span id="lblRcReason">Причина расхода</span></div>
    <input type="text" id="rcReason" aria-labelledby="lblRcReason" placeholder="Например: Хозтовары, вода, маркеры...">
  </div>

  <div class="status-banner" role="status" id="rcResult"></div>
</section>

<!-- TAB 3: CHECK KASSA (/check) -->
<section class="panel" id="panel-check">
  <div class="box">
    <div class="dds-card">
      <div>
        <div class="lbl" style="margin-bottom:2px;"><span id="lblDdsCur">Текущее сальдо по ДДС</span></div>
        <div class="dds-val" id="ddsVal">— AMD</div>
        <div class="date-hint" id="ddsUpdatedAt"></div>
      </div>
      <button class="switch-btn" id="loadDdsBtn" type="button">{{refresh}} <span id="btnLoadDds">Показать</span></button>
    </div>

    <div class="feature">
      <label class="caption" id="lblCheckAmount" for="checkAmount">Наличные в кассе · AMD</label>
      <div class="money">
        <input type="number" id="checkAmount" inputmode="decimal" placeholder="0">
      </div>
    </div>
  </div>

  <div class="status-banner" role="status" id="checkResult"></div>
</section>

<footer class="dock">
  <button class="primary-btn" data-tab="pay" disabled id="submitPayBtn" type="button"><span id="btnPayText">Провести оплату</span>{{arrow}}</button>
  <button class="primary-btn" data-tab="rc" disabled hidden id="submitRcBtn" type="button"><span id="btnRcText">Записать расход в ДДС</span>{{arrow}}</button>
  <button class="primary-btn" data-tab="check" disabled hidden id="submitCheckBtn" type="button"><span id="btnCheckText">Сверить кассу и отправить отчёт</span>{{arrow}}</button>
  {{nav}}
</footer>

<dialog id="keypad" aria-labelledby="padTitle">
  <div class="sheet-hd">
    <h3 id="padTitle"></h3>
    <button class="icon-btn close" type="button">{{close}}</button>
  </div>
  <output id="padValue"></output>
  <div class="pad">
    <button>1</button><button>2</button><button>3</button>
    <button>4</button><button>5</button><button>6</button>
    <button>7</button><button>8</button><button>9</button>
    <button>00</button><button>0</button><button id="erase">{{back}}</button>
  </div>
  <button class="submit-btn" id="applyAmount"></button>
</dialog>

<dialog id="review" aria-labelledby="reviewTitle">
  <div class="sheet-hd">
    <h3 id="reviewTitle"></h3>
    <button class="icon-btn close" type="button">{{close}}</button>
  </div>
  <div id="reviewInfo"></div>
  <button class="submit-btn" id="confirmPayment"></button>
</dialog>

<script>
{{controls}}
const urlParams = new URLSearchParams(window.location.search);
const forcedLoc = urlParams.get("loc") || "";
const initTab = urlParams.get("tab") || "pay";

const I18N = {
  ru: {
    title: "Касса",
    tabPay: "Оплата",
    tabRc: "Расход",
    tabCheck: "Сверка",
    lblStudent: "Ученик (Alfa CRM)",
    studentPh: "Имя, фамилия или CRM ID...",
    searching: "Поиск...",
    noStudents: "Клиенты не найдены",
    lblAmount: "Сумма (AMD)",
    lblMethod: "Способ оплаты",
    mCash: "Наличные",
    mTerm: "Терминал",
    mCard: "Перевод",
    lblTransferDate: "Дата перевода на карту",
    transferDateHint: "Эта дата запишется в ДДС, AlfaCRM и уведомление о переводе.",
    lblTransferSource: "Откуда был перевод",
    chipSrcOther: "Другое...",
    srcCustomPh: "Укажите банк или сервис...",
    enterSourceErr: "Выберите или укажите, откуда был перевод",
    chipToday: "Сегодня",
    chipYesterday: "Вчера",
    enterDateErr: "Выберите дату перевода на карту",
    btnPay: "Провести оплату",
    review: "Проверьте платёж", keypad: "Клавиатура", done: "Готово",
    erase: "Стереть цифру", clear: "Очистить", actual: "Факт", ledger: "По ДДС",
    paying: "Проводим в CRM и ДДС...",
    lblLastPay: "Последний платёж",
    btnUndo: "Отменить последний платёж",
    undoing: "Отменяем платёж...",
    lblRcAmount: "Сумма расхода (AMD)",
    lblRcReason: "Причина расхода",
    rcReasonPh: "Например: Вода, канцтовары...",
    btnRc: "Записать расход в ДДС",
    savingRc: "Записываем в ДДС...",
    lblDdsCur: "Текущее сальдо по ДДС",
    btnLoadDds: "Узнать",
    lblCheckAmount: "Фактическая сумма в кассе (AMD)",
    btnCheck: "Сверить кассу и отправить отчёт",
    checking: "Сверяем с таблицей ДДС...",
    prefWarn: "У ученика нет префикса филиала — при оплате автоматически добавится",
    selectStudentErr: "Сначала выберите ученика из списка поиска",
    enterAmountErr: "Введите корректную сумму",
    enterReasonErr: "Укажите причину расхода",
    unregErr: "Сначала зарегистрируйте имя в боте командой /start",
    undoConfirm: "Отменить этот платёж в Alfa CRM и ДДС?",
    undoConfirmTitle: "Подтвердите отмену",
    undoCancel: "Оставить",
    undoOk: "Отменить",
    sheetPartial: "Платёж записан в Alfa CRM, но запись в ДДС не подтверждена. Проверьте таблицу вручную.",
    expenseUnknown: "Не удалось подтвердить запись. Проверьте ДДС перед повтором.",
    ddsUpdated: "Обновлено",
    checkMatch: "Суммы совпадают!",
    checkDiff: "Расхождение",
    searchError: "Не удалось выполнить поиск. Попробуйте ещё раз.",
    errorShort: "Ошибка",
    requestError: "Операция не подтверждена. Проверьте статус перед повтором.",
  },
  hy: {
    title: "Դրամարկղ",
    tabPay: "Վճարում",
    tabRc: "Ծախս",
    tabCheck: "Ստուգում",
    lblStudent: "Աշակերտ (Alfa CRM)",
    studentPh: "Անուն, ազգանուն կամ CRM ID...",
    searching: "Որոնում...",
    noStudents: "Աշակերտներ չեն գտնվել",
    lblAmount: "Գումար (AMD)",
    lblMethod: "Վճարման եղանակ",
    mCash: "Կանխիկ",
    mTerm: "Տերմինալ",
    mCard: "Փոխանցում",
    lblTransferDate: "Փոխանցման ամսաթիվ",
    transferDateHint: "Այս ամսաթիվը կգրանցվի ԴԴՍ-ում, AlfaCRM-ում և փոխանցման ծանուցման մեջ։",
    lblTransferSource: "Որտեղից է կատարվել փոխանցումը",
    chipSrcOther: "Այլ...",
    srcCustomPh: "Նշեք բանկը կամ համակարգը...",
    enterSourceErr: "Ընտրեք կամ գրեք՝ որտեղից է կատարվել փոխանցումը",
    chipToday: "Այսօր",
    chipYesterday: "Երեկ",
    enterDateErr: "Ընտրեք փոխանցման ամսաթիվը",
    btnPay: "Գրանցել վճարումը",
    review: "Ստուգեք վճարումը", keypad: "Ստեղնաշար", done: "Պատրաստ է",
    erase: "Ջնջել թվանշանը", clear: "Մաքրել", actual: "Փաստացի", ledger: "Ըստ ԴԴՍ-ի",
    paying: "Գրանցվում է CRM և ԴԴՍ...",
    lblLastPay: "Վերջին վճարումը",
    btnUndo: "Չեղարկել վերջին վճարումը",
    undoing: "Չեղարկվում է...",
    lblRcAmount: "Ծախսի գումար (AMD)",
    lblRcReason: "Ծախսի պատճառ",
    rcReasonPh: "Օրինակ՝ Ջուր, գրենական պիտույքներ...",
    btnRc: "Գրանցել ծախսը ԴԴՍ-ում",
    savingRc: "Գրանցվում է ԴԴՍ-ում...",
    lblDdsCur: "ԴԴՍ ընթացիկ մնացորդ",
    btnLoadDds: "Ցույց տալ",
    lblCheckAmount: "Փաստացի գումարը դրամարկղում (AMD)",
    btnCheck: "Ստուգել դրամարկղը և ուղարկել",
    checking: "Ստուգվում է ԴԴՍ-ի հետ...",
    prefWarn: "Աշակերտը չունի մասնաճյուղի պրեֆիքս — վճարելիս ավտոմատ կավելացվի",
    selectStudentErr: "Նախ ընտրեք աշակերտին որոնման ցանկից",
    enterAmountErr: "Մուտքագրեք ճիշտ գումար",
    enterReasonErr: "Նշեք ծախսի պատճառը",
    unregErr: "Նախ գրանցեք ձեր անունը բոտում՝ /start հրամանով",
    undoConfirm: "Չեղարկե՞լ այս վճարումը Alfa CRM-ում և ԴԴՍ-ում։",
    undoConfirmTitle: "Հաստատեք չեղարկումը",
    undoCancel: "Թողնել",
    undoOk: "Չեղարկել",
    sheetPartial: "Վճարումը գրանցվել է Alfa CRM-ում, սակայն ԴԴՍ գրառումը չի հաստատվել։ Ձեռքով ստուգեք աղյուսակը։",
    expenseUnknown: "Գրառումը չհաստատվեց։ Կրկնելուց առաջ ստուգեք ԴԴՍ-ն։",
    ddsUpdated: "Թարմացվել է",
    checkMatch: "Գումարները համընկնում են։",
    checkDiff: "Տարբերություն",
    searchError: "Որոնումը չհաջողվեց։ Փորձեք կրկին։",
    errorShort: "Սխալ",
    requestError: "Գործողությունը չհաստատվեց։ Կրկնելուց առաջ ստուգեք դրա կարգավիճակը։",
  }
};

let state = {
  lang: "ru",
  locCode: forcedLoc || "GN",
  locName: "...",
  crmPrefix: "G.N",
  executorName: "...",
  isRegistered: true,
  tab: ["pay", "rc", "check"].includes(initTab) ? initTab : "pay",
  selectedStudent: null,
  candidates: [],
  method: "n",
  transferSource: "",
  transferSourceCustom: false,
  lastPayment: null,
};
let searchSequence = 0;
let expenseRequest = (() => {
  try { return JSON.parse(sessionStorage.getItem("kassaExpenseRequest") || "null") || { id: null, fingerprint: "" }; }
  catch (e) { return { id: null, fingerprint: "" }; }
})();

function t(k) { return (I18N[state.lang] || I18N.ru)[k] || k; }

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
  toastTimer = setTimeout(() => el.classList.remove("show"), 2300);
}

function escapeHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtAmd(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  return n.toLocaleString("ru-RU") + " AMD";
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
    let message = data.detail || t("searchError");
    if (message === "Unauthorized") message = state.lang === "hy" ? "Բացեք հավելվածը Telegram բոտի կոճակից։" : "Откройте приложение через кнопку в Telegram-боте.";
    else if (state.lang === "hy") {
      if (message.includes("Нет доступа")) message = "Դուք մուտք չունեք այս մասնաճյուղ։";
      else if (message.includes("Сначала зарегистрируйте")) message = "Նախ գրանցվեք բոտում՝ /start հրամանով։";
      else message = t("requestError");
    }
    throw new Error(message);
  }
  return data;
}

function applyLang() {
  document.getElementById("pageTitle").textContent = t("title");
  localizeShell(state.lang, state.locCode);
  document.getElementById("erase").setAttribute("aria-label", t("erase"));
  document.getElementById("clearStudentBtn").setAttribute("aria-label", t("clear"));
  document.querySelectorAll(".key-open").forEach(btn => btn.setAttribute("aria-label", t("keypad")));
  document.getElementById("applyAmount").textContent = t("done");
  document.getElementById("tabPay").textContent = t("tabPay");
  document.getElementById("tabRc").textContent = t("tabRc");
  document.getElementById("tabCheck").textContent = t("tabCheck");
  document.getElementById("lblStudent").textContent = t("lblStudent");
  document.getElementById("studentQuery").placeholder = t("studentPh");
  document.getElementById("lblAmount").textContent = t("lblAmount");
  document.getElementById("lblMethod").textContent = t("lblMethod");
  document.getElementById("mCash").textContent = t("mCash");
  document.getElementById("mTerm").textContent = t("mTerm");
  document.getElementById("mCard").textContent = t("mCard");
  document.getElementById("lblTransferDate").textContent = t("lblTransferDate");
  document.getElementById("transferDateHint").textContent = t("transferDateHint");
  document.getElementById("lblTransferSource").textContent = t("lblTransferSource");
  document.getElementById("chipSrcOther").textContent = t("chipSrcOther");
  document.getElementById("transferSourceCustom").placeholder = t("srcCustomPh");
  document.getElementById("chipToday").textContent = t("chipToday");
  document.getElementById("chipYesterday").textContent = t("chipYesterday");
  document.getElementById("btnPayText").textContent = t("btnPay");
  document.getElementById("lblLastPay").textContent = t("lblLastPay");
  document.getElementById("btnUndoText").textContent = t("btnUndo");
  document.getElementById("lblRcAmount").textContent = t("lblRcAmount");
  document.getElementById("lblRcReason").textContent = t("lblRcReason");
  document.getElementById("rcReason").placeholder = t("rcReasonPh");
  document.getElementById("btnRcText").textContent = t("btnRc");
  document.getElementById("lblDdsCur").textContent = t("lblDdsCur");
  document.getElementById("btnLoadDds").textContent = t("btnLoadDds");
  document.getElementById("lblCheckAmount").textContent = t("lblCheckAmount");

  document.getElementById("btnCheckText").textContent = t("btnCheck");
}

function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll(".primary-btn").forEach(b => b.hidden = b.dataset.tab !== tab);
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.t === tab));
  document.querySelectorAll(".panel").forEach(p => p.classList.toggle("active", p.id === `panel-${tab}`));
}

function renderLastPayment() {
  const box = document.getElementById("lastPayBox");
  const info = document.getElementById("lastPayInfo");
  if (state.lastPayment && state.lastPayment.pay_id) {
    box.hidden = false;
    box.open = false;
    info.textContent = `${state.lastPayment.name} · ${fmtAmd(state.lastPayment.amount)}`;
  } else {
    box.hidden = true;
  }
}

function renderCandidates() {
  const box = document.getElementById("studentResults");
  const notice = document.getElementById("prefNotice");

  studentInput.closest(".inp-wrap").hidden = Boolean(state.selectedStudent);
  if (state.selectedStudent) {
    const c = state.selectedStudent;
    const tagCls = c.has_prefix ? "ok" : "warn";
    const tagTxt = c.has_prefix ? `✓ ${state.crmPrefix}` : `+ ${state.crmPrefix}`;
    box.innerHTML = `
      <button type="button" class="c-item sel" data-id="${c.id}" title="${t("clear")}">
        <div class="c-main">
          <div class="c-name">${escapeHtml(c.name)}</div>
          <div class="c-sub">ID: ${c.id}${c.phones ? " · " + escapeHtml(c.phones) : ""}</div>
        </div>
        <span class="c-tag ${tagCls}">${escapeHtml(tagTxt)}</span>
        {{close}}
      </button>`;
    if (!c.has_prefix) {
      notice.textContent = `⚠️ ${t("prefWarn")} «${state.crmPrefix} |»`;
      notice.classList.add("show");
    } else {
      notice.classList.remove("show");
    }
    return;
  }

  notice.classList.remove("show");
  if (!state.candidates.length) {
    box.innerHTML = "";
    return;
  }

  box.innerHTML = state.candidates.map(c => {
    const tagCls = c.has_prefix ? "ok" : "warn";
    const tagTxt = c.has_prefix ? `✓ ${state.crmPrefix}` : `+ ${state.crmPrefix}`;
    return `
      <button class="c-item" type="button" data-id="${c.id}">
        <div class="c-main">
          <div class="c-name">${escapeHtml(c.name)}</div>
          <div class="c-sub">ID: ${c.id}${c.phones ? " · " + escapeHtml(c.phones) : ""}</div>
        </div>
        <span class="c-tag ${tagCls}">${escapeHtml(tagTxt)}</span>
      </button>`;
  }).join("");
}

async function initKassa() {
  switchTab(state.tab);
  try {
    const qs = forcedLoc ? `?loc=${encodeURIComponent(forcedLoc)}` : "";
    const data = await apiFetch("/api/webapp/kassa/state" + qs);
    state.lang = data.lang || "ru";
    state.locCode = data.location_code || state.locCode;
    state.locName = data.location_name || state.locCode;
    state.crmPrefix = data.crm_prefix || "G.N";
    state.executorName = data.executor_name || "—";
    state.isRegistered = Boolean(data.is_registered);
    state.lastPayment = data.last_payment || null;

    applyLang();
    document.getElementById("locPill").textContent = state.locName;
    document.getElementById("execPill").textContent = state.executorName;
    document.querySelectorAll(".primary-btn").forEach(b => b.disabled = false);
    syncAmount(document.getElementById("payAmount"));
    renderLastPayment();
  } catch (e) {
    showBanner(state.tab + "Result", false, escapeHtml(e.message || t("requestError")));
  } finally {
    document.body.classList.remove("loading");
  }
}

// Tabs
document.getElementById("tabs").addEventListener("click", (e) => {
  const btn = e.target.closest(".tab");
  if (!btn) return;
  haptic("light");
  switchTab(btn.dataset.t);
});

// Live student search
let searchTimer = null;
const studentInput = document.getElementById("studentQuery");
const clearBtn = document.getElementById("clearStudentBtn");

studentInput.addEventListener("input", () => {
  const q = studentInput.value.trim();
  clearBtn.classList.toggle("show", q.length > 0);
  state.selectedStudent = null;
  state.candidates = [];
  renderCandidates();
  clearTimeout(searchTimer);
  const seq = ++searchSequence;
  if (q.length < 2) {
    state.candidates = [];
    document.getElementById("searchStatus").textContent = "";
    renderCandidates();
    return;
  }
  document.getElementById("searchStatus").textContent = t("searching");
  searchTimer = setTimeout(async () => {
    try {
      const data = await apiFetch(`/api/webapp/kassa/customers?q=${encodeURIComponent(q)}&loc=${encodeURIComponent(state.locCode)}`);
      if (seq !== searchSequence || q !== studentInput.value.trim()) return;
      state.candidates = data.customers || [];
      document.getElementById("searchStatus").textContent = state.candidates.length ? `(${state.candidates.length})` : t("noStudents");
      renderCandidates();
    } catch (e) {
      if (seq !== searchSequence) return;
      document.getElementById("searchStatus").textContent = t("searchError");
    }
  }, 320);
});

clearBtn.addEventListener("click", () => {
  haptic("light");
  studentInput.value = "";
  searchSequence += 1;
  clearBtn.classList.remove("show");
  state.selectedStudent = null;
  state.candidates = [];
  document.getElementById("searchStatus").textContent = "";
  renderCandidates();
  studentInput.focus();
});

document.getElementById("studentResults").addEventListener("click", (e) => {
  const item = e.target.closest(".c-item");
  if (!item) return;
  if (item.classList.contains("sel")) {
    clearBtn.click();
    return;
  }
  const id = Number(item.dataset.id);
  const found = state.candidates.find(x => x.id === id);
  if (found) {
    haptic("light");
    state.selectedStudent = found;
    document.getElementById("searchStatus").textContent = "";
    studentInput.blur();
    renderCandidates();
  }
});

// Amount chips
function wireChips(containerId, inputId) {
  const cont = document.getElementById(containerId);
  const inp = document.getElementById(inputId);
  cont.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    haptic("light");
    inp.value = chip.dataset.v;
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  inp.addEventListener("input", () => {
    cont.querySelectorAll(".chip").forEach(c => c.classList.toggle("active", c.dataset.v === inp.value));
  });
}
wireChips("payChips", "payAmount");
wireChips("rcChips", "rcAmount");

// The keypad stages edits locally. Closing it leaves the original field untouched.
const keypad = document.getElementById("keypad");
const padValue = document.getElementById("padValue");
let padInput, digits;
document.querySelectorAll("dialog .close").forEach(btn => {
  btn.onclick = () => btn.closest("dialog").close();
});
document.querySelectorAll(".key-open").forEach(btn => {
  btn.onclick = () => {
    padInput = document.getElementById(btn.dataset.input);
    digits = /^\d+$/.test(padInput.value) ? padInput.value : "";
    document.getElementById("padTitle").textContent = padInput.labels[0].textContent;
    padValue.textContent = fmtAmd(digits);
    keypad.showModal();
  };
});
keypad.querySelector(".pad").onclick = e => {
  const key = e.target.closest("button");
  if (!key) return;
  haptic("light");
  if (key.id === "erase") digits = digits.slice(0, -1);
  else if (digits.length + key.textContent.length <= 10) digits = (digits + key.textContent).replace(/^0+(?=\d)/,"");
  padValue.textContent = fmtAmd(digits);
};
document.getElementById("applyAmount").onclick = () => {
  padInput.value = digits;
  padInput.dispatchEvent(new Event("input", {bubbles: true}));
  keypad.close();
};

function syncAmount(input) {
  input.closest(".feature").classList.toggle("long", input.value.length > 6);
  const formatted = input.nextElementSibling;
  input.classList.toggle("has-value", !!input.value);
  formatted.textContent = input.value ? Number(input.value).toLocaleString("ru-RU", {maximumFractionDigits: 12}) : "";
  if (input.id !== "payAmount" || document.getElementById("submitPayBtn").disabled) return;
  const amount = Number(input.value);
  document.getElementById("btnPayText").textContent = amount > 0 && Number.isInteger(amount)
    ? `${t("btnPay")} · ${fmtAmd(amount)}` : t("btnPay");
}
document.querySelectorAll(".money input").forEach(input => {
  input.insertAdjacentHTML("afterend", '<span class="formatted" aria-hidden="true"></span>');
  input.addEventListener("input", () => syncAmount(input));
});

function reviewPayment(payload) {
  const dialog = document.getElementById("review");
  const method = t({n:"mCash","b.n":"mTerm",c:"mCard"}[payload.method]);
  document.getElementById("reviewTitle").textContent = t("review");
  const info = document.getElementById("reviewInfo");
  info.replaceChildren();
  const lines = [state.locName, `${state.selectedStudent.name} · ID ${payload.customer_id}`,
    fmtAmd(payload.amount), method, payload.payment_date, payload.transfer_source];
  if (payload.apply_prefix) lines.push(`${t("prefWarn")} «${state.crmPrefix} |»`);
  lines.forEach((text, i) => {
    if (!text) return;
    const row = document.createElement(i === 2 ? "strong" : i === 1 ? "b" : "span");
    row.textContent = text;
    info.append(row);
  });
  const confirm = document.getElementById("confirmPayment");
  confirm.textContent = t("btnPay");
  if (!dialog.showModal) return window.confirm([t("review"), ...lines].filter(Boolean).join("\n"));
  dialog.returnValue = "";
  confirm.onclick = () => dialog.close("pay");
  dialog.showModal();
  return new Promise(resolve => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "pay"), {once:true});
  });
}

// Date helpers for card transfer
function isoDateOffset(daysOffset = 0) {
  const d = new Date();
  d.setDate(d.getDate() + daysOffset);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function updateTransferDateVisibility() {
  const box = document.getElementById("transferDateBox");
  const inp = document.getElementById("transferDate");
  const isCard = state.method === "c";
  box.style.display = isCard ? "block" : "none";
  if (isCard && !inp.value) {
    inp.value = isoDateOffset(0);
    syncDateChips();
  }
}

function syncDateChips() {
  const val = document.getElementById("transferDate").value;
  const todayIso = isoDateOffset(0);
  const yestIso = isoDateOffset(-1);
  document.getElementById("chipToday").classList.toggle("active", val === todayIso);
  document.getElementById("chipYesterday").classList.toggle("active", val === yestIso);
}

document.getElementById("dateChips").addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  haptic("light");
  document.getElementById("transferDate").value = chip.dataset.d === "yesterday" ? isoDateOffset(-1) : isoDateOffset(0);
  syncDateChips();
});

document.getElementById("transferDate").addEventListener("input", syncDateChips);

// Transfer source chips
document.getElementById("sourceChips").addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  haptic("light");
  const val = chip.dataset.s;
  const customInp = document.getElementById("transferSourceCustom");
  document.querySelectorAll("#sourceChips .chip").forEach(c => c.classList.toggle("active", c === chip));
  if (val === "__custom__") {
    state.transferSourceCustom = true;
    state.transferSource = customInp.value.trim();
    customInp.style.display = "block";
    customInp.focus();
  } else {
    state.transferSourceCustom = false;
    state.transferSource = val;
    customInp.style.display = "none";
  }
});

document.getElementById("transferSourceCustom").addEventListener("input", (e) => {
  if (state.transferSourceCustom) {
    state.transferSource = e.target.value.trim();
  }
});

// Method selection
document.getElementById("methodGrid").addEventListener("click", (e) => {
  const btn = e.target.closest(".m-btn");
  if (!btn) return;
  haptic("light");
  state.method = btn.dataset.m;
  document.querySelectorAll(".m-btn").forEach(b => b.classList.toggle("sel", b === btn));
  updateTransferDateVisibility();
});

function showBanner(id, ok, html) {
  const el = document.getElementById(id);
  el.className = "status-banner show " + (ok ? "ok" : "err");
  el.innerHTML = html;
  el.scrollIntoView({block: "nearest"});
}

// Submit Payment
document.getElementById("submitPayBtn").addEventListener("click", async () => {
  if (!state.isRegistered) { haptic("error"); showToast(t("unregErr")); return; }
  if (!state.selectedStudent) { haptic("error"); showToast(t("selectStudentErr")); studentInput.focus(); return; }
  const amount = Number(document.getElementById("payAmount").value);
  if (!Number.isInteger(amount) || amount <= 0) { haptic("error"); showToast(t("enterAmountErr")); return; }

  const payload = {
    customer_id: state.selectedStudent.id,
    amount: amount,
    method: state.method,
    location: state.locCode,
    apply_prefix: !state.selectedStudent.has_prefix
  };
  if (state.method === "c") {
    const tDate = (document.getElementById("transferDate").value || "").trim();
    if (!tDate) { haptic("error"); showToast(t("enterDateErr")); return; }
    const tSrc = (state.transferSource || "").trim();
    if (tSrc.length < 2) {
      haptic("error");
      showToast(t("enterSourceErr"));
      if (state.transferSourceCustom) document.getElementById("transferSourceCustom").focus();
      return;
    }
    payload.payment_date = tDate;
    payload.transfer_source = tSrc;
  }

  if (!await reviewPayment(payload)) return;
  const btn = document.getElementById("submitPayBtn");
  btn.disabled = true;
  document.getElementById("btnPayText").textContent = t("paying");
  try {
    const data = await apiFetch("/api/webapp/kassa/pay", {
      method: "POST",
      body: JSON.stringify(payload)
    });
    haptic(data.sheet_ok ? "success" : "error");
    state.lastPayment = data.last_payment || null;
    renderLastPayment();
    const datePart = data.payment_date ? ` · 📅 ${escapeHtml(data.payment_date)}` : "";
    const srcPart = data.transfer_source ? ` · 🏦 ${escapeHtml(data.transfer_source)}` : "";
    const receipt = `<b>${escapeHtml(data.customer_name)}</b> · <b>${fmtAmd(amount)}</b> (${escapeHtml(data.method_label)}${datePart}${srcPart})`;
    showBanner("payResult", data.sheet_ok, receipt + (data.sheet_ok ? " · Alfa CRM ✓ · " + (state.lang === "hy" ? "ԴԴՍ" : "ДДС") + " ✓" : "<br>" + escapeHtml(t("sheetPartial"))));
    document.getElementById("payAmount").value = "";
    document.querySelectorAll("#payChips .chip").forEach(c => c.classList.remove("active"));
  } catch (e) {
    haptic("error");
    showBanner("payResult", false, `❌ ${escapeHtml(e.message)}`);
  } finally {
    btn.disabled = false;
    syncAmount(document.getElementById("payAmount"));
  }
});

// Undo last payment
document.getElementById("undoPayBtn").addEventListener("click", async () => {
  const paymentSummary = state.lastPayment ? `${state.lastPayment.name} · ${fmtAmd(state.lastPayment.amount)}\n\n` : "";
  const confirmText = paymentSummary + t("undoConfirm");
  let confirmed = false;
  if (tg?.isVersionAtLeast("6.2") && tg.showPopup) {
    confirmed = await new Promise(resolve => tg.showPopup({
      title: t("undoConfirmTitle"), message: confirmText,
      buttons: [{ id: "cancel", type: "cancel", text: t("undoCancel") }, { id: "undo", type: "destructive", text: t("undoOk") }]
    }, id => resolve(id === "undo")));
  } else {
    confirmed = window.confirm(confirmText);
  }
  if (!confirmed) return;
  const btn = document.getElementById("undoPayBtn");
  btn.disabled = true;
  document.getElementById("btnUndoText").textContent = t("undoing");
  try {
    const data = await apiFetch("/api/webapp/kassa/undo", { method: "POST", body: "{}" });
    haptic("success");
    state.lastPayment = null;
    renderLastPayment();
    showBanner("payResult", true, escapeHtml(data.message));
  } catch (e) {
    haptic("error");
    showBanner("payResult", false, `❌ ${escapeHtml(e.message)}`);
  } finally {
    btn.disabled = false;
    document.getElementById("btnUndoText").textContent = t("btnUndo");
  }
});

// Submit Expense (/rc)
document.getElementById("submitRcBtn").addEventListener("click", async () => {
  if (!state.isRegistered) { haptic("error"); showToast(t("unregErr")); return; }
  const amount = Number(document.getElementById("rcAmount").value);
  const reason = document.getElementById("rcReason").value.trim();
  if (!Number.isInteger(amount) || amount <= 0) { haptic("error"); showToast(t("enterAmountErr")); return; }
  if (!reason) { haptic("error"); showToast(t("enterReasonErr")); return; }

  const btn = document.getElementById("submitRcBtn");
  const fingerprint = `${amount}|${reason}|${state.locCode}`;
  if (expenseRequest.fingerprint !== fingerprint || !expenseRequest.id) {
    expenseRequest = { id: (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}_${Math.random().toString(36).slice(2)}`), fingerprint };
    sessionStorage.setItem("kassaExpenseRequest", JSON.stringify(expenseRequest));
  }
  btn.disabled = true;
  document.getElementById("btnRcText").textContent = t("savingRc");
  try {
    const data = await apiFetch("/api/webapp/kassa/expense", {
      method: "POST",
      body: JSON.stringify({ amount, reason, location: state.locCode, request_id: expenseRequest.id })
    });
    haptic("success");
    showBanner("rcResult", true, `<b>${fmtAmd(amount)}</b> — ${escapeHtml(reason)}`);
    document.getElementById("rcAmount").value = "";
    syncAmount(document.getElementById("rcAmount"));
    document.getElementById("rcReason").value = "";
    document.querySelectorAll("#rcChips .chip").forEach(c => c.classList.remove("active"));
    expenseRequest = { id: null, fingerprint: "" };
    sessionStorage.removeItem("kassaExpenseRequest");
  } catch (e) {
    haptic("error");
    showBanner("rcResult", false, `❌ ${escapeHtml(e.message)}`);
  } finally {
    btn.disabled = false;
    document.getElementById("btnRcText").textContent = t("btnRc");
  }
});

// Load live DDS balance
document.getElementById("loadDdsBtn").addEventListener("click", async () => {
  haptic("light");
  const el = document.getElementById("ddsVal");
  el.textContent = "...";
  try {
    const data = await apiFetch(`/api/webapp/kassa/dds?loc=${encodeURIComponent(state.locCode)}`);
    el.textContent = fmtAmd(data.dds_balance);
    document.getElementById("ddsUpdatedAt").textContent = `${t("ddsUpdated")}: ${new Date().toLocaleTimeString(state.lang === "hy" ? "hy-AM" : "ru-RU", { hour: "2-digit", minute: "2-digit" })}`;
  } catch (e) {
    el.textContent = t("errorShort");
    showToast(e.message);
  }
});

// Submit Check Kassa (/check)
document.getElementById("submitCheckBtn").addEventListener("click", async () => {
  if (!state.isRegistered) { haptic("error"); showToast(t("unregErr")); return; }
  const rawVal = document.getElementById("checkAmount").value.trim();
  const amount = Number(rawVal);
  if (rawVal === "" || !Number.isFinite(amount)) { haptic("error"); showToast(t("enterAmountErr")); return; }

  const btn = document.getElementById("submitCheckBtn");
  btn.disabled = true;
  document.getElementById("btnCheckText").textContent = t("checking");
  try {
    const data = await apiFetch("/api/webapp/kassa/check", {
      method: "POST",
      body: JSON.stringify({ amount, location: state.locCode })
    });
    document.getElementById("ddsVal").textContent = fmtAmd(data.dds_balance);
    document.getElementById("ddsUpdatedAt").textContent = `${t("ddsUpdated")}: ${new Date().toLocaleTimeString(state.lang === "hy" ? "hy-AM" : "ru-RU", { hour: "2-digit", minute: "2-digit" })}`;
    if (data.match) {
      haptic("success");
      showBanner("checkResult", true, `<b>${escapeHtml(t("checkMatch"))}</b><br>${t("ledger")}: <b>${fmtAmd(data.dds_balance)}</b> · ${t("actual")}: <b>${fmtAmd(data.actual_amount)}</b>`);
    } else {
      haptic("error");
      showBanner("checkResult", false, `❌ <b>${escapeHtml(t("checkDiff"))}: ${escapeHtml(data.diff_str)} AMD</b><br>${t("ledger")}: <b>${fmtAmd(data.dds_balance)}</b> · ${t("actual")}: <b>${fmtAmd(data.actual_amount)}</b>`);
    }
  } catch (e) {
    haptic("error");
    showBanner("checkResult", false, `❌ ${escapeHtml(e.message)}`);
  } finally {
    btn.disabled = false;
    document.getElementById("btnCheckText").textContent = t("btnCheck");
  }
});

applyLang();
initKassa();
</script>
</body>
</html>
""")
