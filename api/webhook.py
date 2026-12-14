from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from typing import Optional
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from transliterate import translit
import asyncpg
import os
import re
from io import BytesIO
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
import asyncio
import zoneinfo
import httpx
import html
from api.sheets import append_payment_to_sheet, get_last_h_value
from api.locations import LOCATIONS, get_location, resolve_alias, DEFAULT_LOCATION
from api.i18n import t
from api.tasks_widget import (
    is_tasks_widget_enabled,
    set_tasks_widget_enabled,
    render_tasks_card,
    send_card_message,
    edit_card_message,
    parse_task_input,
    normalize_priority,
    priority_badge,
    _env_widget_override,
)
from api.tasks_webapp import validate_telegram_init_data, TASKS_WEBAPP_HTML
from api.kassa_widget import (
    is_kassa_widget_enabled,
    set_kassa_widget_enabled,
    render_kassa_hub_card,
    render_payment_receipt_card,
    render_candidates_card,
    render_confirm_prefix_card,
    render_transfer_date_card,
    render_transfer_source_card,
    render_expense_card,
    render_kassa_check_card,
    _env_kassa_widget_override,
)
from api.kassa_webapp import KASSA_WEBAPP_HTML


API_TOKEN = os.getenv("BOT_TOKEN")
POSTGRES_URL = os.getenv("POSTGRES_URL")
GROUP_CHAT_ID = os.getenv("GROUP_CHAT_ID")
TOPIC_THREAD_ID = os.getenv("TOPIC_THREAD_ID")
PAYMENTS_TRANSFERS_TOPIC_ID = os.getenv("PAYMENTS_TRANSFERS_TOPIC_ID")
ALFACRM_CARD_ACCOUNT_ID = os.getenv("ALFACRM_CARD_ACCOUNT_ID")
ALFACRM_EMAIL = (os.getenv("ALFACRM_EMAIL") or "").strip()
ALFACRM_API_KEY = (os.getenv("ALFACRM_API_KEY") or "").strip()
ADMIN_ID = 1472817960
TASK_NOTIFY_USERS = [1472817960, 6062763343, 5636022981]
PUBLIC_BASE_URL = ""

def _get_public_base_url() -> Optional[str]:
    base = (os.getenv("WEBAPP_URL") or PUBLIC_BASE_URL or "").strip()
    if not base:
        vercel_host = (
            os.getenv("VERCEL_PROJECT_PRODUCTION_URL")
            or os.getenv("VERCEL_URL")
            or ""
        ).strip()
        if vercel_host:
            base = vercel_host if vercel_host.startswith("http") else f"https://{vercel_host}"
    if not base or not base.startswith("https://"):
        return None
    return base.rstrip("/")

def get_tasks_webapp_url(loc_code: str) -> Optional[str]:
    base = _get_public_base_url()
    if not base:
        return None
    return f"{base}/webapp/tasks?loc={loc_code}"

def get_kassa_webapp_url(loc_code: str, tab: str = "pay") -> Optional[str]:
    base = _get_public_base_url()
    if not base:
        return None
    return f"{base}/webapp/kassa?loc={loc_code}&tab={tab}"

bot = Bot(token=API_TOKEN) if API_TOKEN else None
dp = Dispatcher()
app = FastAPI()

PAYMENT_METHODS = {
    'n': 'Наличка',
    'b.n': 'На терминал',
    'c': 'Перевод на карту',
}

_PAYMENT_METHOD_ALIASES = {
    'n': 'n',
    'b.n': 'b.n',
    'c': 'c',
    'с': 'c',  # Russian Cyrillic 'с'
    'ց': 'c',  # Armenian 'ց'
}

TRANSFER_SOURCES = [
    "RocketLine",
    "Ameria Credit",
    "IDbank transfer",
    "AmeriaTransfer",
]


def normalize_payment_method(raw: str) -> str:
    """Normalize payment method marker (case-insensitive, supports c / с / ց)."""
    cleaned = (raw or "").strip().lower()
    return _PAYMENT_METHOD_ALIASES.get(cleaned, cleaned)


def parse_transfer_date(raw: str) -> Optional[str]:
    """Parse date from DD.MM, DD.MM.YYYY, DD/MM, DD/MM/YYYY, or YYYY-MM-DD into DD.MM.YYYY."""
    s = (raw or "").strip()
    if not s:
        return None
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    current_year = datetime.now(tz).year

    m_iso = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m_iso:
        year, month, day = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
    else:
        m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?", s)
        if not m:
            return None
        day, month = int(m.group(1)), int(m.group(2))
        year_raw = m.group(3)
        if year_raw is None:
            year = current_year
        elif len(year_raw) == 2:
            year = 2000 + int(year_raw)
        elif len(year_raw) == 4:
            year = int(year_raw)
        else:
            return None

    try:
        dt = datetime(year, month, day)
        return dt.strftime("%d.%m.%Y")
    except ValueError:
        return None


def _parse_topic_id(raw_val: Optional[str]) -> Optional[int]:
    if not raw_val:
        return None
    s = str(raw_val).strip()
    if not s or s.lower() == "none":
        return None
    try:
        return int(s)
    except ValueError:
        return None


def get_payment_topic_thread_id(method_raw: str) -> Optional[int]:
    """Return Telegram Forum topic thread_id for the payment method."""
    if normalize_payment_method(method_raw) == 'c':
        return _parse_topic_id(PAYMENTS_TRANSFERS_TOPIC_ID)
    return _parse_topic_id(TOPIC_THREAD_ID)


def get_card_pay_account_id(accounts: dict) -> Optional[int]:
    """Resolve AlfaCRM pay_account_id for card transfers ('c')."""
    if ALFACRM_CARD_ACCOUNT_ID and str(ALFACRM_CARD_ACCOUNT_ID).strip():
        try:
            return int(str(ALFACRM_CARD_ACCOUNT_ID).strip())
        except ValueError:
            print(f"Invalid ALFACRM_CARD_ACCOUNT_ID: {ALFACRM_CARD_ACCOUNT_ID}")
    if accounts and accounts.get("card"):
        return accounts.get("card")
    # Default from accounts.json: {"id": 2, "name": "На карту"}
    return 2


def format_payment_group_text(
    executor_name: str,
    customer_name: str,
    amount_int: int,
    payment_method: str,
    payment_date: Optional[str] = None,
    method_raw: str = "",
    transfer_source: str = "",
) -> str:
    text = f"Платеж обработал(а): {executor_name}\n{customer_name} | {amount_int} | {payment_method}"
    if normalize_payment_method(method_raw) == 'c':
        if payment_date:
            text += f"\nДата перевода: {payment_date}"
        if transfer_source and transfer_source.strip():
            text += f"\nОткуда: {transfer_source.strip()}"
    return text

db_initialized = False
BANNED_USERS = set()
EXECUTORS = {}
EXECUTOR_ROLES = {}
AUTHORIZED_EXECUTORS: set[int] = set()
KNOWN_USERS = set()
PENDING_PAYMENTS = {}
LAST_PAYMENTS = {}
PROCESSING_USERS: set[int] = set()
PROCESSED_UPDATES: set[int] = set()
RECENT_PAYMENTS: dict[str, dict] = {}
USER_SETTINGS: dict = {}  # user_id → {"location": "GN", "language": "hy"}

def safe_md(text) -> str:
    """Escapes Markdown special characters to prevent TelegramBadRequest parse errors."""
    if text is None:
        return ""
    return re.sub(r'([_*\[\]()~`>#+\-=|{}.!\\])', r'\\\1', str(text))

PROB_SCHEDULE = {
    0: ("Երկուշաբթի", "• 15:00 — Lego (6 աշակերտ) կամ Makeblock (3 աշակերտ)\n• 17:00 — Lego (2 աշակերտ)\n• 18:30 — Lego (3 աշակերտ)"),
    1: ("Երեքշաբթի", "• 15:00 — Lego (6 աշակերտ) կամ Makeblock (3 աշակերտ)\n• 16:00 — Lego (6 աշակերտ) կամ Makeblock (3 աշակերտ)\n• 18:00 — Lego (1 աշակերտ)"),
    2: ("Չորեքշաբթի", "• 15:00 — Lego կամ Makeblock (1 աշակերտ)\n• 17:30 — Lego (3 աշակերտ)\n• 18:30 — Lego (3 աշակերտ)"),
    3: ("Հինգշաբթի", "• 14:00 — Lego (5 աշակերտ, ռուսերեն)\n• 15:00 — Lego կամ Makeblock (3 աշակերտ)\n• 17:00 — Lego (3 աշակերտ)"),
    4: ("Ուրբաթ", "• 13:00 - 16:00 — Lego (6 աշակերտ) և Makeblock (3 աշակերտ)\n• 18:30 — Lego (6 աշակերտ) և Makeblock (3 աշակերտ)"),
    5: ("Շաբաթ", "• 17:30— Lego (6 աշակերտ)\n• 17:30 — Makeblock (3 աշակերտ)"),
    6: ("Կիրակի", "Այսօր փորձնական դասեր չկան։")
}

# Маппинг расписания пробных уроков по локации
PROB_SCHEDULES = {
    "GN": PROB_SCHEDULE,
    "K":  None,  # Расписание Комитас: добавить данные
    "S":  None,  # Расписание Саят-Нова: добавить данные
}

STRUCTURED_SCHEDULE = {
    0: [
        {"time": "15:00", "subject": "Lego", "capacity": 6},
        {"time": "15:00", "subject": "MakeBlock", "capacity": 3},
        {"time": "17:00", "subject": "Lego", "capacity": 2},
        {"time": "18:30", "subject": "Lego", "capacity": 3},
    ],
    1: [
        {"time": "15:00", "subject": "Lego", "capacity": 6},
        {"time": "15:00", "subject": "MakeBlock", "capacity": 3},
        {"time": "16:00", "subject": "Lego", "capacity": 6},
        {"time": "16:00", "subject": "MakeBlock", "capacity": 3},
        {"time": "18:00", "subject": "Lego", "capacity": 1},
    ],
    2: [
        {"time": "15:00", "subject": "Lego", "capacity": 1, "shared_capacity": True},
        {"time": "15:00", "subject": "MakeBlock", "capacity": 1, "shared_capacity": True},
        {"time": "17:30", "subject": "Lego", "capacity": 3},
        {"time": "18:30", "subject": "Lego", "capacity": 3},
    ],
    3: [
        {"time": "14:00", "subject": "Lego", "capacity": 5},
        {"time": "15:00", "subject": "Lego", "capacity": 3, "shared_capacity": True},
        {"time": "15:00", "subject": "MakeBlock", "capacity": 3, "shared_capacity": True},
        {"time": "17:00", "subject": "Lego", "capacity": 3},
    ],
    4: [
        {"time": "13:00-16:00", "subject": "Lego", "capacity": 6},
        {"time": "13:00-16:00", "subject": "MakeBlock", "capacity": 3},
        {"time": "18:30", "subject": "Lego", "capacity": 6},
        {"time": "18:30", "subject": "MakeBlock", "capacity": 3},
    ],
    5: [
        {"time": "17:30", "subject": "Lego", "capacity": 6},
        {"time": "17:30", "subject": "MakeBlock", "capacity": 3},
    ],
    6: []
}

_db_pool = None
_http_client = None

def get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=4.0, read=8.0),
            limits=httpx.Limits(max_keepalive_connections=5, keepalive_expiry=5.0),
            headers={"User-Agent": "Mozilla/5.0 (compatible; RobixBot/1.0)"}
        )
    return _http_client

async def get_db_pool():
    global _db_pool
    if not POSTGRES_URL:
        return None
    if _db_pool is None:
        try:
            _db_pool = await asyncpg.create_pool(POSTGRES_URL, ssl='require', min_size=1, max_size=4, command_timeout=5.0)
        except Exception as e:
            print(f"Failed to create db pool: {e}")
            return None
    return _db_pool

_alfacrm_token = None
_alfacrm_token_expires = 0

def invalidate_alfacrm_token():
    global _alfacrm_token, _alfacrm_token_expires
    _alfacrm_token = None
    _alfacrm_token_expires = 0

async def get_alfacrm_token(force_refresh: bool = False):
    global _alfacrm_token, _alfacrm_token_expires, _http_client
    now = datetime.now().timestamp()
    if not force_refresh and _alfacrm_token and now < _alfacrm_token_expires:
        return _alfacrm_token

    if not ALFACRM_EMAIL or not ALFACRM_API_KEY:
        print("ALFACRM AUTH ERROR: ALFACRM_EMAIL or ALFACRM_API_KEY is not configured in environment variables")
        return None

    for attempt in range(1, 3):
        try:
            client = get_http_client()
            resp = await client.post(
                "https://robixlab.s20.online/v2api/auth/login",
                json={"email": ALFACRM_EMAIL, "api_key": ALFACRM_API_KEY},
                headers={"Content-Type": "application/json"},
                timeout=httpx.Timeout(5.0, connect=2.5, read=4.0)
            )
            if resp.status_code != 200:
                print(f"ALFACRM AUTH ERROR: status {resp.status_code} - {resp.text}")
                return None

            data = resp.json()
            token = data.get("token")
            if not token:
                print(f"ALFACRM AUTH ERROR: Token missing in response: {data}")
                return None

            _alfacrm_token = token
            _alfacrm_token_expires = now + 7200 # 2 hours
            return _alfacrm_token
        except Exception as e:
            err_name = type(e).__name__
            print(f"ALFACRM AUTH EXCEPTION (attempt {attempt}/2): {err_name}: {repr(e)}")
            # Reset client to drop stale or broken connection pool (e.g. after serverless freeze/thaw)
            if _http_client is not None:
                try:
                    await _http_client.aclose()
                except Exception:
                    pass
                _http_client = None
            if attempt < 2:
                await asyncio.sleep(0.3)

    return None

def _parse_lessons(items, tz):
    now = datetime.now(tz)
    booked_slots = []
    for item in items:
        r_id = item.get("room_id")
        s_id = item.get("subject_id")
        t_id = item.get("lesson_type_id")
        
        # Types: Пробный [3], Пробные групп [9]
        if t_id not in [3, 9]:
            continue
            
        # Location Garegin Nzhdeh uses room 33 for Lego and room 34 for MakeBlock
        subject = None
        if s_id == 24 and r_id == 33:
            subject = "Lego"
        elif s_id == 23 and r_id == 34:
            subject = "MakeBlock"
            
        if not subject:
            continue
            
        details = item.get("details", [])
        participants = len(details)
        if participants == 0:
            continue
            
        date_str = item.get("date")
        time_from = item.get("time_from")
        
        # Parse exact lesson datetime
        lesson_dt = datetime.strptime(time_from, "%Y-%m-%d %H:%M:%S").replace(tzinfo=tz)
        if lesson_dt <= now:
            continue
            
        weekday = lesson_dt.weekday()
        time_only = time_from.split(" ")[1][:5]
        
        if weekday == 4 and "13:00" <= time_only <= "16:00":
            time_only = "13:00-16:00"
            
        booked_slots.append({
            "weekday": weekday,
            "time": time_only,
            "subject": subject,
            "participants": participants
        })
    return booked_slots

def normalize_homoglyphs(text: str) -> str:
    if not text: return text
    homoglyphs = {
        'А': 'A', 'а': 'a',
        'В': 'B', 'в': 'b', 
        'С': 'C', 'с': 'c',
        'Е': 'E', 'е': 'e',
        'Н': 'H', 'н': 'h',
        'К': 'K', 'к': 'k',
        'М': 'M', 'м': 'm',
        'О': 'O', 'о': 'o',
        'Р': 'P', 'р': 'p',
        'Т': 'T', 'т': 't',
        'Х': 'X', 'х': 'x',
        'У': 'Y', 'у': 'y'
    }
    res = []
    for ch in text:
        res.append(homoglyphs.get(ch, ch))
    return "".join(res)

def fix_layout(text: str) -> str:
    en_to_ru = str.maketrans(
        "qwertyuiop[]asdfghjkl;'zxcvbnm,./QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>?",
        "йцукенгшщзхъфывапролджэячсмитьбю.ЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ,"
    )
    return text.translate(en_to_ru)

def check_crm_prefix(name: str, prefix: str) -> bool:
    if not name or not prefix: return False
    n = normalize_homoglyphs(name.upper())
    p = normalize_homoglyphs(prefix.upper())
    import re
    pattern = r"^" + re.escape(p) + r"\.?\s*\|"
    return bool(re.match(pattern, n))
async def get_alfacrm_customers_by_name(name: str):
    """Search CRM customers by name and return a list of matches."""
    token = await get_alfacrm_token()
    if not token: return []
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    clean_name = name.strip()
    rus_name = transliterate_name(clean_name)
    fixed_layout_name = fix_layout(clean_name)
    fixed_layout_rus = transliterate_name(fixed_layout_name)
    
    primary_names = []
    for n in [clean_name, rus_name]:
        if n and n.lower() not in [x.lower() for x in primary_names]:
            primary_names.append(n)
            
    fallback_names = []
    for n in [fixed_layout_name, fixed_layout_rus]:
        if n and n.lower() not in [x.lower() for x in primary_names + fallback_names]:
            fallback_names.append(n)
        
    client = get_http_client()
    found_customers = []
    seen_ids = set()
    
    async def _query_name(search_n: str):
        try:
            response = await client.post(
                "https://robixlab.s20.online/v2api/1/customer/index",
                headers=headers,
                json={"name": search_n, "is_study": [0, 1, 2]},
                timeout=5.0
            )
            if response.status_code == 200:
                return response.json().get("items", [])
        except Exception as e:
            print(f"Error searching customer '{search_n}': {e}")
        return []

    if primary_names:
        results = await asyncio.gather(*(_query_name(n) for n in primary_names))
        for items in results:
            for item in items:
                if item.get("id") not in seen_ids:
                    found_customers.append(item)
                    seen_ids.add(item.get("id"))
                    
    if found_customers:
        return found_customers

    if fallback_names:
        results = await asyncio.gather(*(_query_name(n) for n in fallback_names))
        for items in results:
            for item in items:
                if item.get("id") not in seen_ids:
                    found_customers.append(item)
                    seen_ids.add(item.get("id"))
            
    if found_customers:
        return found_customers
            
    words = [w for w in clean_name.split() if len(w) >= 2]
    rus_words = [w for w in rus_name.split() if len(w) >= 2]
    all_words = list(dict.fromkeys(words + rus_words))
    
    if len(all_words) > 1:
        word_results = await asyncio.gather(*(_query_name(word) for word in all_words))
        for word, items in zip(all_words, word_results):
            other_words = [w.lower() for w in all_words if w.lower() != word.lower()]
            for item in items:
                item_name = item.get("name", "").lower()
                match = any(ow in item_name for ow in other_words) or len(items) == 1
                if match and item.get("id") not in seen_ids:
                    found_customers.append(item)
                    seen_ids.add(item.get("id"))
            
    return found_customers

async def get_alfacrm_customer_by_id(customer_id: int):
    token = await get_alfacrm_token()
    if not token: return None
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    payloads = [
        {"id": customer_id, "is_study": [0, 1, 2]},
        {"id": customer_id, "is_study": 0},
        {"id": customer_id, "is_study": 1}
    ]
    
    client = get_http_client()
    for payload in payloads:
        try:
            response = await client.post(
                "https://robixlab.s20.online/v2api/1/customer/index",
                headers=headers,
                json=payload,
                timeout=5.0
            )
            if response.status_code == 200:
                items = response.json().get("items", [])
                if items:
                    return items[0]
        except Exception as e:
            print(f"Error fetching customer by ID: {e}")
            
    return None

async def get_alfacrm_customer_by_phone(phone_raw: str, crm_prefix: str = None):
    """Search CRM customer by phone. If crm_prefix given, filters to that location only."""
    token = await get_alfacrm_token()
    if not token: return None
    
    # Extract only digits and get the core 8 digits for Armenian numbers
    digits = re.sub(r'\D', '', phone_raw)
    if len(digits) >= 8:
        base_phone = digits[-8:]
    else:
        base_phone = digits

    client = get_http_client()
    headers = {"X-ALFACRM-TOKEN": token, "Accept": "application/json", "Content-Type": "application/json"}
    
    try:
        response = await client.post(
            "https://robixlab.s20.online/v2api/1/customer/index",
            headers=headers,
            json={"phone": base_phone, "is_study": [0, 1]},
            timeout=5.0
        )
        if response.status_code == 200:
            items = response.json().get("items", [])
            if items:
                if crm_prefix:
                    filtered = [i for i in items
                                if check_crm_prefix(i.get("name", ""), crm_prefix)]
                    return filtered[0] if filtered else None
                return items[0]
    except Exception as e:
        print(f"Error fetching customer by phone: {e}")
        
    return None

async def get_alfacrm_lesson(date_str: str, time_str: str, subject_id: int,
                              lesson_type_id: int = 9, room_ids: list = None):
    """Search CRM lesson by date/time/subject. If room_ids given, filters to those rooms (location-specific)."""
    token = await get_alfacrm_token()
    if not token: return None
    
    headers = {"X-ALFACRM-TOKEN": token, "Accept": "application/json", "Content-Type": "application/json"}
    
    d_parts = date_str.split('.')
    if len(d_parts) == 2:
        year = datetime.now().year
        day, month = d_parts[0], d_parts[1]
    elif len(d_parts) == 3:
        day, month, year = d_parts[0], d_parts[1], d_parts[2]
    else:
        return None
        
    date_iso = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
    
    if len(time_str) == 2:
        time_prefix = f"{time_str}:00"
    elif len(time_str) == 5:
        time_prefix = time_str
    else:
        return None

    client = get_http_client()
    payload = {
        "date_from": date_iso,
        "date_to": date_iso,
        "status": 1,
        "lesson_type_id": lesson_type_id
    }
    
    try:
        resp = await client.post(
            "https://robixlab.s20.online/v2api/1/lesson/index",
            headers=headers,
            json=payload,
            timeout=5.0
        )
        if resp.status_code == 200:
            items = resp.json().get("items", [])
            valid_rooms = [rid for rid in (room_ids or []) if rid is not None]
            for lesson in items:
                if lesson.get("subject_id") != subject_id:
                    continue
                if valid_rooms and lesson.get("room_id") not in valid_rooms:
                    continue  # Фильтр по локации
                l_time = lesson.get("time_from", "")
                if l_time.startswith(f"{date_iso} {time_prefix}"):
                    return lesson
    except Exception as e:
        print(f"Error fetching lesson: {e}")
        
    return None


async def create_alfacrm_individual_lesson(date_str: str, time_str: str, subject_id: int, room_id: int, customer_id: int):
    token = await get_alfacrm_token()
    if not token: return False, "Token error"
    
    parts = date_str.split('.')
    if len(parts) == 2:
        year = datetime.now().year
        day, month = parts[0], parts[1]
    elif len(parts) == 3:
        day, month, year = parts[0], parts[1], parts[2]
    else:
        return False, "Invalid date"
        
    date_iso = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
    date_api = f"{day.zfill(2)}.{month.zfill(2)}.{year}"
    
    if len(time_str) == 2:
        time_prefix = f"{time_str}:00"
    elif len(time_str) == 5:
        time_prefix = time_str
    else:
        return False, "Invalid time"
        
    payload = {
        "lesson_type_id": 3, # Individual Trial
        "lesson_date": date_api,
        "time_from": time_prefix,
        "duration": 50,
        "subject_id": subject_id,
        "room_id": room_id,
        "customer_ids": [customer_id],
        "status": 1 # Planned
    }
    
    headers = {"X-ALFACRM-TOKEN": token, "Accept": "application/json", "Content-Type": "application/json"}
    client = get_http_client()
    
    try:
        resp = await client.post(
            "https://robixlab.s20.online/v2api/1/lesson/create",
            headers=headers,
            json=payload,
            timeout=10.0
        )
        try:
            data = resp.json()
        except:
            data = {}
            
        if resp.status_code == 200:
            if data.get("success"):
                return True, "created"
            else:
                return False, str(data.get("errors", data))
        else:
            return False, f"HTTP {resp.status_code}: {str(data.get('errors', data))}"
    except Exception as e:
        return False, str(e)

async def add_customer_to_lesson(lesson_id: int, lesson_obj: dict, customer_id: int):
    token = await get_alfacrm_token()
    if not token: return False, "Token error"
    
    customer_ids = lesson_obj.get("customer_ids", [])
    if customer_id in customer_ids:
        return True, "already_added"
        
    new_customer_ids = list(customer_ids)
    new_customer_ids.append(customer_id)
    
    headers = {"X-ALFACRM-TOKEN": token, "Accept": "application/json", "Content-Type": "application/json"}
    client = get_http_client()
    
    try:
        resp = await client.post(
            f"https://robixlab.s20.online/v2api/1/lesson/update?id={lesson_id}",
            headers=headers,
            json={"customer_ids": new_customer_ids},
            timeout=10.0
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("success"):
                return True, "added"
            else:
                return False, str(data.get("errors", data))
        return False, f"HTTP {resp.status_code}"
    except Exception as e:
        return False, str(e)
async def check_customer_rooms(customer_id: int, valid_rooms: list = None) -> bool:
    token = await get_alfacrm_token()
    if not token: return False
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    client = get_http_client()
    payload = {"customer_id": customer_id}
    try:
        response = await client.post(
            "https://robixlab.s20.online/v2api/1/lesson/index",
            headers=headers,
            json=payload,
            timeout=5.0
        )
        if response.status_code == 200:
            items = response.json().get("items", [])
            valid_r = valid_rooms if valid_rooms is not None else [33, 34]
            for lesson in items:
                if lesson.get("room_id") in valid_r:
                    return True
    except Exception as e:
        print(f"Error checking rooms: {e}")
    return False

async def get_all_alfacrm_groups():
    token = await get_alfacrm_token()
    if not token: return []
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    client = get_http_client()
    try:
        resp = await client.post(
            "https://robixlab.s20.online/v2api/1/group/index",
            headers=headers,
            json={"page": 0, "per-page": 100},
            timeout=5.0
        )
        if resp.status_code == 200:
            return resp.json().get("items", [])
    except Exception as e:
        print(f"Error fetching all groups: {e}")
    return []

def find_group_in_list(group_query: str, all_groups: list):
    clean = group_query.strip().lower()
    if not clean: return None
    
    for g in all_groups:
        g_name = g.get("name", "").strip().lower()
        if clean == g_name:
            return g
            
    for g in all_groups:
        g_name = g.get("name", "").strip().lower()
        if clean in g_name:
            return g
            
    q_words = clean.split()
    for g in all_groups:
        g_name = g.get("name", "").strip().lower()
        if all(w in g_name for w in q_words):
            return g
            
    return None

async def get_alfacrm_group_by_name(group_name: str):
    all_groups = await get_all_alfacrm_groups()
    return find_group_in_list(group_name, all_groups)

async def add_customer_to_alfacrm_group(group_id: int, customer_id: int, group_obj: dict = None):
    token = await get_alfacrm_token()
    if not token: return False, "Token error"
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    client = get_http_client()
    payload = {
        "customer_id": customer_id
    }
    
    try:
        update_resp = await client.post(
            f"https://robixlab.s20.online/v2api/1/cgi/create?group_id={group_id}",
            headers=headers,
            json=payload,
            timeout=10.0
        )
        if update_resp.status_code == 200:
            res_data = update_resp.json()
            if res_data.get("success"):
                return True, "added"
            else:
                errors = res_data.get("errors", {})
                group_errors = errors.get("group_id", [])
                if group_errors and "уже состоит" in group_errors[0]:
                    return True, "already_in_group"
                return False, str(errors or res_data)
        else:
            return False, f"HTTP {update_resp.status_code}: {update_resp.text}"
    except Exception as e:
        return False, str(e)
        
    return False, "Unknown error"

async def create_alfacrm_payment(customer_id: int, amount: int, method_raw: str,
                                  payer_name: str, location_config: dict = None,
                                  document_date: Optional[str] = None):
    """Create payment in CRM. Uses location_config for account IDs and location_id."""
    token = await get_alfacrm_token()
    if not token: return False, "Անհնար է ստանալ AlfaCRM թոքեն (Token error)"
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    # Resolve location config (fall back to GN defaults if not provided)
    loc = location_config or get_location(DEFAULT_LOCATION)
    accounts = loc.get("accounts", {})
    if not accounts:
        return False, f"Դրամարկղները նշված չեն այս մասնաճյուղի համար ({loc.get('name', 'GN')})"
    
    # Account Mapping by method
    method = normalize_payment_method(method_raw)
    if method == 'n':
        pay_account_id = accounts.get("cash")
    elif method == 'b.n':
        pay_account_id = accounts.get("terminal")
    elif method == 'c':
        pay_account_id = get_card_pay_account_id(accounts)
    else:
        pay_account_id = None
        
    if not pay_account_id:
        return False, f"Դրամարկղը ({method}) չի գտնվել համակարգում այս մասնաճյուղի համար"
        
    # Item Mapping
    if amount == 2000:
        income_item_id = 3 # Пробный урок
    else:
        income_item_id = 1 # Курсы
        
    if amount <= 0:
        return False, f"Գումարը պետք է լինի 0-ից մեծ: Նշված է՝ {amount}"
        
    effective_date = document_date or datetime.now(zoneinfo.ZoneInfo('Asia/Yerevan')).strftime("%d.%m.%Y")
    
    payload = {
        "customer_id": customer_id,
        "document_date": effective_date,
        "pay_account_id": pay_account_id,
        "pay_item_id": income_item_id,
        "pay_type_id": 1,
        "branch_id": loc["branch_id"],       # Всегда 1 (один CRM-филиал)
        "location_id": loc["location_id"],   # Различается по локации
        "payer_name": payer_name,
        "income": amount
    }
    
    client = get_http_client()
    try:
        response = await client.post(
            "https://robixlab.s20.online/v2api/1/pay/create",
            headers=headers,
            json=payload,
            timeout=10.0
        )
        if response.status_code == 200:
            data = response.json()
            pay_id = data.get("model", {}).get("id", "")
            return True, str(pay_id)
        else:
            error_msg = f"HTTP {response.status_code}"
            try:
                data = response.json()
                if "message" in data:
                    error_msg = data["message"]
                elif "errors" in data:
                    error_msg = str(data["errors"])
                elif "error" in data:
                    error_msg = str(data["error"])
            except Exception:
                error_msg = response.text[:200]
            print(f"Alfa CRM Pay Error: {response.status_code} - {response.text}")
            return False, f"CRM API Error: {error_msg}"
    except httpx.TimeoutException:
        print("Error creating payment: Timeout")
        return False, "CRM-ը չի պատասխանում (Timeout)"
    except Exception as e:
        print(f"Error creating payment: {e}")
        return False, f"Network/Internal Error: {str(e)}"

async def delete_alfacrm_payment(pay_id: str) -> tuple[bool, str]:
    token = await get_alfacrm_token()
    if not token: return False, "Token error"
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    async with httpx.AsyncClient() as client:
        try:
            # Сначала пробуем /pay/delete
            response = await client.post(
                "https://robixlab.s20.online/v2api/1/pay/delete",
                headers=headers,
                json={"id": int(pay_id)},
                timeout=10.0
            )
            if response.status_code == 200:
                return True, ""
            
            # Если 404, пробуем обновить примечание (note), чтобы админы видели в CRM
            update_payload = {
                "id": int(pay_id),
                "note": "❌ ОТМЕНЕН ЧЕРЕЗ БОТА (УДАЛИТЕ ВРУЧНУЮ)"
            }
            res_update = await client.post(
                f"https://robixlab.s20.online/v2api/1/pay/update?id={pay_id}",
                headers=headers,
                json=update_payload,
                timeout=10.0
            )
            
            # В любом случае возвращаем False, чтобы бот предупредил пользователя,
            # что из CRM платеж не удален, а только помечен.
            return False, "Alfa CRM API не поддерживает удаление платежа. В CRM добавлена пометка (❌), удалите платеж вручную!"
        except Exception as e:
            return False, str(e)

async def _fetch_status(client, headers, date_from, date_to, status_val):
    items = []
    page = 0
    while True:
        payload = {"date_from": date_from, "date_to": date_to, "page": page, "status": status_val, "per-page": 100}
        resp = await client.post(
            "https://robixlab.s20.online/v2api/1/lesson/index",
            headers=headers,
            json=payload
        )
        if resp.status_code != 200:
            break
        data = resp.json()
        batch = data.get("items", [])
        if not batch:
            break
        items.extend(batch)
        if len(batch) < 20 or page >= 15:
            break
        page += 1
    return items

async def fetch_probation_lessons():
    token = await get_alfacrm_token()
    if not token:
        return None
        
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    now = datetime.now(tz)
    
    monday = now - timedelta(days=now.weekday())
    sunday = monday + timedelta(days=6)
    
    date_from = monday.strftime("%Y-%m-%d")
    date_to = sunday.strftime("%Y-%m-%d")
    
    headers = {"X-ALFACRM-TOKEN": token, "Content-Type": "application/json"}
    
    async with httpx.AsyncClient() as client:
        # Fetch only status=1 (Planned) to save time, as conducted (status=2) are in the past
        all_items = await _fetch_status(client, headers, date_from, date_to, 1)
        
    return _parse_lessons(all_items, tz)

async def ensure_db():
    global db_initialized, BANNED_USERS, AUTHORIZED_EXECUTORS
    if db_initialized or not POSTGRES_URL:
        return
    pool = await get_db_pool()
    if not pool: return
    try:
        async with pool.acquire() as conn:
            await conn.execute('''CREATE TABLE IF NOT EXISTS tasks
                         (id SERIAL PRIMARY KEY, description TEXT, location TEXT NOT NULL DEFAULT 'GN')''')
            # Безопасная миграция: добавляем поле location и priority в уже существующую таблицу
            try:
                await conn.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS location TEXT NOT NULL DEFAULT 'GN'")
            except Exception:
                pass
            try:
                await conn.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS priority TEXT NOT NULL DEFAULT 'N'")
            except Exception:
                pass
            await conn.execute('''CREATE TABLE IF NOT EXISTS lego_groups
                         (id SERIAL PRIMARY KEY, name TEXT UNIQUE)''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS lego_themes
                         (id SERIAL PRIMARY KEY, group_id INTEGER REFERENCES lego_groups(id) ON DELETE CASCADE, name TEXT)''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS banned_users
                         (user_id BIGINT PRIMARY KEY)''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS executors
                         (user_id BIGINT PRIMARY KEY, name TEXT)''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS authorized_executors
                         (user_id BIGINT PRIMARY KEY, granted_by BIGINT NOT NULL, granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW())''')
            try:
                await conn.execute("ALTER TABLE executors ADD COLUMN IF NOT EXISTS role TEXT DEFAULT 'manager'")
            except Exception as e:
                pass
            await conn.execute('''CREATE TABLE IF NOT EXISTS all_users
                         (user_id BIGINT PRIMARY KEY, username TEXT, full_name TEXT)''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS user_settings (
                         user_id         BIGINT PRIMARY KEY,
                         active_location TEXT   NOT NULL DEFAULT 'GN',
                         language        TEXT   NOT NULL DEFAULT 'hy')''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS user_allowed_locations (
                         user_id BIGINT NOT NULL,
                         location_code TEXT NOT NULL,
                         PRIMARY KEY (user_id, location_code))''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS completed_tasks (
                         task_id INTEGER PRIMARY KEY,
                         description TEXT NOT NULL,
                         priority TEXT NOT NULL DEFAULT 'N',
                         location TEXT NOT NULL,
                         completed_by BIGINT,
                         completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW())''')
            await conn.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()")
            await conn.execute('''CREATE TABLE IF NOT EXISTS recent_payments (
                         dedup_key     TEXT PRIMARY KEY,
                         customer_id   BIGINT,
                         amount        INTEGER,
                         method        TEXT,
                         status        TEXT,
                         pay_id        TEXT,
                         sheet_row     INTEGER,
                         tab_name      TEXT,
                         response_text TEXT,
                         created_at    DOUBLE PRECISION)''')
            for col, typ in (("owner_id", "BIGINT"), ("location_code", "TEXT"), ("executor_name", "TEXT"), ("customer_name", "TEXT"), ("method_label", "TEXT"), ("undone_at", "TIMESTAMPTZ")):
                await conn.execute(f"ALTER TABLE recent_payments ADD COLUMN IF NOT EXISTS {col} {typ}")
            await conn.execute("ALTER TABLE recent_payments ADD COLUMN IF NOT EXISTS crm_undone BOOLEAN NOT NULL DEFAULT FALSE")
            await conn.execute("ALTER TABLE recent_payments ADD COLUMN IF NOT EXISTS sheet_undone BOOLEAN NOT NULL DEFAULT FALSE")
            await conn.execute("ALTER TABLE recent_payments ADD COLUMN IF NOT EXISTS undo_started_at TIMESTAMPTZ")
            await conn.execute('''CREATE TABLE IF NOT EXISTS kassa_expense_requests (
                         request_id TEXT PRIMARY KEY,
                         user_id BIGINT NOT NULL,
                         location_code TEXT NOT NULL,
                         amount INTEGER NOT NULL,
                         reason TEXT NOT NULL,
                         state TEXT NOT NULL DEFAULT 'processing',
                         result JSONB,
                         created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS bot_settings (
                         key   TEXT PRIMARY KEY,
                         value TEXT NOT NULL)''')
            # Backfill existing accounts once. Running this on every startup would
            # silently restore access after an administrator revokes it.
            access_migrated = await conn.fetchval("SELECT value FROM bot_settings WHERE key='branch_access_backfill_v1'")
            if not access_migrated:
                await conn.execute('''INSERT INTO user_allowed_locations(user_id, location_code)
                             SELECT user_id, active_location FROM user_settings
                             ON CONFLICT DO NOTHING''')
                await conn.execute("INSERT INTO authorized_executors(user_id, granted_by) SELECT user_id, $1 FROM executors ON CONFLICT DO NOTHING", ADMIN_ID)
                await conn.execute('''INSERT INTO user_allowed_locations(user_id, location_code)
                             SELECT e.user_id, 'GN' FROM executors e
                             WHERE NOT EXISTS (SELECT 1 FROM user_allowed_locations a WHERE a.user_id=e.user_id)
                             ON CONFLICT DO NOTHING''')
                await conn.execute("INSERT INTO bot_settings(key,value) VALUES('branch_access_backfill_v1','done') ON CONFLICT(key) DO NOTHING")
            await conn.execute("INSERT INTO authorized_executors(user_id, granted_by) VALUES($1,$1) ON CONFLICT DO NOTHING", ADMIN_ID)
                         
            rows = await conn.fetch("SELECT user_id FROM banned_users")
            BANNED_USERS = {row['user_id'] for row in rows}
            
            exec_rows = await conn.fetch("SELECT user_id, name, role FROM executors")
            for row in exec_rows:
                EXECUTORS[row['user_id']] = row['name']
                EXECUTOR_ROLES[row['user_id']] = row['role'] or 'manager'
            authorized_rows = await conn.fetch("SELECT user_id FROM authorized_executors")
            AUTHORIZED_EXECUTORS = {row["user_id"] for row in authorized_rows}
                
            known_rows = await conn.fetch("SELECT user_id FROM all_users")
            for row in known_rows:
                KNOWN_USERS.add(row['user_id'])
            
            db_initialized = True
    except Exception as e:
        print(f"ensure_db error: {e}")
    # Загружаем настройки пользователей в кэш (разрешено после ensure_db, так как функция определяется ниже)
    await load_user_settings()

async def add_task(description: str, location: str = 'GN', priority: str = 'N') -> Optional[int]:
    pool = await get_db_pool()
    prio = normalize_priority(priority)
    if pool:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO tasks (description, location, priority) VALUES ($1, $2, $3) RETURNING id",
                description,
                location,
                prio,
            )
            return row['id'] if row else None
    return None

async def get_tasks(location: str = 'GN'):
    pool = await get_db_pool()
    if not pool: return []
    async with pool.acquire() as conn:
        return await conn.fetch(
            """
            SELECT id, description, COALESCE(priority, 'N') AS priority
            FROM tasks
            WHERE location = $1
            ORDER BY CASE COALESCE(priority, 'N') WHEN 'C' THEN 0 WHEN 'H' THEN 1 ELSE 2 END, id
            """,
            location,
        )

async def update_task_priority(task_id: int, priority: str, location: str = None) -> bool:
    pool = await get_db_pool()
    if not pool:
        return False
    prio = normalize_priority(priority)
    async with pool.acquire() as conn:
        if location:
            res = await conn.execute("UPDATE tasks SET priority = $1 WHERE id = $2 AND location = $3", prio, task_id, location)
        else:
            res = await conn.execute("UPDATE tasks SET priority = $1 WHERE id = $2", prio, task_id)
        return res.endswith(" 1")

async def delete_task(task_id: int, location: str = None, completed_by: int = None):
    pool = await get_db_pool()
    if not pool: return None
    async with pool.acquire() as conn:
        async with conn.transaction():
            if location:
                row = await conn.fetchrow("SELECT id, description, COALESCE(priority, 'N') AS priority, location FROM tasks WHERE id = $1 AND location = $2 FOR UPDATE", task_id, location)
            else:
                row = await conn.fetchrow("SELECT id, description, COALESCE(priority, 'N') AS priority, location FROM tasks WHERE id = $1 FOR UPDATE", task_id)
            if not row:
                return None
            await conn.execute("INSERT INTO completed_tasks(task_id, description, priority, location, completed_by) VALUES($1,$2,$3,$4,$5) ON CONFLICT(task_id) DO UPDATE SET description=EXCLUDED.description, priority=EXCLUDED.priority, location=EXCLUDED.location, completed_by=EXCLUDED.completed_by, completed_at=NOW()", row['id'], row['description'], row['priority'], row['location'], completed_by)
            if location:
                await conn.execute("DELETE FROM tasks WHERE id = $1 AND location = $2", task_id, location)
            else:
                await conn.execute("DELETE FROM tasks WHERE id = $1", task_id)
            return row['description']

# ─────────────────────── User Settings ───────────────────────

async def load_user_settings() -> None:
    """Load all user settings (location + language) from DB into USER_SETTINGS cache."""
    pool = await get_db_pool()
    if not pool:
        return
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT user_id, active_location, language FROM user_settings")
            for row in rows:
                USER_SETTINGS[row['user_id']] = {
                    "location": row['active_location'],
                    "language": row['language'],
                }
    except Exception as e:
        print(f"load_user_settings error: {e}")

async def get_user_location(user_id: int) -> dict:
    """Returns the active location config dict for a user. Defaults to GN."""
    code = USER_SETTINGS.get(user_id, {}).get("location", DEFAULT_LOCATION)
    return get_location(code) or get_location(DEFAULT_LOCATION)

async def get_allowed_locations(user_id: int) -> set[str]:
    if user_id == ADMIN_ID:
        return set(LOCATIONS)
    pool = await get_db_pool()
    if pool:
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT location_code FROM user_allowed_locations WHERE user_id=$1", user_id)
        return {r["location_code"] for r in rows}
    return set()

async def allow_user_location(user_id: int, code: str, allowed: bool = True) -> None:
    pool = await get_db_pool()
    if not pool:
        raise RuntimeError("Database is unavailable")
    async with pool.acquire() as conn:
        if allowed:
            await conn.execute("INSERT INTO user_allowed_locations(user_id, location_code) VALUES($1,$2) ON CONFLICT DO NOTHING", user_id, code)
        else:
            await conn.execute("DELETE FROM user_allowed_locations WHERE user_id=$1 AND location_code=$2", user_id, code)

async def user_can_access_location(user_id: int, code: Optional[str] = None) -> bool:
    allowed = await get_allowed_locations(user_id)
    target = code or (await get_user_location(user_id))["code"]
    return target in allowed

async def set_user_location(user_id: int, code: str) -> None:
    """Persist active location for user in DB and cache."""
    current = USER_SETTINGS.get(user_id, {})
    USER_SETTINGS[user_id] = {"location": code, "language": current.get("language", "hy")}
    pool = await get_db_pool()
    if pool:
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO user_settings (user_id, active_location, language)
                       VALUES ($1, $2, 'hy')
                       ON CONFLICT (user_id) DO UPDATE SET active_location = $2""",
                    user_id, code
                )
        except Exception as e:
            print(f"set_user_location error: {e}")

async def get_user_language(user_id: int) -> str:
    """Returns the language preference for a user ('hy' or 'ru'). Defaults to 'hy'."""
    return USER_SETTINGS.get(user_id, {}).get("language", "hy")

async def set_user_language(user_id: int, lang: str) -> None:
    """Persist language preference for user in DB and cache."""
    current = USER_SETTINGS.get(user_id, {})
    USER_SETTINGS[user_id] = {"location": current.get("location", DEFAULT_LOCATION), "language": lang}
    pool = await get_db_pool()
    if pool:
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO user_settings (user_id, active_location, language)
                       VALUES ($1, 'GN', $2)
                       ON CONFLICT (user_id) DO UPDATE SET language = $2""",
                    user_id, lang
                )
        except Exception as e:
            print(f"set_user_language error: {e}")


def transliterate_name(text: str) -> str:
    if re.search(r'[а-яА-ЯеЁ]', text):
        return text

    text = text.replace('kh', 'х').replace('Kh', 'Х')
    text = text.replace('gh', 'г').replace('Gh', 'Г')
    text = text.replace('ph', 'ф').replace('Ph', 'Ф')
    text = text.replace('sh', 'ш').replace('Sh', 'Ш')
    text = text.replace('ch', 'ч').replace('Ch', 'Ч')
    text = text.replace('zh', 'ж').replace('Zh', 'Ж')
    text = text.replace('ts', 'ц').replace('Ts', 'Ц')
    text = text.replace('dz', 'дз').replace('Dz', 'Дз')
    text = text.replace('yan', 'ян').replace('Yan', 'Ян')
    text = text.replace('ian', 'ян').replace('Ian', 'Ян')
    text = text.replace('ya', 'я').replace('Ya', 'Я')
    text = text.replace('yu', 'ю').replace('Yu', 'Ю')
    text = text.replace('x', 'х').replace('X', 'Х')
    
    try:
        return translit(text, 'ru')
    except Exception:
        return text

@dp.message(Command("addprob"))
async def cmd_addprob(message: types.Message):
    if message.from_user.id not in KNOWN_USERS and message.from_user.id != ADMIN_ID:
        return

    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    loc  = await get_user_location(message.from_user.id)
    if not await user_can_access_location(message.from_user.id, loc["code"]):
        await message.answer("Нет доступа к этому филиалу. Обратитесь к администратору." if lang != "hy" else "Դուք մուտք չունեք այս մասնաճյուղ։ Դիմեք ադմինիստրատորին։")
        return

    cmd_parts = message.text.split()
    if len(cmd_parts) != 5:
        await message.answer(t("addprob_format", lang), parse_mode="Markdown")
        return

    phone_raw   = cmd_parts[1]
    lesson_type = cmd_parts[2].lower()
    date_raw    = cmd_parts[3]
    time_raw    = cmd_parts[4]

    if lesson_type not in ['mk', 'lg']:
        await message.answer(t("invalid_type", lang))
        return

    subject_id  = 23 if lesson_type == 'mk' else 24
    lesson_name = "MakeBlock" if lesson_type == 'mk' else "LEGO Education"
    # room_ids for the user's active location (filter lessons to correct location)
    room_ids = [v for v in loc["rooms"].values() if v is not None]

    status_msg = await message.answer(t("addprob_searching", lang))

    # 1. Search customer filtered by location prefix
    customer = await get_alfacrm_customer_by_phone(phone_raw, crm_prefix=loc["crm_prefix"])
    if not customer:
        await status_msg.edit_text(t("addprob_not_found", lang, phone=phone_raw))
        return

    customer_id        = customer.get("id")
    customer_name_full = customer.get("name", t("unknown", lang))

    # 2. Find specific lesson filtered by location rooms
    lesson = await get_alfacrm_lesson(
        date_raw, time_raw, subject_id,
        room_ids=room_ids if room_ids else None
    )
    if not lesson:
        d_parts_l = date_raw.split('.')
        d_f = f"{date_raw}.{datetime.now().year}" if len(d_parts_l) == 2 else date_raw
        t_f = f"{time_raw}:00" if len(time_raw) == 2 else time_raw
        await status_msg.edit_text(t("addprob_no_lesson", lang, lesson=lesson_name, dt=f"{d_f} {t_f}"))
        return

    lesson_id = lesson.get("id")
    # 3. Add to lesson
    success, result_msg = await add_customer_to_lesson(lesson_id, lesson, customer_id)

    if success:
        if result_msg == "already_added":
            await status_msg.edit_text(t("addprob_already", lang, name=customer_name_full))
        else:
            d_parts_l   = date_raw.split('.')
            d_formatted = f"{date_raw}.{datetime.now().year}" if len(d_parts_l) == 2 else date_raw
            t_formatted = f"{time_raw}:00" if len(time_raw) == 2 else time_raw
            await status_msg.edit_text(
                t("addprob_added", lang,
                  student=customer_name_full,
                  lesson=lesson_name,
                  dt=f"{d_formatted} {t_formatted}",
                  loc=loc["name"]),
                parse_mode="Markdown"
            )
    else:
        await status_msg.edit_text(t("addprob_error", lang, msg=result_msg))

@dp.message(Command("addprobk"))
async def cmd_addprobk(message: types.Message):
    if message.from_user.id not in KNOWN_USERS and message.from_user.id != ADMIN_ID:
        return
        
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    loc = await get_user_location(message.from_user.id)
    if "K" not in await get_allowed_locations(message.from_user.id):
        await message.answer("Нет доступа к филиалу Komitas. Обратитесь к администратору." if lang != "hy" else "Դուք մուտք չունեք Կոմիտասի մասնաճյուղ։ Դիմեք ադմինիստրատորին։")
        return
        
    parts = message.text.split()
    if len(parts) != 5:
        await message.answer(t("addprobk_format", lang), parse_mode="Markdown")
        return
        
    phone_raw = parts[1]
    lesson_type = parts[2].lower()
    date_raw = parts[3]
    time_raw = parts[4].replace("։", ":")
    
    if lesson_type not in ['mk', 'lg']:
        await message.answer(t("invalid_type", lang))
        return
        
    subject_id = 23 if lesson_type == 'mk' else 24
    room_id = 31 if lesson_type == 'mk' else 30
    lesson_name = "MakeBlock" if lesson_type == 'mk' else "LEGO Education"
    
    status_msg = await message.answer(t("addprobk_creating", lang, loc=loc["name"]))
    
    # 1. Search customer
    customer = await get_alfacrm_customer_by_phone(phone_raw)
    if not customer:
        await status_msg.edit_text(t("addprob_not_found", lang, phone=phone_raw))
        return
        
    customer_id = customer.get("id")
    customer_name_full = customer.get("name", t("unknown", lang))
    
    # 2. Create new individual lesson
    success, result_msg = await create_alfacrm_individual_lesson(date_raw, time_raw, subject_id, room_id, customer_id)
    
    if success:
        y = datetime.now().year
        d_formatted = f"{date_raw}.{y}" if len(date_raw.split('.')) == 2 else date_raw
        t_formatted = f"{time_raw}:00" if len(time_raw) == 2 else time_raw
        await status_msg.edit_text(
            t("addprob_added", lang,
              student=customer_name_full,
              lesson=lesson_name,
              dt=f"{d_formatted} {t_formatted}",
              loc=loc["name"]),
            parse_mode="Markdown"
        )
    else:
        err_msg = result_msg
        if "Аудитория занята" in result_msg:
            err_msg = t("room_busy", lang)
        elif "Неверный формат" in result_msg or "Необходимо заполнить" in result_msg:
            err_msg = t("bad_format", lang)
        await status_msg.edit_text(t("addprobk_err_create", lang, msg=err_msg))

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    if message.from_user.id not in AUTHORIZED_EXECUTORS:
        await message.answer(f"Доступ ещё не выдан. Передайте администратору ваш Telegram ID: <code>{message.from_user.id}</code>.", parse_mode="HTML")
        return
    await message.answer(
        t("start_msg", lang),
        reply_markup=ForceReply(selective=True)
    )

def is_name_reply(message: types.Message) -> bool:
    if not message.reply_to_message or not message.reply_to_message.text:
        return False
    return "Рипсиме" in message.reply_to_message.text or "Рипсиме" in message.reply_to_message.text

@dp.message(is_name_reply)
async def process_name_registration(message: types.Message):
    name = message.text.strip()
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    if message.from_user.id not in AUTHORIZED_EXECUTORS:
        await message.answer(f"Доступ ещё не выдан. Передайте администратору ваш Telegram ID: <code>{message.from_user.id}</code>.", parse_mode="HTML")
        return
    
    # Проверка на то, что имя написано русскими буквами
    if not re.match(r'^[А-Яа-яЁё\s]+$', name):
        await message.answer(
            t("start_req_ru", lang),
            reply_markup=ForceReply(selective=True)
        )
        return
        
    conn = await asyncpg.connect(POSTGRES_URL, ssl='require')
    await conn.execute(
        "INSERT INTO executors (user_id, name) VALUES ($1, $2) ON CONFLICT (user_id) DO UPDATE SET name = EXCLUDED.name",
        message.from_user.id, name
    )
    await conn.close()
    
    EXECUTORS[message.from_user.id] = name
    if message.from_user.id not in EXECUTOR_ROLES:
        EXECUTOR_ROLES[message.from_user.id] = 'manager'
    await message.answer(t("start_success", lang, name=name))

@dp.message(Command("getid"))
async def cmd_getid(message: types.Message):
    await message.answer(
        f"Chat ID: {message.chat.id}\n"
        f"Topic (Thread) ID: {message.message_thread_id}"
    )

@dp.message(Command("about"))
async def cmd_about(message: types.Message):
    lang = await get_user_language(message.from_user.id)
    await message.answer(t("about_msg", lang), parse_mode="Markdown")

@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    lang = await get_user_language(message.from_user.id)
    await message.answer(t("help_msg", lang), parse_mode="Markdown")

# ─────────────────────── /branch ──────────────────────────────────────────────
@dp.message(Command("branch"))
async def cmd_branch(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    args = message.text.split()

    if len(args) >= 2:
        # /branch gn | /branch k | /branch s
        raw  = " ".join(args[1:]).lower().strip()
        code = resolve_alias(raw)
        if not code:
            await message.answer(
                t("location_invalid", lang, code=raw),
                parse_mode="Markdown"
            )
            return
        if code not in await get_allowed_locations(message.from_user.id):
            await message.answer("У вас нет доступа к этому филиалу. Обратитесь к администратору.")
            return
        await set_user_location(message.from_user.id, code)
        loc_cfg = get_location(code)
        await message.answer(
            t("location_set", lang, name=loc_cfg["name"]),
            parse_mode="Markdown"
        )
        return

    # /branch without args → show current + inline buttons
    loc_cfg = await get_user_location(message.from_user.id)
    builder = InlineKeyboardBuilder()
    for code, cfg in LOCATIONS.items():
        if code not in await get_allowed_locations(message.from_user.id):
            continue
        label = f"{'✅ ' if code == loc_cfg['code'] else ''}{cfg['name']}"
        builder.button(text=label, callback_data=f"loc_{code}")
    builder.adjust(1)
    await message.answer(
        t("location_current", lang, name=loc_cfg["name"]),
        parse_mode="Markdown",
        reply_markup=builder.as_markup()
    )

@dp.callback_query(F.data.startswith("loc_"))
async def callback_set_location(callback: types.CallbackQuery):
    await ensure_db()
    code    = callback.data[4:]  # "loc_GN" → "GN"
    loc_cfg = get_location(code)
    lang    = await get_user_language(callback.from_user.id)
    if not loc_cfg:
        await callback.answer("❌ Unknown location", show_alert=True)
        return
    if code not in await get_allowed_locations(callback.from_user.id):
        await callback.answer("Нет доступа к этому филиалу", show_alert=True)
        return
    await set_user_location(callback.from_user.id, code)
    await callback.answer(f"✅ {loc_cfg['name']}")
    # Rebuild keyboard with updated checkmark
    builder = InlineKeyboardBuilder()
    for c, cfg in LOCATIONS.items():
        if c not in await get_allowed_locations(callback.from_user.id):
            continue
        label = f"{'✅ ' if c == code else ''}{cfg['name']}"
        builder.button(text=label, callback_data=f"loc_{c}")
    builder.adjust(1)
    await callback.message.edit_text(
        t("location_current", lang, name=loc_cfg["name"]),
        parse_mode="Markdown",
        reply_markup=builder.as_markup()
    )

# ─────────────────────── /language ────────────────────────────────────────────
@dp.message(Command("language"))
async def cmd_language(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    builder = InlineKeyboardBuilder()
    builder.button(text=f"{'✅ ' if lang == 'hy' else ''}🇦🇲 Հայերեն", callback_data="lang_hy")
    builder.button(text=f"{'✅ ' if lang == 'ru' else ''}🇷🇺 Русский", callback_data="lang_ru")
    builder.adjust(2)
    await message.answer(
        t("language_choose", lang),
        reply_markup=builder.as_markup()
    )

@dp.callback_query(F.data.startswith("lang_"))
async def callback_set_language(callback: types.CallbackQuery):
    await ensure_db()
    new_lang = callback.data[5:]  # "lang_hy" → "hy"
    await set_user_language(callback.from_user.id, new_lang)
    await callback.answer(t("language_set", new_lang))
    builder = InlineKeyboardBuilder()
    builder.button(text=f"{'✅ ' if new_lang == 'hy' else ''}🇦🇲 Հայերեն", callback_data="lang_hy")
    builder.button(text=f"{'✅ ' if new_lang == 'ru' else ''}🇷🇺 Русский", callback_data="lang_ru")
    builder.adjust(2)
    await callback.message.edit_text(
        t("language_set", new_lang),
        reply_markup=builder.as_markup()
    )

# ─────────────────────── /khelp ───────────────────────────────────────────────
@dp.message(Command("khelp"))
async def cmd_khelp(message: types.Message):
    lang = await get_user_language(message.from_user.id)
    await message.answer(t("khelp_msg", lang), parse_mode="Markdown")

# ─────────────────────── /kaddtask ────────────────────────────────────────────
@dp.message(Command("kaddtask"))
async def cmd_kaddtask(message: types.Message):
    raw_input = message.text.replace("/kaddtask", "", 1).strip()
    lang = await get_user_language(message.from_user.id)
    if not raw_input:
        await message.answer(t("task_desc_req", lang))
        return
    if not POSTGRES_URL:
        await message.answer(t("no_db", lang))
        return

    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    if message.from_user.id not in EXECUTORS or "K" not in await get_allowed_locations(message.from_user.id):
        await message.answer("Нет доступа к задачам этого филиала. Обратитесь к администратору.")
        return
    priority, task_description = parse_task_input(raw_input)
    if not task_description:
        await message.answer(t("task_desc_req", lang))
        return

    await add_task(task_description, location="K", priority=priority)
    await message.answer(f"{t('kaddtask_success', lang)} ({priority_badge(priority)})")

    user_info = f"@{message.from_user.username}" if message.from_user.username else message.from_user.full_name
    loc_k = get_location("K") or {"code": "K", "name": "Комитас"}
    await _broadcast_new_task("K", loc_k["name"], user_info, task_description, priority, lang, is_komitas=True)

# ─────────────────────── /kchecktasks ─────────────────────────────────────────
@dp.message(Command("kchecktasks"))
async def cmd_kchecktasks(message: types.Message):
    lang = await get_user_language(message.from_user.id)
    if not POSTGRES_URL:
        await message.answer(t("no_db", lang))
        return

    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    if message.from_user.id not in EXECUTORS or "K" not in await get_allowed_locations(message.from_user.id):
        await message.answer("Нет доступа к задачам этого филиала. Обратитесь к администратору.")
        return
    tasks = await get_tasks(location="K")

    if await is_tasks_widget_enabled(await get_db_pool()):
        loc_k = get_location("K") or {"code": "K", "name": "Комитас"}
        webapp_url = get_tasks_webapp_url("K") if message.chat.type == "private" else None
        text, markup = render_tasks_card(tasks, "K", loc_k["name"], lang=lang, webapp_url=webapp_url)
        sent = await send_card_message(API_TOKEN, message.chat.id, text, markup, get_http_client())
        if sent:
            return

    if not tasks:
        await message.answer(t("kchecktasks_empty", lang))
        return

    await _send_classic_tasks_list(message, tasks, "K", t("kchecktasks_header", lang))

import json


def get_mapping(filename):
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        file_path = os.path.join(base_dir, filename)
        with open(file_path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
            return {item['id']: item['name'] for item in data}
    except Exception as e:
        print(f"Error loading {filename}: {e}")
        return {}

ROOMS_MAP = get_mapping('rooms.json')
SUBJECTS_MAP = get_mapping('subjects.json')

TEACHERS_MAP = {
    1472817960: {"id": 20, "name": "Արամ Գրիգորյան"},
    1071411870: {"id": 25, "name": "Նարե Ազարյան"},
    1037044744: {"id": 12, "name": "Լիա Ավետիսյան"}
}

async def check_uncompleted_lessons(bot: Bot, exclude_ids=None, override_ids=None):
    if exclude_ids is None:
        exclude_ids = []
    if override_ids is None:
        override_ids = {}
        
    token = await get_alfacrm_token()
    if not token:
        return {"status": "error", "message": "No CRM token"}
        
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    today_str = datetime.now(tz).strftime("%Y-%m-%d")
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    messages_sent = 0
    async with httpx.AsyncClient() as client:
        for tg_id, teacher_info in TEACHERS_MAP.items():
            if tg_id in exclude_ids:
                continue
                
            teacher_id = teacher_info["id"]
            try:
                response = await client.post(
                    "https://robixlab.s20.online/v2api/1/lesson/index",
                    headers=headers,
                    json={"teacher_id": teacher_id, "date_from": today_str, "date_to": today_str, "status": 1},
                    timeout=10.0
                )
                if response.status_code == 200:
                    items = response.json().get("items", [])
                    # Skip empty groups (no customers assigned)
                    items = [i for i in items if i.get("customer_ids") or i.get("details")]
                    if items:
                        count = len(items)
                        
                        items.sort(key=lambda x: x.get("time_from", ""))
                        times = []
                        for item in items:
                            t_from = item.get("time_from", "")[-8:-3]
                            t_to = item.get("time_to", "")[-8:-3]
                            if t_from and t_to:
                                times.append(f"• {t_from} - {t_to}")
                        times_str = "\n".join(times)
                        
                        text = t("teacher_alert", "ru", name=teacher_info['name'], count=count, today=today_str, times=times_str)
                        try:
                            target_tg_id = override_ids.get(tg_id, tg_id)
                            await bot.send_message(target_tg_id, text, parse_mode="Markdown")
                            messages_sent += 1
                        except Exception as e:
                            print(f"Failed to send to {target_tg_id}: {e}")
            except Exception as e:
                print(f"Error fetching lessons for teacher {teacher_id}: {e}")
                
    return {"status": "ok", "reminders_sent": messages_sent}

@dp.message(Command("testteacher"))
async def cmd_testteacher(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    lang = await get_user_language(message.from_user.id)
    await message.answer(t("testteacher_start", lang))
    result = await check_uncompleted_lessons(bot, exclude_ids=[1037044744], override_ids={1071411870: 8954540927})
    await message.answer(t("testteacher_end", lang, count=result.get('reminders_sent', 0)))

@dp.message(Command("myschedule"))
async def cmd_myschedule(message: types.Message):
    user_id = message.from_user.id
    if user_id not in TEACHERS_MAP:
        lang = await get_user_language(message.from_user.id)
        await message.answer(t("not_a_teacher", lang))
        return
        
    teacher = TEACHERS_MAP[user_id]
    teacher_id = teacher["id"]
    
    token = await get_alfacrm_token()
    if not token:
        await message.answer("❌ CRM API Token error")
        return
        
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    today = datetime.now(tz)
    tomorrow = today + timedelta(days=1)
    
    date_from = today.strftime("%Y-%m-%d")
    date_to = tomorrow.strftime("%Y-%m-%d")
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(
                "https://robixlab.s20.online/v2api/1/lesson/index",
                headers=headers,
                json={"teacher_id": teacher_id, "date_from": date_from, "date_to": date_to, "status": 1},
                timeout=10.0
            )
            if response.status_code == 200:
                items = response.json().get("items", [])
            else:
                await message.answer("❌ CRM API Request failed")
                return
        except Exception as e:
            await message.answer(f"❌ Ошибка: {e}")
            return
            
    if not items:
        await message.answer(t("no_lessons_today_tomorrow", lang, name=teacher['name']), parse_mode="Markdown")
        return
        
    schedule_today = []
    schedule_tomorrow = []
    
    # Sort items by time_from
    items.sort(key=lambda x: x.get("time_from", ""))
    
    for item in items:
        # Skip empty groups
        if not item.get("customer_ids") and not item.get("details"):
            continue
            
        date_str = item.get("date")
        time_from = item.get("time_from", "")[-8:-3]
        time_to = item.get("time_to", "")[-8:-3]
        room = ROOMS_MAP.get(item.get("room_id"), t("unknown", lang)).replace("*", "").replace("_", "").replace("[", "").replace("]", "")
        subject = SUBJECTS_MAP.get(item.get("subject_id"), t("unknown", lang)).replace("*", "").replace("_", "").replace("[", "").replace("]", "")
        
        lesson_text = f"🕒 {time_from} - {time_to} | 🏫 {room} | 📚 {subject}"
        
        if date_str == date_from:
            schedule_today.append(lesson_text)
        elif date_str == date_to:
            schedule_tomorrow.append(lesson_text)
            
    response_text = f"📅 <b>{teacher['name']} - {t('schedule', lang)}</b>\n\n"
    
    if schedule_today:
        response_text += f"🔹 <b>{t('today', lang)}</b>\n" + "\n".join(schedule_today) + "\n\n"
    else:
        response_text += f"🔹 <b>{t('today', lang)}:</b> {t('no_lessons', lang)}\n\n"
        
    if schedule_tomorrow:
        response_text += f"🔹 <b>{t('tomorrow', lang)}</b>\n" + "\n".join(schedule_tomorrow)
    else:
        response_text += f"🔹 <b>{t('tomorrow', lang)}:</b> {t('no_lessons', lang)}"
        
    await message.answer(response_text, parse_mode="HTML")

@dp.message(Command("prob"))
async def cmd_prob(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    loc  = await get_user_location(message.from_user.id)

    schedule = PROB_SCHEDULES.get(loc["code"])
    if not schedule:
        await message.answer(t("prob_no_schedule", lang, loc=loc["name"]))
        return

    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    today_weekday = datetime.now(tz).weekday()
    day_name, day_schedule = schedule[today_weekday]

    text = (
        f"{loc['name']} ({t('correct_branch', lang)})\n"
        "——————————————————————————\n"
        f"🔹 {day_name}\n"
        f"{day_schedule}\n"
        "——————————————————————————"
    )
    await message.answer(text)

@dp.message(Command("proball"))
async def cmd_proball(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    loc  = await get_user_location(message.from_user.id)

    schedule = PROB_SCHEDULES.get(loc["code"])
    if not schedule:
        await message.answer(t("prob_no_schedule", lang, loc=loc["name"]))
        return

    text = f"{loc['name']} ({t('correct_branch', lang)})\n——————————————————————————\n"
    for i in range(6):  # Пн-Сб
        day_name, day_schedule = schedule[i]
        text += f"🔹 {day_name}\n{day_schedule}\n——————————————————————————\n"

    await message.answer(text)


@dp.message(Command("getweek"))
async def cmd_getweek(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    
    await message.answer(t("getweek_searching", lang))
    booked_slots = await fetch_probation_lessons()
    
    if booked_slots is None:
        await message.answer(t("getweek_err_api", lang))
        return
        
    if not booked_slots:
        await message.answer(t("getweek_empty", lang))
        return
        
    DAYS = [t("mon", lang), t("tue", lang), t("wed", lang), t("thu", lang), t("fri", lang), t("sat", lang), t("sun", lang)]
    
    grouped = {}
    for slot in booked_slots:
        w = slot["weekday"]
        t_time = slot["time"]
        s = slot["subject"]
        p = slot["participants"]
        
        if w not in grouped: grouped[w] = {}
        if t_time not in grouped[w]: grouped[w][t_time] = {}
        if s not in grouped[w][t_time]: grouped[w][t_time][s] = 0
        grouped[w][t_time][s] += p
        
    text = t("getweek_header", lang)
    for w in sorted(grouped.keys()):
        text += f"🔹 {DAYS[w]}\n"
        for t_time in sorted(grouped[w].keys()):
            for s, p in grouped[w][t_time].items():
                text += t("getweek_row", lang, time=t_time, subj=s, count=p)
        text += "—\n"
        
    await message.answer(text, parse_mode="Markdown")

async def fetch_probation_details():
    token = await get_alfacrm_token()
    if not token: return None
    
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    now = datetime.now(tz)
    monday = now - timedelta(days=now.weekday())
    sunday = monday + timedelta(days=6)
    
    date_from = monday.strftime("%Y-%m-%d")
    date_to = sunday.strftime("%Y-%m-%d")
    
    headers = {"X-ALFACRM-TOKEN": token, "Content-Type": "application/json"}
    
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            _fetch_status(client, headers, date_from, date_to, 1),
            _fetch_status(client, headers, date_from, date_to, 2),
            _fetch_status(client, headers, date_from, date_to, 3)
        )
        
    all_items = results[0] + results[1] + results[2]
    
    target_lessons = []
    customer_ids = set()
    
    for item in all_items:
        r_id = item.get("room_id")
        s_id = item.get("subject_id")
        t_id = item.get("lesson_type_id")
        
        if t_id not in [3, 9]:
            continue
            
        subject = None
        if s_id == 24 and r_id == 33:
            subject = "Lego"
        elif s_id == 23 and r_id == 34:
            subject = "MakeBlock"
            
        if not subject:
            continue
            
        details = item.get("details", [])
        if not details:
            continue
            
        date_str = item.get("date")
        time_from = item.get("time_from")
        dt = datetime.strptime(time_from, "%Y-%m-%d %H:%M:%S").replace(tzinfo=tz)
        weekday = dt.weekday()
        time_only = time_from.split(" ")[1][:5]
        
        if weekday == 4 and "13:00" <= time_only <= "16:00":
            time_only = "13:00-16:00"
            
        cust_list = []
        for det in details:
            cid = det.get("customer_id")
            if cid:
                customer_ids.add(cid)
                cust_list.append(cid)
                
        if cust_list:
            target_lessons.append({
                "weekday": weekday,
                "time": time_only,
                "subject": subject,
                "customers": cust_list
            })
            
    if not customer_ids:
        return []
        
    customers_map = {}
    async with httpx.AsyncClient() as client:
        payload_students = {"id": list(customer_ids), "per-page": max(200, len(customer_ids))}
        payload_leads = {"id": list(customer_ids), "is_study": 0, "per-page": max(200, len(customer_ids))}
        
        reqs = await asyncio.gather(
            client.post("https://robixlab.s20.online/v2api/1/customer/index", headers=headers, json=payload_students),
            client.post("https://robixlab.s20.online/v2api/1/customer/index", headers=headers, json=payload_leads)
        )
        
        for resp in reqs:
            if resp.status_code == 200:
                cdata = resp.json().get("items", [])
                for c in cdata:
                    cid = c.get("id")
                    name = c.get("name")
                    phones = c.get("phone", [])
                    phone = phones[0] if phones else None
                    customers_map[cid] = {"name": name, "phone": phone}
                
    return {"lessons": target_lessons, "customers": customers_map}

@dp.message(Command("getprob"))
async def cmd_getprob(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    
    await message.answer(t("getweek_searching", lang))
    
    data = await fetch_probation_details()
    if data is None:
        await message.answer(t("getweek_err_api", lang))
        return
        
    if not data or not data.get("lessons"):
        await message.answer(t("getweek_empty", lang))
        return
        
    DAYS = [t("mon", lang), t("tue", lang), t("wed", lang), t("thu", lang), t("fri", lang), t("sat", lang), t("sun", lang)]
    
    schedule = {}
    for lesson in data["lessons"]:
        w = lesson["weekday"]
        t_time = lesson["time"]
        s = lesson["subject"]
        if w not in schedule: schedule[w] = {}
        if t_time not in schedule[w]: schedule[w][t_time] = {}
        if s not in schedule[w][t_time]: schedule[w][t_time][s] = []
        schedule[w][t_time][s].extend(lesson["customers"])
        
    text = t("getprob_header", lang)
    for w in sorted(schedule.keys()):
        text += f"📅 <b>{DAYS[w]}</b>\n"
        for t_time in sorted(schedule[w].keys()):
            for s, c_list in schedule[w][t_time].items():
                text += f"🕒 {t_time} — {s}\n"
                for cid in c_list:
                    c = data["customers"].get(cid, {})
                    name = c.get("name") or t("unknown", lang)
                    if name.startswith("G.N | "):
                        name = name[6:]
                    # Escape HTML for name
                    name = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    phone = c.get("phone") or t("no_phone", lang)
                    if phone != t("no_phone", lang):
                        phone_clean = "".join(filter(str.isdigit, phone))
                        if phone.startswith("+"): phone_clean = "+" + phone_clean
                        phone_link = f'<a href="tel:{phone_clean}">{phone}</a>'
                    else:
                        phone_link = phone
                        
                    card_link = f'<a href="https://robixlab.s20.online/company/1/customer/view?id={cid}">{t("card_link", lang)}</a>'
                    text += f"  👤 {name} - {card_link} - {phone_link}\n"
                text += "\n"
        text += "—\n"
        
    if text.endswith("—\n"): text = text[:-2]
    
    if len(text) > 4000:
        for x in range(0, len(text), 4000):
            await message.answer(text[x:x+4000], parse_mode="HTML", disable_web_page_preview=True)
    else:
        await message.answer(text, parse_mode="HTML", disable_web_page_preview=True)
@dp.message(Command("freeprob"))
async def cmd_freeprob(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    
    await message.answer(t("freeprob_searching", lang))
    booked_slots = await fetch_probation_lessons()
    
    if booked_slots is None:
        await message.answer(t("getweek_err_api", lang))
        return
        
    booked = {}
    for slot in booked_slots:
        w = slot["weekday"]
        t_time = slot["time"]
        s = slot["subject"]
        p = slot["participants"]
        key = f"{w}_{t_time}_{s}"
        booked[key] = booked.get(key, 0) + p
        
    DAYS = [t("mon", lang), t("tue", lang), t("wed", lang), t("thu", lang), t("fri", lang), t("sat", lang), t("sun", lang)]
    
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    now = datetime.now(tz)
    current_w = now.weekday()
    current_time = now.time()
    
    text = t("freeprob_header", lang)
    has_any_slots = False
    
    for w in range(6):
        if w < current_w:
            continue
            
        day_name = DAYS[w]
        slots = STRUCTURED_SCHEDULE[w]
        
        day_text = f"🔹 {day_name}\n"
        has_slots = False
        
        for slot in slots:
            t = slot["time"]
            s = slot["subject"]
            cap = slot["capacity"]
            
            # For today, check if slot is in the past
            if w == current_w:
                try:
                    slot_t_str = t.split("-")[0] if "-" in t else t
                    slot_time = datetime.strptime(slot_t_str, "%H:%M").time()
                    if slot_time <= current_time:
                        continue
                except ValueError:
                    pass
            
            shared = slot.get("shared_capacity", False)
            if shared:
                b_lego = booked.get(f"{w}_{t}_Lego", 0)
                b_makeblock = booked.get(f"{w}_{t}_MakeBlock", 0)
                available = cap - b_lego - b_makeblock
            else:
                b = booked.get(f"{w}_{t}_{s}", 0)
                available = cap - b
                
            if available > 0:
                day_text += t("freeprob_row", lang, time=t_time, subj=s, avail=available)
                has_slots = True
                has_any_slots = True
                
        if has_slots:
            text += day_text + "—\n"
            
    if not has_any_slots:
        text += t("freeprob_empty", lang)
        
    if text.endswith("—\n"):
        text = text[:-2]
        
    await message.answer(text, parse_mode="Markdown")

async def _broadcast_new_task(
    loc_code: str,
    loc_name: str,
    user_info: str,
    task_description: str,
    priority: str,
    lang: str,
    is_komitas: bool = False,
):
    if not bot:
        return
    prio_str = priority_badge(priority)
    safe_loc_name = safe_md(loc_name)
    safe_user = safe_md(user_info)
    safe_desc = safe_md(f"{prio_str} | {task_description}")

    if is_komitas:
        task_msg = t("kaddtask_notify", lang, user=safe_user, desc=safe_desc)
    else:
        task_msg = t("task_added_push", lang, loc=safe_loc_name, user=safe_user, desc=safe_desc)

    target_users = set(KNOWN_USERS).union(EXECUTORS.keys())
    pool = await get_db_pool()
    if pool:
        try:
            async with pool.acquire() as conn:
                rows = await conn.fetch("SELECT user_id FROM all_users UNION SELECT user_id FROM executors")
                for r in rows:
                    target_users.add(r['user_id'])
        except Exception as e:
            print(f"Failed to fetch users for addtask notification: {e}")

    for u_id in target_users:
        try:
            await bot.send_message(u_id, task_msg, parse_mode="Markdown")
        except Exception:
            try:
                await bot.send_message(u_id, task_msg.replace("**", ""))
            except Exception as e:
                print(f"Failed to send task notification to user {u_id}: {e}")


@dp.message(Command("addtask"))
async def cmd_addtask(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    if message.from_user.id not in EXECUTORS:
        await message.answer(t("unreg_user", lang))
        return
    raw_input = message.text.replace("/addtask", "", 1).strip()
    if not raw_input:
        await message.answer(t("task_desc_req", lang))
        return

    if not POSTGRES_URL:
        await message.answer(t("no_db", lang))
        return

    priority, task_description = parse_task_input(raw_input)
    if not task_description:
        await message.answer(t("task_desc_req", lang))
        return

    loc = await get_user_location(message.from_user.id)
    if not await user_can_access_location(message.from_user.id, loc["code"]):
        await message.answer("Нет доступа к этому филиалу. Обратитесь к администратору.")
        return
    await add_task(task_description, location=loc["code"], priority=priority)
    await message.answer(f"{t('task_added', lang, loc=loc['name'])} ({priority_badge(priority)})")

    user_info = f"@{message.from_user.username}" if message.from_user.username else message.from_user.full_name
    await _broadcast_new_task(loc["code"], loc["name"], user_info, task_description, priority, lang, is_komitas=False)


async def _send_classic_tasks_list(message: types.Message, tasks, loc_code: str, header_text: str):
    response = header_text
    builder = InlineKeyboardBuilder()
    prio_icons = {"C": "🔴", "H": "🟠", "N": "🟢"}

    for task in tasks:
        t_id = task['id']
        t_desc = safe_md(task['description'])
        p_code = normalize_priority(task['priority'] if 'priority' in task else 'N')
        p_icon = prio_icons.get(p_code, "🟢")
        response += f"{p_icon} **Task{t_id}** - {t_desc}\n"
        builder.button(text=f"✅ Task{t_id}", callback_data=f"complete_{loc_code}_{t_id}")
    builder.adjust(2)

    try:
        await message.answer(response, parse_mode="Markdown", reply_markup=builder.as_markup())
    except Exception:
        await message.answer(response.replace("**", ""), reply_markup=builder.as_markup())


async def _notify_task_done(user_info: str, task_id: int, task_desc: str, lang: str):
    safe_task_desc = safe_md(task_desc)
    safe_user = safe_md(user_info)
    notify_text = t("task_done_push", lang, user=safe_user, n=task_id, desc=safe_task_desc)

    # Send completion notifications ONLY to Lusine (6062763343), Hripsime (5636022981), and Aram (1472817960)
    for u_id in TASK_NOTIFY_USERS:
        try:
            await bot.send_message(u_id, notify_text, parse_mode="Markdown")
        except Exception:
            try:
                await bot.send_message(u_id, notify_text.replace("**", ""))
            except Exception as e:
                print(f"Failed to send task completion notification to {u_id}: {e}")


async def _edit_tasks_card(
    callback: types.CallbackQuery,
    loc_code: str,
    lang: str,
    priority_filter: str = "A",
    page: int = 0,
    done_count: int = 0,
    initial_total=None,
    last_done_id=None,
):
    tasks = await get_tasks(location=loc_code)
    loc_name = (get_location(loc_code) or {}).get("name", loc_code)
    is_private = bool(callback.message and callback.message.chat.type == "private")
    webapp_url = get_tasks_webapp_url(loc_code) if is_private else None
    text, markup = render_tasks_card(
        tasks,
        loc_code,
        loc_name,
        lang=lang,
        priority_filter=priority_filter,
        page=page,
        done_count=done_count,
        initial_total=initial_total,
        last_done_id=last_done_id,
        webapp_url=webapp_url,
    )
    if callback.message:
        await edit_card_message(
            API_TOKEN,
            callback.message.chat.id,
            callback.message.message_id,
            text,
            markup,
            get_http_client(),
        )


@dp.callback_query(F.data == "tw_noop")
async def callback_tw_noop(callback: types.CallbackQuery):
    await callback.answer()


@dp.callback_query(F.data.startswith("tw_c:"))
async def callback_tw_complete(callback: types.CallbackQuery):
    await ensure_db()
    lang = await get_user_language(callback.from_user.id)
    parts = callback.data.split(":")
    try:
        if len(parts) == 7:
            loc_code, task_id, flt, page, prev_done, total = (
                parts[1], int(parts[2]), parts[3], int(parts[4]), int(parts[5]), int(parts[6])
            )
        elif len(parts) == 6:
            loc_code, task_id, flt, page, prev_done, total = (
                parts[1], int(parts[2]), "A", int(parts[3]), int(parts[4]), int(parts[5])
            )
        else:
            await callback.answer()
            return
    except ValueError:
        await callback.answer()
        return

    if callback.from_user.id not in EXECUTORS or loc_code not in await get_allowed_locations(callback.from_user.id):
        await callback.answer("Нет доступа к этому филиалу", show_alert=True)
        return
    task_desc = await delete_task(task_id, location=loc_code, completed_by=callback.from_user.id)
    if not task_desc:
        await callback.answer(t("task_not_found_cb", lang), show_alert=True)
        await _edit_tasks_card(callback, loc_code, lang, priority_filter=flt, page=page, done_count=prev_done, initial_total=total)
        return

    new_done = prev_done + 1
    await callback.answer(t("task_done_cb", lang, n=task_id))
    await _edit_tasks_card(
        callback,
        loc_code,
        lang,
        priority_filter=flt,
        page=page,
        done_count=new_done,
        initial_total=max(total, new_done),
        last_done_id=task_id,
    )

    user_info = f"@{callback.from_user.username}" if callback.from_user.username else callback.from_user.full_name
    await _notify_task_done(user_info, task_id, task_desc, lang)


@dp.callback_query(F.data.startswith("tw_f:"))
async def callback_tw_filter(callback: types.CallbackQuery):
    await ensure_db()
    lang = await get_user_language(callback.from_user.id)
    parts = callback.data.split(":")
    if len(parts) != 5:
        await callback.answer()
        return
    loc_code = parts[1]
    if callback.from_user.id not in EXECUTORS or loc_code not in await get_allowed_locations(callback.from_user.id):
        await callback.answer("Нет доступа к этому филиалу", show_alert=True)
        return
    flt = parts[2]
    try:
        done_count = int(parts[3])
        total = int(parts[4])
    except ValueError:
        await callback.answer()
        return
    await callback.answer()
    await _edit_tasks_card(callback, loc_code, lang, priority_filter=flt, page=0, done_count=done_count, initial_total=total)


@dp.callback_query(F.data.startswith("tw_p:"))
async def callback_tw_page(callback: types.CallbackQuery):
    await ensure_db()
    lang = await get_user_language(callback.from_user.id)
    parts = callback.data.split(":")
    try:
        if len(parts) == 6:
            loc_code, flt, page, done_count, total = (
                parts[1], parts[2], int(parts[3]), int(parts[4]), int(parts[5])
            )
        elif len(parts) == 5:
            loc_code, flt, page, done_count, total = (
                parts[1], "A", int(parts[2]), int(parts[3]), int(parts[4])
            )
        else:
            await callback.answer()
            return
    except ValueError:
        await callback.answer()
        return
    if callback.from_user.id not in EXECUTORS or loc_code not in await get_allowed_locations(callback.from_user.id):
        await callback.answer("Нет доступа к этому филиалу", show_alert=True)
        return
    await callback.answer()
    await _edit_tasks_card(callback, loc_code, lang, priority_filter=flt, page=page, done_count=done_count, initial_total=total)


@dp.callback_query(F.data.startswith("tw_r:"))
async def callback_tw_refresh(callback: types.CallbackQuery):
    await ensure_db()
    lang = await get_user_language(callback.from_user.id)
    parts = callback.data.split(":")
    try:
        if len(parts) == 6:
            loc_code, flt, page, done_count, total = (
                parts[1], parts[2], int(parts[3]), int(parts[4]), int(parts[5])
            )
        elif len(parts) == 5:
            loc_code, flt, page, done_count, total = (
                parts[1], "A", int(parts[2]), int(parts[3]), int(parts[4])
            )
        else:
            await callback.answer()
            return
    except ValueError:
        await callback.answer()
        return
    if callback.from_user.id not in EXECUTORS or loc_code not in await get_allowed_locations(callback.from_user.id):
        await callback.answer("Нет доступа к этому филиалу", show_alert=True)
        return
    await callback.answer("🔄 Թարմացված է" if lang == "hy" else "🔄 Обновлено")
    await _edit_tasks_card(callback, loc_code, lang, priority_filter=flt, page=page, done_count=done_count, initial_total=total)


@dp.message(Command("taskswidget"))
async def cmd_taskswidget(message: types.Message):
    """Admin-only toggle for interactive tasks card widget (instant rollback to classic /checktasks)."""
    await ensure_db()
    if message.from_user.id != ADMIN_ID:
        return

    args = message.text.replace("/taskswidget", "", 1).strip().lower()
    pool = await get_db_pool()
    env_override = _env_widget_override()

    if args in ("on", "1", "true", "enable"):
        await set_tasks_widget_enabled(pool, True)
        note = "\n⚠️ Внимание: в Vercel задана переменная `TASKS_WIDGET_ENABLED`, она имеет приоритет." if env_override is not None else ""
        await message.answer(f"✅ Интерактивная карточка задач для `/checktasks` **включена**.{note}", parse_mode="Markdown")
        return
    if args in ("off", "0", "false", "disable", "rollback"):
        await set_tasks_widget_enabled(pool, False)
        note = "\n⚠️ Внимание: в Vercel задана переменная `TASKS_WIDGET_ENABLED`, она имеет приоритет." if env_override is not None else ""
        await message.answer(f"↩️ Виджет задач **отключён** — `/checktasks` возвращён к классическому виду.{note}", parse_mode="Markdown")
        return

    enabled = await is_tasks_widget_enabled(pool)
    status_str = "🟢 **Включён** (интерактивная карточка в чате)" if enabled else "🔴 **Отключён** (классический список + кнопки)"
    env_note = f"\n⚙️ Переопределено через `TASKS_WIDGET_ENABLED={os.getenv('TASKS_WIDGET_ENABLED')}`" if env_override is not None else ""

    builder = InlineKeyboardBuilder()
    builder.button(text="🟢 Включить виджет", callback_data="tw_toggle_on")
    builder.button(text="↩️ Откатить (классика)", callback_data="tw_toggle_off")
    builder.adjust(2)
    await message.answer(
        f"🧩 **Виджет задач (`/checktasks`)**\nСтатус: {status_str}{env_note}\n\nБыстрые команды: `/taskswidget on` / `/taskswidget off`",
        parse_mode="Markdown",
        reply_markup=builder.as_markup(),
    )


@dp.callback_query(F.data.in_({"tw_toggle_on", "tw_toggle_off"}))
async def callback_taskswidget_toggle(callback: types.CallbackQuery):
    await ensure_db()
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    enable = (callback.data == "tw_toggle_on")
    await set_tasks_widget_enabled(await get_db_pool(), enable)
    await callback.answer("✅ Включено" if enable else "↩️ Откачено на классический вид")

    env_override = _env_widget_override()
    status_str = "🟢 **Включён** (интерактивная карточка в чате)" if enable else "🔴 **Отключён** (классический список + кнопки)"
    env_note = f"\n⚙️ Переопределено через `TASKS_WIDGET_ENABLED={os.getenv('TASKS_WIDGET_ENABLED')}`" if env_override is not None else ""

    builder = InlineKeyboardBuilder()
    builder.button(text="🟢 Включить виджет", callback_data="tw_toggle_on")
    builder.button(text="↩️ Откатить (классика)", callback_data="tw_toggle_off")
    builder.adjust(2)
    try:
        await callback.message.edit_text(
            f"🧩 **Виджет задач (`/checktasks`)**\nСтатус: {status_str}{env_note}\n\nБыстрые команды: `/taskswidget on` / `/taskswidget off`",
            parse_mode="Markdown",
            reply_markup=builder.as_markup(),
        )
    except Exception:
        pass


@dp.message(Command("checktasks"))
async def cmd_checktasks(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    if message.from_user.id not in EXECUTORS:
        await message.answer(t("unreg_user", lang))
        return
    if not POSTGRES_URL:
        await message.answer(t("no_db", lang))
        return

    loc = await get_user_location(message.from_user.id)
    if not await user_can_access_location(message.from_user.id, loc["code"]):
        await message.answer("Нет доступа к этому филиалу. Обратитесь к администратору.")
        return
    tasks = await get_tasks(location=loc["code"])

    if await is_tasks_widget_enabled(await get_db_pool()):
        webapp_url = get_tasks_webapp_url(loc["code"]) if message.chat.type == "private" else None
        text, markup = render_tasks_card(tasks, loc["code"], loc["name"], lang=lang, webapp_url=webapp_url)
        sent = await send_card_message(API_TOKEN, message.chat.id, text, markup, get_http_client())
        if sent:
            return

    if not tasks:
        await message.answer(t("task_empty", lang))
        return

    await _send_classic_tasks_list(message, tasks, loc["code"], t("task_header", lang, loc=loc["name"]))

@dp.callback_query(F.data.startswith("complete_"))
async def callback_complete_task(callback: types.CallbackQuery):
    await ensure_db()
    lang = await get_user_language(callback.from_user.id)
    
    # Support both "complete_GN_5" (new) and "complete_5" (legacy)
    raw_parts = callback.data.split("_")
    if len(raw_parts) == 3:
        cb_location = raw_parts[1]  # "GN", "K", etc.
        task_id     = int(raw_parts[2])
    else:
        cb_location = "GN"
        task_id     = int(raw_parts[1])
        
    if callback.from_user.id not in EXECUTORS or cb_location not in await get_allowed_locations(callback.from_user.id):
        await callback.answer("Нет доступа к этому филиалу", show_alert=True)
        return
    task_desc = await delete_task(task_id, location=cb_location, completed_by=callback.from_user.id)
    if not task_desc:
        await callback.answer(t("task_not_found_cb", lang), show_alert=True)
    else:
        await callback.answer(t("task_done_cb", lang, n=task_id))
        user_info = f"@{callback.from_user.username}" if callback.from_user.username else callback.from_user.full_name
        
        safe_task_desc = safe_md(task_desc)
        safe_user = safe_md(user_info)
        notify_text = t("task_done_push", lang, user=safe_user, n=task_id, desc=safe_task_desc)
        
        # Send completion notifications ONLY to Lusine (6062763343), Hripsime (5636022981), and Aram (1472817960)
        for u_id in TASK_NOTIFY_USERS:
            try:
                await bot.send_message(u_id, notify_text, parse_mode="Markdown")
            except Exception:
                try:
                    await bot.send_message(u_id, notify_text.replace("**", ""))
                except Exception as e:
                    print(f"Failed to send task completion notification to {u_id}: {e}")
                
    tasks = await get_tasks(location=cb_location)
    if not tasks:
        await callback.message.edit_text(t("task_all_done", lang), parse_mode="Markdown")
        return
        
    loc_name = (get_location(cb_location) or {}).get("name", cb_location)
    response = t("task_header", lang, loc=loc_name)
    builder = InlineKeyboardBuilder()
    
    for task in tasks:
        t_id = task['id']
        t_desc = safe_md(task['description'])
        response += f"🔹 **Task{t_id}** - {t_desc}\n"
        builder.button(text=f"✅ Task{t_id}", callback_data=f"complete_{cb_location}_{t_id}")
    builder.adjust(2)
        
    try:
        await callback.message.edit_text(response, parse_mode="Markdown", reply_markup=builder.as_markup())
    except Exception:
        await callback.message.edit_text(response.replace("**", ""), reply_markup=builder.as_markup())

@dp.message(F.text.regexp(r'(?i)^/task(\d+)$'))
async def cmd_complete_task_number(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    if message.from_user.id not in EXECUTORS:
        await message.answer(t("unreg_user", lang))
        return
    match = re.match(r'(?i)^/task(\d+)$', message.text)
    if not match:
        return
    task_id = int(match.group(1))
    
    loc = await get_user_location(message.from_user.id)
    if not await user_can_access_location(message.from_user.id, loc["code"]):
        await message.answer(t("task_not_found_cmd", lang, n=task_id))
        return
    task_desc = await delete_task(task_id, location=loc["code"], completed_by=message.from_user.id)
    if not task_desc:
        await message.answer(t("task_not_found_cmd", lang, n=task_id))
        return
        
    safe_task_desc = safe_md(task_desc)
    try:
        await message.answer(t("task_done_cmd", lang, n=task_id, desc=safe_task_desc), parse_mode="Markdown")
    except Exception:
        await message.answer(t("task_done_cmd", lang, n=task_id, desc=task_desc))
    
    user_info = f"@{message.from_user.username}" if message.from_user.username else message.from_user.full_name
    safe_user = safe_md(user_info)
    notify_text = t("task_done_push", lang, user=safe_user, n=task_id, desc=safe_task_desc)
    
    # Send completion notifications ONLY to Lusine (6062763343), Hripsime (5636022981), and Aram (1472817960)
    for u_id in TASK_NOTIFY_USERS:
        try:
            await bot.send_message(u_id, notify_text, parse_mode="Markdown")
        except Exception:
            try:
                await bot.send_message(u_id, notify_text.replace("**", ""))
            except Exception as e:
                print(f"Failed to send task completion notification to {u_id}: {e}")

@dp.message(Command("task"))
async def cmd_task_hint(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    await message.answer(t("task_hint", lang))

@dp.message(Command("add"))
async def cmd_add_student_to_group(message: types.Message):
    await ensure_db()
    loc  = await get_user_location(message.from_user.id)
    lang = await get_user_language(message.from_user.id)
    
    raw_args = message.text.replace("/add", "", 1).strip()
    
    lang = await get_user_language(message.from_user.id)
    if not raw_args:
        await message.answer(
            t("add_help", lang, loc=loc['name'], prefix=loc['crm_prefix']),
            parse_mode="Markdown"
        )
        return

    status_msg = await message.answer(t("add_search", lang, loc=loc['name']))
    
    # 1. Fetch all groups in 1 single HTTP request
    all_groups = await get_all_alfacrm_groups()
    
    group = None
    student_query = None
    
    # Check if explicit separator (comma or pipe) is used
    if ',' in raw_args or '|' in raw_args:
        sep = ',' if ',' in raw_args else '|'
        parts = [p.strip() for p in raw_args.split(sep, 1)]
        p1, p2 = parts[0], parts[1]
        
        g1 = find_group_in_list(p1, all_groups)
        g2 = find_group_in_list(p2, all_groups)
        
        if g1 and not g2:
            group = g1
            student_query = p2
        elif g2 and not g1:
            group = g2
            student_query = p1
        elif g1 and g2:
            group = g1
            student_query = p2
        else:
            student_query = p1
    else:
        # Space separated search: try matching group in local memory without HTTP requests
        words = raw_args.split()
        
        # Try finding group from different slice combinations
        for i in range(len(words) - 1, 0, -1):
            g_cand = " ".join(words[i:])
            g = find_group_in_list(g_cand, all_groups)
            if g:
                group = g
                student_query = " ".join(words[:i])
                break
                
        if not group:
            for i in range(1, len(words)):
                g_cand = " ".join(words[:i])
                g = find_group_in_list(g_cand, all_groups)
                if g:
                    group = g
                    student_query = " ".join(words[i:])
                    break
                    
        if not group:
            # Fallback: check last word or first word as group query candidate
            g = find_group_in_list(words[-1], all_groups)
            if g:
                group = g
                student_query = " ".join(words[:-1])
            else:
                g = find_group_in_list(words[0], all_groups)
                if g:
                    group = g
                    student_query = " ".join(words[1:])

    if not group:
        await status_msg.edit_text(t("add_err_group", lang, query=raw_args, loc=loc['name']))
        return

    if not student_query:
        await status_msg.edit_text(t("add_err_no_student", lang, query=raw_args))
        return

    # Fetch customer ONCE (by ID or name)
    c_id = extract_customer_id(student_query)
    if c_id is not None:
        customer = await get_alfacrm_customer_by_id(c_id)
    else:
        customer = await get_alfacrm_customer_by_name(student_query, crm_prefix=loc["crm_prefix"])

    if not customer:
        await status_msg.edit_text(t("add_err_student", lang, query=student_query))
        return

    group_name = group.get("name", "")
    group_id = group.get("id")
    customer_name = customer.get("name") or customer.get("legal_name", t("unknown", lang))
    customer_id = customer.get("id")

    # Check location prefix for group
    if not check_crm_prefix(group_name, loc['crm_prefix']):
        await status_msg.edit_text(
            t("add_err_g_prefix", lang, group=group_name, prefix=loc['crm_prefix']),
            parse_mode="Markdown"
        )
        return

    # Check location prefix for student
    if not check_crm_prefix(customer_name, loc['crm_prefix']):
        await status_msg.edit_text(
            t("add_err_s_prefix", lang, student=customer_name, prefix=loc['crm_prefix']),
            parse_mode="Markdown"
        )
        return

    # Add student to group
    success, msg = await add_customer_to_alfacrm_group(group_id, customer_id, group)
    
    if success:
        if msg == "already_in_group":
            await status_msg.edit_text(t("add_already", lang, student=customer_name, group=group_name))
        else:
            await status_msg.edit_text(
                t("add_success", lang, student=customer_name, group=group_name),
                parse_mode="Markdown"
            )
    else:
        await status_msg.edit_text(
            t("add_fail", lang, student=customer_name, group=group_name, err=msg),
            parse_mode="Markdown"
        )

@dp.message(Command("ban"))
async def cmd_ban(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    parts = message.text.split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer(t("ban_format", lang))
        return
        
    target_id = int(parts[1])
    if target_id == ADMIN_ID:
        await message.answer(t("ban_self", lang))
        return
        
    conn = await asyncpg.connect(POSTGRES_URL, ssl='require')
    await conn.execute("INSERT INTO banned_users (user_id) VALUES ($1) ON CONFLICT DO NOTHING", target_id)
    await conn.close()
    
    BANNED_USERS.add(target_id)
    await message.answer(t("ban_success", lang, uid=target_id))

@dp.message(Command("unban"))
async def cmd_unban(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    parts = message.text.split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer(t("unban_format", lang))
        return
        
    target_id = int(parts[1])
    
    conn = await asyncpg.connect(POSTGRES_URL, ssl='require')
    await conn.execute("DELETE FROM banned_users WHERE user_id = $1", target_id)
    await conn.close()
    
    if target_id in BANNED_USERS:
        BANNED_USERS.remove(target_id)
    await message.answer(t("unban_success", lang, uid=target_id))

@dp.message(Command("testsheet"))
async def cmd_testsheet(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer("🔄 Пробую подключиться к Google Sheets...")
    from api.sheets import append_payment_to_sheet
    import traceback
    try:
        success, msg = await append_payment_to_sheet("18.09.2026", "Test Testyan", 5000, "n")
        if success:
            await message.answer("✅ Данные успешно добавлены в Google Sheets!")
        else:
            await message.answer(f"❌ Ошибка в Google Sheets:\n`{msg}`", parse_mode="Markdown")
    except Exception as e:
        await message.answer(f"❌ Техническая ошибка:\n`{traceback.format_exc()}`", parse_mode="Markdown")

@dp.message(Command("getusers"))
async def cmd_getusers(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
        
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    conn = await asyncpg.connect(POSTGRES_URL, ssl='require')
    rows = await conn.fetch("SELECT user_id, username, full_name FROM all_users ORDER BY full_name")
    await conn.close()
    
    if not rows:
        await message.answer(t("no_users", lang))
        return
        
    response = t("users_header", lang)
    for row in rows:
        user_display = row['full_name']
        if row['username']:
            user_display += f" (@{row['username']})"
        response += f"{user_display} - {row['user_id']}\n"
        
    if len(response) > 4000:
        response = response[:4000] + t("list_too_long", lang)
        
    await message.answer(response)

# Загрузка HTML файла с темами Lego
@dp.message(F.document)
async def process_html_upload(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    if not message.document.file_name.endswith('.html'):
        return
        
    lang = await get_user_language(message.from_user.id)
    await message.answer(t("html_upload_start", lang))
    file = await bot.get_file(message.document.file_id)
    file_bytes = BytesIO()
    await bot.download_file(file.file_path, file_bytes)
    html_content = file_bytes.getvalue().decode('utf-8')
    
    soup = BeautifulSoup(html_content, 'html.parser')
    rows = soup.select('table tbody tr')
    
    await ensure_db()
    conn = await asyncpg.connect(POSTGRES_URL, ssl='require')
    
    groups_added = 0
    themes_added = 0
    
    themes_to_insert = []
    
    for row in rows:
        tds = row.find_all('td')
        if len(tds) < 2:
            continue
        group_name = tds[0].get_text(strip=True)
        
        group_id = await conn.fetchval(
            "INSERT INTO lego_groups (name) VALUES ($1) ON CONFLICT (name) DO UPDATE SET name=EXCLUDED.name RETURNING id", 
            group_name
        )
        groups_added += 1
        
        await conn.execute("DELETE FROM lego_themes WHERE group_id = $1", group_id)
        
        lis = tds[1].find_all('li')
        for li in lis:
            theme_name = li.get_text(strip=True)
            themes_to_insert.append((group_id, theme_name))
            
    if themes_to_insert:
        await conn.executemany(
            "INSERT INTO lego_themes (group_id, name) VALUES ($1, $2)",
            themes_to_insert
        )
        themes_added = len(themes_to_insert)
            
    await conn.close()
    await message.answer(t("html_upload_success", lang, g=groups_added, t=themes_added))

@dp.message(Command("lego"))
async def cmd_lego(message: types.Message):
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    
    group_query = message.text.replace("/lego", "", 1).strip()
    if not group_query:
        await message.answer(t("lego_format", lang))
        return
        
    conn = await asyncpg.connect(POSTGRES_URL, ssl='require')
    
    # Ищем группу 
    groups = await conn.fetch("SELECT id, name FROM lego_groups WHERE name ILIKE $1 LIMIT 1", f"%{group_query}%")
    if not groups:
        await conn.close()
        await message.answer(t("lego_not_found", lang, group=group_query))
        return
        
    group_id = groups[0]['id']
    group_name = groups[0]['name']
    
    themes = await conn.fetch("SELECT name FROM lego_themes WHERE group_id = $1 ORDER BY name", group_id)
    await conn.close()
    
    if not themes:
        await message.answer(t("lego_no_themes", lang, group=group_name))
        return
        
    themes_list = "\n".join([f"- {t['name']}" for t in themes])
    prompt = t("lego_themes_list", lang, group=group_name, list=themes_list)
    
    # Лимит Telegram - 4096 символов.
    if len(prompt) > 4000:
        prompt = prompt[:4000] + t("lego_theme_prompt", lang)
        
    await message.answer(prompt, reply_markup=ForceReply(selective=True))

def is_theme_reply(message: types.Message) -> bool:
    if not message.reply_to_message or not message.reply_to_message.text:
        return False
    return "Հասանելի թեմաներ «" in message.reply_to_message.text or "Доступные темы для группы «" in message.reply_to_message.text

@dp.message(is_theme_reply)
async def process_theme_selection(message: types.Message):
        
    original_text = message.reply_to_message.text
    first_line = original_text.split('\n')[0]
    
    # Извлекаем имя группы из строки "Հասանելի թեմաներ «{group_name}» խմբի համար:"
    match_group = re.search(r'«(.*?)»', first_line)
    if not match_group:
        return
    group_name = match_group.group(1).strip()
    
    theme_choice = message.text.strip()
    
    await ensure_db()
    conn = await asyncpg.connect(POSTGRES_URL, ssl='require')
    
    await ensure_db()
    lang = await get_user_language(message.from_user.id)
    conn = await asyncpg.connect(POSTGRES_URL, ssl='require')
    
    group_id = await conn.fetchval("SELECT id FROM lego_groups WHERE name = $1", group_name)
    if not group_id:
        await conn.close()
        await message.answer(t("lego_err_group", lang))
        return
        
    deleted_id = await conn.fetchval(
        "DELETE FROM lego_themes WHERE group_id = $1 AND name ILIKE $2 RETURNING id",
        group_id, f"%{theme_choice}%"
    )
    
    await conn.close()
    
    if deleted_id:
        await message.answer(t("lego_theme_selected", lang, theme=theme_choice, group=group_name))
    else:
        await message.answer(t("lego_theme_invalid", lang, theme=theme_choice, group=group_name))

def extract_customer_id(text: str) -> int | None:
    text = text.strip()
    if not text:
        return None
        
    # Standalone digits (e.g. "8372")
    if text.isdigit():
        return int(text)
        
    # Explicit id parameter: id=8372 or ?id=8372 or &id=8372
    match_id = re.search(r'[?&]?id=(\d+)', text, re.IGNORECASE)
    if match_id:
        return int(match_id.group(1))
        
    # customer/view or lead/view path with ID: /customer/view?id=8372 or /lead/view?id=8372
    match_view = re.search(r'(?:customer|lead)/view.*?(\d+)', text, re.IGNORECASE)
    if match_view:
        return int(match_view.group(1))

    # Label pattern like "id: 8372", "id 8372", "#8372"
    match_label = re.search(r'(?:id|ID|#)[\s:=]*(\d+)', text)
    if match_label:
        return int(match_label.group(1))

    return None

def is_url_or_link(text: str) -> bool:
    t = text.lower()
    return 'http://' in t or 'https://' in t or 's20.online' in t or 'alfacrm' in t or 'customer/view' in t or 'lead/view' in t



@dp.callback_query(F.data.in_({"conf_yes", "conf_no"}))
async def process_confirm_prefix_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await callback.answer()
    if user_id in PROCESSING_USERS:
        return
    if user_id not in PENDING_PAYMENTS:
        await callback.message.edit_text("❌ Սեսիան ավարտվել է:")
        return
        
    pending = PENDING_PAYMENTS[user_id]
    if pending.get('state') != 'confirm_prefix':
        await callback.message.edit_text("❌ Սխալ կարգավիճակ:")
        return
        
    lang = await get_user_language(user_id)
    loc = await get_user_location(user_id)
    
    if callback.data == "conf_no":
        await callback.message.edit_text(t("payment_pending", lang), parse_mode="Markdown")
        pending['state'] = 'need_id'
        return
        
    # User clicked YES - consume pending payment immediately to prevent duplicate clicks
    PENDING_PAYMENTS.pop(user_id, None)
    PROCESSING_USERS.add(user_id)
    try:
        customer = pending['customer']
        new_name = apply_crm_prefix(customer.get('name', ''), loc['crm_prefix'])
        await update_alfacrm_customer_name(customer['id'], new_name)
        payer_name = customer.get('legal_name') or new_name
        if normalize_payment_method(pending['method_raw']) == 'c':
            await _prompt_transfer_date(
                callback.message, user_id, customer['id'], payer_name, new_name,
                pending['amount'], pending['method_raw'], pending['response_text'], lang, edit_existing=True
            )
            return
        processing_msg = await callback.message.edit_text(t("payment_processing", lang))
        await _execute_payment(callback.message, customer['id'], payer_name, new_name, pending['amount'], pending['method_raw'], pending['response_text'], loc, lang, processing_msg)
    finally:
        PROCESSING_USERS.discard(user_id)

def apply_crm_prefix(original_name: str, new_prefix: str) -> str:
    parts = original_name.split('|')
    # Keep only the last part if all previous parts are short (like prefixes)
    name_part = parts[-1].strip()
    for i in range(len(parts) - 1):
        if len(parts[i].strip()) > 15:
            if len(parts[0].strip()) <= 15:
                return f"{new_prefix} | {'|'.join(parts[1:]).strip()}"
            return f"{new_prefix} | {original_name.strip()}"
            
    # If all parts before the last are short, they are all prefixes. Remove them all.
    return f"{new_prefix} | {name_part}"

async def update_alfacrm_customer_name(customer_id: int, new_name: str):
    token = await get_alfacrm_token()
    if not token: return False
    
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    client = get_http_client()
    try:
        response = await client.post(
            f"https://robixlab.s20.online/v2api/1/customer/update?id={customer_id}",
            headers=headers,
            json={"name": new_name},
            timeout=5.0
        )
        return response.status_code == 200
    except Exception as e:
        print(f"Error updating customer name: {e}")
        return False

async def _get_recent_payment(dedup_key: str) -> dict | None:
    now = datetime.now().timestamp()
    mem = RECENT_PAYMENTS.get(dedup_key)
    if mem:
        age = now - mem.get("created_at", 0)
        if not mem.get("undone_at") and (mem.get("status") in ("undoing", "undo_partial") or (mem.get("status") == "processing" and age < 30) or (mem.get("status") == "completed" and age < 120)):
            return mem
    pool = await get_db_pool()
    if pool:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow("SELECT * FROM recent_payments WHERE dedup_key = $1", dedup_key)
                if row:
                    age = now - (row["created_at"] or 0)
                    if not row["undone_at"] and (row["status"] in ("undoing", "undo_partial") or (row["status"] == "processing" and age < 30) or (row["status"] == "completed" and age < 120)):
                        return dict(row)
        except Exception as e:
            print(f"Error checking recent_payments: {e}")
    return None

async def _save_recent_payment(dedup_key: str, customer_id: int, amount: int, method: str,
                               status: str, pay_id: str = "", sheet_row: int = None,
                               tab_name: str = "", response_text: str = "", owner_id: int = None,
                               location_code: str = "", executor_name: str = "", customer_name: str = "",
                               method_label: str = ""):
    now = datetime.now().timestamp()
    record = {
        "dedup_key": dedup_key,
        "customer_id": customer_id,
        "amount": amount,
        "method": method,
        "status": status,
        "pay_id": pay_id,
        "sheet_row": sheet_row,
        "tab_name": tab_name,
        "response_text": response_text,
        "created_at": now,
        "owner_id": owner_id, "location_code": location_code, "executor_name": executor_name,
        "customer_name": customer_name, "method_label": method_label,
    }
    RECENT_PAYMENTS[dedup_key] = record
    pool = await get_db_pool()
    if pool:
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO recent_payments
                       (dedup_key, customer_id, amount, method, status, pay_id, sheet_row, tab_name, response_text, created_at, owner_id, location_code, executor_name, customer_name, method_label)
                       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
                       ON CONFLICT (dedup_key) DO UPDATE SET
                           status = EXCLUDED.status,
                           pay_id = EXCLUDED.pay_id,
                           sheet_row = EXCLUDED.sheet_row,
                           tab_name = EXCLUDED.tab_name,
                           response_text = EXCLUDED.response_text,
                           created_at = EXCLUDED.created_at,
                           owner_id = COALESCE(EXCLUDED.owner_id, recent_payments.owner_id),
                           location_code = COALESCE(NULLIF(EXCLUDED.location_code,''), recent_payments.location_code),
                           executor_name = COALESCE(NULLIF(EXCLUDED.executor_name,''), recent_payments.executor_name),
                           customer_name = COALESCE(NULLIF(EXCLUDED.customer_name,''), recent_payments.customer_name),
                           method_label = COALESCE(NULLIF(EXCLUDED.method_label,''), recent_payments.method_label),
                           undone_at = NULL,
                           crm_undone = FALSE,
                           sheet_undone = FALSE,
                           undo_started_at = NULL""",
                    dedup_key, customer_id, amount, method, status, pay_id, sheet_row, tab_name or "", response_text, now,
                    owner_id, location_code or None, executor_name or None, customer_name or None, method_label or None
                )
        except Exception as e:
            print(f"Error saving recent_payments: {e}")

async def _delete_recent_payment(dedup_key: str = None, pay_id: str = None):
    if dedup_key:
        RECENT_PAYMENTS.pop(dedup_key, None)
    if pay_id:
        for k in [k for k, v in RECENT_PAYMENTS.items() if v.get("pay_id") == str(pay_id)]:
            RECENT_PAYMENTS.pop(k, None)
    pool = await get_db_pool()
    if pool:
        try:
            async with pool.acquire() as conn:
                if dedup_key:
                    await conn.execute("DELETE FROM recent_payments WHERE dedup_key = $1", dedup_key)
                if pay_id:
                    await conn.execute("DELETE FROM recent_payments WHERE pay_id = $1", str(pay_id))
        except Exception as e:
            print(f"Error deleting recent_payment: {e}")

async def _notify_payment_group(bot_instance, method_raw: str, text: str):
    if not GROUP_CHAT_ID or not bot_instance:
        return
    try:
        chat_id_int = int(GROUP_CHAT_ID)
        thread_id_int = get_payment_topic_thread_id(method_raw)
        await bot_instance.send_message(chat_id_int, text, message_thread_id=thread_id_int)
    except Exception as e:
        print(f"Failed to send payment notification to group: {e}")


async def _append_payment_to_sheet_serialized(date_str: str, customer_name: str, amount: int, method_raw: str,
                                              tab_name: str, transfer_source: str):
    pool = await get_db_pool()
    if not pool:
        return await append_payment_to_sheet(date_str, customer_name, amount, method_raw, tab_name=tab_name, transfer_source=transfer_source)
    async with pool.acquire() as conn:
        await conn.fetchval("SELECT pg_advisory_lock(hashtext($1))", tab_name or "default")
        try:
            return await append_payment_to_sheet(date_str, customer_name, amount, method_raw, tab_name=tab_name, transfer_source=transfer_source)
        finally:
            await conn.fetchval("SELECT pg_advisory_unlock(hashtext($1))", tab_name or "default")


async def record_payment_core(
    *,
    state_owner_id: int,
    executor_name: str,
    customer_id: int,
    payer_name: str,
    customer_name: str,
    amount_int: int,
    payment_method_raw: str,
    loc: dict,
    payment_date: Optional[str] = None,
    transfer_source: str = "",
    bot_instance=None,
) -> dict:
    """Shared payment execution logic for both Telegram bot and Mini App."""
    if not await user_can_access_location(state_owner_id, loc.get("code", "GN")):
        return {"status": "location_forbidden"}
    method_norm = normalize_payment_method(payment_method_raw)
    payment_method = PAYMENT_METHODS.get(method_norm, payment_method_raw)
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    effective_date = payment_date or datetime.now(tz).strftime("%d.%m.%Y")
    effective_source = (transfer_source or "").strip() if method_norm == 'c' else ""

    response_text = format_payment_group_text(
        executor_name=executor_name,
        customer_name=customer_name,
        amount_int=amount_int,
        payment_method=payment_method,
        payment_date=effective_date,
        method_raw=method_norm,
        transfer_source=effective_source,
    )
    dedup_key = f"{loc.get('code', 'GN')}:{state_owner_id}:{customer_id}:{amount_int}:{method_norm}"
    if method_norm == 'c':
        dedup_key = f"{dedup_key}:{effective_date}:{effective_source.casefold()}"

    existing = await _get_recent_payment(dedup_key)
    if existing:
        if existing.get("status") == "processing":
            return {"status": "duplicate_processing", "response_text": response_text, "dedup_key": dedup_key}
        elif existing.get("status") == "completed":
            saved_text = existing.get("response_text") or response_text
            LAST_PAYMENTS[state_owner_id] = {
                "pay_id": existing.get("pay_id"),
                "amount": amount_int,
                "name": customer_name,
                "method_raw": method_norm,
                "method_label": existing.get("method_label") or payment_method,
                "executor_name": existing.get("executor_name") or executor_name,
                "loc_code": existing.get("location_code") or loc.get("code", "GN"),
                "loc_name": loc.get("name", ""),
                "sheet_row": existing.get("sheet_row"),
                "tab_name": existing.get("tab_name") or loc.get("sheets_tab"),
                "dedup_key": dedup_key,
                "crm_undone": bool(existing.get("crm_undone")),
                "sheet_undone": bool(existing.get("sheet_undone")),
            }
            return {
                "status": "duplicate_completed",
                "response_text": saved_text,
                "pay_id": existing.get("pay_id"),
                "dedup_key": dedup_key,
            }

    await _save_recent_payment(dedup_key, customer_id, amount_int, method_norm, "processing", response_text=response_text,
                               owner_id=state_owner_id, location_code=loc.get("code", "GN"), executor_name=executor_name,
                               customer_name=customer_name, method_label=payment_method)

    success, error_msg_or_id = await asyncio.shield(
        create_alfacrm_payment(
            customer_id,
            amount_int,
            method_norm,
            payer_name,
            location_config=loc,
            document_date=effective_date,
        )
    )
    if not success:
        await _delete_recent_payment(dedup_key=dedup_key)
        return {"status": "crm_error", "error": error_msg_or_id}

    sheet_success, sheet_err = await asyncio.shield(
        _append_payment_to_sheet_serialized(
            effective_date,
            customer_name,
            amount_int,
            method_norm,
            tab_name=loc.get("sheets_tab"),
            transfer_source=effective_source,
        )
    )

    row_idx = None
    if sheet_success:
        row_match = re.search(r"row (\d+)", str(sheet_err))
        if row_match:
            row_idx = int(row_match.group(1))
    else:
        print(f"DDS payment append failed location={loc.get('code')}, payment_id={error_msg_or_id}: {sheet_err}")
        response_text += "\n\n⚠️ Alfa CRM-ում վճարումը գրանցվեց, սակայն ԴԴՍ-ում գրառումը չի հաստատվել։ Ստուգեք աղյուսակը։ / Платёж записан в Alfa CRM, но запись в ДДС не подтверждена. Проверьте таблицу."

    await _save_recent_payment(
        dedup_key, customer_id, amount_int, method_norm,
        "completed", pay_id=str(error_msg_or_id), sheet_row=row_idx,
        tab_name=loc.get("sheets_tab"), response_text=response_text,
        owner_id=state_owner_id, location_code=loc.get("code", "GN"), executor_name=executor_name,
        customer_name=customer_name, method_label=payment_method
    )

    last_pay_obj = {
        "pay_id": str(error_msg_or_id),
        "amount": amount_int,
        "name": customer_name,
        "method_raw": method_norm,
        "method_label": payment_method,
        "executor_name": executor_name,
        "loc_code": loc.get("code", "GN"),
        "loc_name": loc.get("name", ""),
        "sheet_row": row_idx,
        "tab_name": loc.get("sheets_tab"),
        "dedup_key": dedup_key,
    }
    LAST_PAYMENTS[state_owner_id] = last_pay_obj

    await _notify_payment_group(bot_instance, method_norm, response_text)

    return {
        "status": "ok",
        "pay_id": str(error_msg_or_id),
        "method_raw": method_norm,
        "method_label": payment_method,
        "effective_date": effective_date,
        "transfer_source": effective_source,
        "sheet_ok": sheet_success,
        "sheet_err": "" if sheet_success else str(sheet_err),
        "response_text": response_text,
        "last_payment": last_pay_obj,
    }


async def _execute_payment(message, customer_id, payer_name, customer_name, amount_int, payment_method_raw, response_text, loc, lang, processing_msg=None, payment_date: Optional[str] = None, transfer_source: str = ""):
    executor_name = EXECUTORS.get(message.chat.id, message.from_user.full_name)
    method_norm = normalize_payment_method(payment_method_raw)

    result = await record_payment_core(
        state_owner_id=message.chat.id,
        executor_name=executor_name,
        customer_id=customer_id,
        payer_name=payer_name,
        customer_name=customer_name,
        amount_int=amount_int,
        payment_method_raw=method_norm,
        loc=loc,
        payment_date=payment_date,
        transfer_source=transfer_source,
        bot_instance=message.bot,
    )

    st = result["status"]
    if st == "location_forbidden":
        msg = "Нет доступа к выбранному филиалу. Платёж не проведён." if lang != "hy" else "Դուք մուտք չունեք ընտրված մասնաճյուղ։ Վճարումը չի կատարվել։"
        if processing_msg:
            await processing_msg.edit_text(msg)
        else:
            await message.answer(msg)
        return
    if st == "duplicate_processing":
        wait_msg = (
            "⏳ Այս վճարումը արդեն մշակվում է, խնդրում ենք սպասել մի քանի վայրկյան..."
            if lang == "hy"
            else "⏳ Этот платёж уже обрабатывается, пожалуйста, подождите несколько секунд..."
        )
        if processing_msg:
            await processing_msg.edit_text(wait_msg)
        else:
            await message.answer(wait_msg)
        return
    if st == "duplicate_completed":
        saved_text = result["response_text"]
        if processing_msg:
            await processing_msg.edit_text(t("payment_success", lang, name=customer_name, text=saved_text))
        else:
            await message.answer(t("payment_success", lang, name=customer_name, text=saved_text))
        return
    if st == "crm_error":
        print(f"AlfaCRM payment failed user_id={message.chat.id}: {result['error']}")
        error_text = "Alfa CRM-ը չհաստատեց վճարումը։ Ստուգեք CRM-ում՝ կրկնելուց առաջ։" if lang == "hy" else "Alfa CRM не подтвердила платёж. Проверьте CRM перед повтором."
        if processing_msg:
            await processing_msg.edit_text(error_text)
        else:
            await message.answer(error_text)
        return

    payment_method = result["method_label"]
    final_text = result["response_text"]
    sheet_ok = result["sheet_ok"]
    sheet_err = result["sheet_err"]
    receipt_date = result["effective_date"] if method_norm == 'c' else None
    receipt_source = result["transfer_source"] if method_norm == 'c' else None

    if await is_kassa_widget_enabled(await get_db_pool()):
        webapp_url = get_kassa_webapp_url(loc.get("code", "GN")) if message.chat.type == "private" else None
        card_text, card_markup = render_payment_receipt_card(
            customer_name=customer_name,
            amount=amount_int,
            method_label=payment_method,
            executor_name=executor_name,
            loc_name=loc.get("name", ""),
            lang=lang,
            sheet_warning=("" if sheet_ok else ("ԴԴՍ-ում գրառումը չի հաստատվել։ Ստուգեք աղյուսակը։" if lang == "hy" else "Запись в ДДС не подтверждена. Проверьте таблицу.")),
            webapp_url=webapp_url,
            undone=False,
            payment_date=receipt_date,
            transfer_source=receipt_source,
        )
        sent_ok = False
        if processing_msg:
            sent_ok = await edit_card_message(API_TOKEN, message.chat.id, processing_msg.message_id, card_text, card_markup, get_http_client())
        if not sent_ok:
            sent_ok = await send_card_message(API_TOKEN, message.chat.id, card_text, card_markup, get_http_client())
        if sent_ok:
            return

    if processing_msg:
        await processing_msg.edit_text(t("payment_success", lang, name=customer_name, text=final_text))
    else:
        await message.answer(t("payment_success", lang, name=customer_name, text=final_text))


async def _perform_undo_payment(user_id: int, fallback_full_name: str, lang: str):
    """Shared undo logic for /undo, kw_undo inline button, and Mini App /api/webapp/kassa/undo."""
    last_pay = LAST_PAYMENTS.get(user_id)
    pool = await get_db_pool()
    if not last_pay and pool:
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM recent_payments WHERE owner_id=$1 AND status IN ('completed','undo_partial','undoing') AND undone_at IS NULL ORDER BY created_at DESC LIMIT 1", user_id)
            if row:
                last_pay = dict(row)
                last_pay.update({"pay_id": row["pay_id"], "amount": row["amount"], "name": row["customer_name"], "method_raw": row["method"], "executor_name": row["executor_name"], "loc_code": row["location_code"], "method_label": row["method_label"], "crm_undone": row["crm_undone"], "sheet_undone": row["sheet_undone"]})
                LAST_PAYMENTS[user_id] = last_pay
    if not last_pay:
        msg = "Нет платежа для отмены (или он уже был отменен)." if lang != 'hy' else "Չկա վճարում չեղարկելու համար (կամ արդեն չեղարկվել է):"
        return False, msg, None

    pay_id = last_pay.get("pay_id")
    if not pay_id:
        msg = "Ошибка: ID платежа не найден." if lang != 'hy' else "Սխալ՝ վճարման ID-ն չի գտնվել:"
        return False, msg, None
    if last_pay.get("loc_code") and last_pay["loc_code"] not in await get_allowed_locations(user_id):
        return False, ("У вас больше нет доступа к филиалу этого платежа." if lang != 'hy' else "Դուք այլևս մուտք չունեք այս վճարման մասնաճյուղ։"), None

    if pool and last_pay.get("dedup_key"):
        async with pool.acquire() as conn:
            claimed = await conn.execute("UPDATE recent_payments SET status='undoing', undo_started_at=NOW(), owner_id=$2 WHERE dedup_key=$1 AND (owner_id=$2 OR (owner_id IS NULL AND pay_id=$3)) AND undone_at IS NULL AND (status IN ('completed','undo_partial') OR (status='undoing' AND undo_started_at < NOW() - INTERVAL '5 minutes'))", last_pay["dedup_key"], user_id, str(pay_id))
        if not claimed.endswith(" 1"):
            return False, ("Операция отмены уже выполняется или завершена." if lang != 'hy' else "Չեղարկումն արդեն ընթացքի մեջ է կամ ավարտվել է։"), None

    success = bool(last_pay.get("crm_undone"))
    if not success:
        success, err = await delete_alfacrm_payment(pay_id)
        if success:
            last_pay["crm_undone"] = True
            if pool and last_pay.get("dedup_key"):
                async with pool.acquire() as conn:
                    await conn.execute("UPDATE recent_payments SET crm_undone=TRUE WHERE dedup_key=$1 AND owner_id=$2", last_pay["dedup_key"], user_id)

    if success:
        text = f"✅ Платеж ({last_pay['amount']} AMD для {last_pay['name']}) успешно удален/обнулен из Alfa CRM."
        if lang == 'hy':
            text = f"✅ Վճարումը ({last_pay['amount']} AMD {last_pay['name']}-ի համար) հաջողությամբ ջնջվել/զրոյացվել է Alfa CRM-ից:"
    else:
        print(f"AlfaCRM undo failed payment_id={pay_id}: {err}")
        text = "⚠️ Alfa CRM не подтвердила отмену. Не повторяйте операцию до проверки платежа."
        if lang == 'hy':
            text = "⚠️ Alfa CRM-ը չհաստատեց չեղարկումը։ Կրկնելուց առաջ ստուգեք վճարումը։"

    sheet_row = last_pay.get("sheet_row")
    tab_name = last_pay.get("tab_name")
    sheet_success = bool(last_pay.get("sheet_undone"))
    if sheet_row and not sheet_success:
        from api.sheets import update_payment_in_sheet_to_zero
        sheet_ok, sheet_msg = await update_payment_in_sheet_to_zero(sheet_row, tab_name)
        if sheet_ok:
            sheet_success = True
            last_pay["sheet_undone"] = True
            if pool and last_pay.get("dedup_key"):
                async with pool.acquire() as conn:
                    await conn.execute("UPDATE recent_payments SET sheet_undone=TRUE WHERE dedup_key=$1 AND owner_id=$2", last_pay["dedup_key"], user_id)
            text += "\n✅ В Google-таблице (ДДС) платеж обнулен." if lang != 'hy' else "\n✅ ԴԴՍ Google-աղյուսակում վճարումը զրոյացվել է:"
        else:
            print(f"DDS undo failed payment_id={pay_id}: {sheet_msg}")
            text += "\n⚠️ ДДС не подтвердил отмену. Проверьте строку вручную." if lang != 'hy' else "\n⚠️ ԴԴՍ-ը չհաստատեց չեղարկումը։ Ձեռքով ստուգեք տողը։"
    elif not sheet_row and not sheet_success:
        text += "\n⚠️ В Google-таблице (ДДС) платеж нужно удалить ВРУЧНУЮ!" if lang != 'hy' else "\n⚠️ ԴԴՍ Google-աղյուսակից վճարումը պետք է ջնջել ՁԵՌՔՈՎ:"

    fully_undone = success and sheet_success
    if GROUP_CHAT_ID and bot:
        try:
            executor_name = EXECUTORS.get(user_id, fallback_full_name)
            chat_id_int = int(GROUP_CHAT_ID)
            thread_id_int = get_payment_topic_thread_id(last_pay.get("method_raw", ""))
            group_msg = (f"🗑 **Отмена платежа**\n{executor_name} отменил(а) платеж:\n{last_pay['name']} | {last_pay['amount']}" if fully_undone else f"⚠️ **Отмена платежа не завершена**\n{executor_name}: {last_pay['name']} | {last_pay['amount']}\nТребуется сверка Alfa CRM и ДДС.")
            await bot.send_message(
                chat_id_int,
                group_msg,
                message_thread_id=thread_id_int
            )
        except Exception as e:
            print(f"Failed to send undo to group: {e}")

    if pool and last_pay.get("dedup_key"):
        async with pool.acquire() as conn:
            if fully_undone:
                await conn.execute("UPDATE recent_payments SET status='undone', undone_at=NOW(), undo_started_at=NULL WHERE dedup_key=$1 AND owner_id=$2", last_pay["dedup_key"], user_id)
            else:
                await conn.execute("UPDATE recent_payments SET status='undo_partial', undo_started_at=NULL WHERE dedup_key=$1 AND owner_id=$2", last_pay["dedup_key"], user_id)
    if fully_undone:
        LAST_PAYMENTS.pop(user_id, None)
        recent = RECENT_PAYMENTS.get(last_pay.get("dedup_key"))
        if recent:
            recent["status"] = "undone"
            recent["undone_at"] = datetime.now().timestamp()
    else:
        last_pay["undo_partial"] = True
        recent = RECENT_PAYMENTS.get(last_pay.get("dedup_key"))
        if recent:
            recent["status"] = "undo_partial"
    return fully_undone, text, last_pay


@dp.message(Command("undo"))
async def cmd_undo(message: types.Message):
    user_id = message.from_user.id
    if user_id not in KNOWN_USERS and user_id != ADMIN_ID:
        return
    await ensure_db()
    lang = await get_user_language(user_id)
    _, text, _ = await _perform_undo_payment(user_id, message.from_user.full_name, lang)
    await message.answer(text)


@dp.callback_query(F.data == "kw_undo")
async def callback_kw_undo(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in KNOWN_USERS and user_id != ADMIN_ID:
        await callback.answer()
        return
    await ensure_db()
    lang = await get_user_language(user_id)
    ok, text, undone_pay = await _perform_undo_payment(user_id, callback.from_user.full_name, lang)
    if not ok:
        await callback.answer(text, show_alert=True)
        return

    await callback.answer("🗑 Չեղարկված է" if lang == "hy" else "🗑 Платёж отменён")
    if undone_pay and callback.message:
        loc_code = undone_pay.get("loc_code", "GN")
        webapp_url = get_kassa_webapp_url(loc_code) if callback.message.chat.type == "private" else None
        card_text, card_markup = render_payment_receipt_card(
            customer_name=undone_pay.get("name", ""),
            amount=undone_pay.get("amount", 0),
            method_label=undone_pay.get("method_label", ""),
            executor_name=undone_pay.get("executor_name", EXECUTORS.get(user_id, "")),
            loc_name=undone_pay.get("loc_name", ""),
            lang=lang,
            webapp_url=webapp_url,
            undone=True,
        )
        await edit_card_message(API_TOKEN, callback.message.chat.id, callback.message.message_id, card_text, card_markup, get_http_client())
    if callback.message:
        await callback.message.answer(text)


@dp.callback_query(F.data == "kw_dds")
async def callback_kw_dds(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await ensure_db()
    loc = await get_user_location(user_id)
    if not await user_can_access_location(user_id, loc["code"]):
        await callback.answer("Нет доступа к этому филиалу", show_alert=True)
        return
    lang = await get_user_language(user_id)
    tab_name = loc.get("sheets_tab")
    if not tab_name:
        await callback.answer("Вкладка ДДС не настроена", show_alert=True)
        return
    success, val = await get_last_h_value(tab_name)
    if not success:
        print(f"DDS balance read failed location={loc['code']}: {val}")
        await callback.answer("❌ Не удалось получить остаток из ДДС.", show_alert=True)
        return
    msg = f"📊 {loc['name']} (ԴԴՍ): {val} AMD" if lang == "hy" else f"📊 {loc['name']} (по ДДС): {val} AMD"
    await callback.answer(msg, show_alert=True)


@dp.callback_query(F.data == "kw_cancel")
async def callback_kw_cancel(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await ensure_db()
    lang = await get_user_language(user_id)
    PENDING_PAYMENTS.pop(user_id, None)
    await callback.answer("❌ Չեղարկված է" if lang == "hy" else "❌ Отменено")
    if callback.message:
        try:
            await callback.message.edit_text("❌ Վճարումը չեղարկված է։" if lang == "hy" else "❌ Платёж отменён.")
        except Exception:
            pass


async def _prompt_transfer_date(
    target_message,
    user_id: int,
    customer_id: int,
    payer_name: str,
    customer_name: str,
    amount_int: int,
    method_raw: str,
    response_text: str,
    lang: str,
    edit_existing: bool = False,
):
    """Ask user for transfer date (only for card transfers 'c')."""
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    now = datetime.now(tz)
    today_str = now.strftime("%d.%m.%Y")
    yesterday_str = (now - timedelta(days=1)).strftime("%d.%m.%Y")

    PENDING_PAYMENTS[user_id] = {
        "state": "need_transfer_date",
        "customer_id": customer_id,
        "payer_name": payer_name,
        "customer_name": customer_name,
        "amount": amount_int,
        "method_raw": normalize_payment_method(method_raw),
        "response_text": response_text,
    }

    if await is_kassa_widget_enabled(await get_db_pool()):
        card_text, card_markup = render_transfer_date_card(
            customer_name=customer_name,
            amount=amount_int,
            today_str=today_str,
            yesterday_str=yesterday_str,
            lang=lang,
        )
        if edit_existing and target_message:
            ok = await edit_card_message(API_TOKEN, target_message.chat.id, target_message.message_id, card_text, card_markup, get_http_client())
            if ok:
                return
        ok = await send_card_message(API_TOKEN, target_message.chat.id, card_text, card_markup, get_http_client())
        if ok:
            return

    prompt_text = t(
        "transfer_date_prompt",
        lang,
        name=customer_name,
        amount=amount_int,
        example=today_str[:5],
        example_full=today_str,
    )
    builder = InlineKeyboardBuilder()
    builder.button(text=f"📅 {'Այսօր' if lang == 'hy' else 'Сегодня'} ({today_str[:5]})", callback_data="kw_tdate:today")
    builder.button(text=f"🗓 {'Երեկ' if lang == 'hy' else 'Вчера'} ({yesterday_str[:5]})", callback_data="kw_tdate:yesterday")
    builder.button(text="❌ Չեղարկել" if lang == "hy" else "❌ Отмена", callback_data="kw_cancel")
    builder.adjust(2, 1)
    if edit_existing and target_message:
        try:
            await target_message.edit_text(prompt_text, parse_mode="Markdown", reply_markup=builder.as_markup())
            return
        except Exception:
            pass
    await target_message.answer(prompt_text, parse_mode="Markdown", reply_markup=builder.as_markup())


async def _prompt_transfer_source(
    target_message,
    user_id: int,
    pending_data: dict,
    payment_date: str,
    lang: str,
    edit_existing: bool = False,
):
    """Ask user where the card transfer came from (presets or custom text)."""
    PENDING_PAYMENTS[user_id] = {
        "state": "need_transfer_source",
        "customer_id": pending_data["customer_id"],
        "payer_name": pending_data["payer_name"],
        "customer_name": pending_data["customer_name"],
        "amount": pending_data["amount"],
        "method_raw": pending_data["method_raw"],
        "response_text": pending_data["response_text"],
        "payment_date": payment_date,
    }

    if await is_kassa_widget_enabled(await get_db_pool()):
        card_text, card_markup = render_transfer_source_card(
            customer_name=pending_data["customer_name"],
            amount=pending_data["amount"],
            payment_date=payment_date,
            sources=TRANSFER_SOURCES,
            lang=lang,
        )
        if edit_existing and target_message:
            ok = await edit_card_message(API_TOKEN, target_message.chat.id, target_message.message_id, card_text, card_markup, get_http_client())
            if ok:
                return
        ok = await send_card_message(API_TOKEN, target_message.chat.id, card_text, card_markup, get_http_client())
        if ok:
            return

    prompt_text = t(
        "transfer_source_prompt",
        lang,
        name=pending_data["customer_name"],
        amount=pending_data["amount"],
        date=payment_date,
    )
    builder = InlineKeyboardBuilder()
    for idx, src in enumerate(TRANSFER_SOURCES):
        builder.button(text=src, callback_data=f"kw_tsrc:{idx}")
    builder.button(text="✍️ Այլ" if lang == "hy" else "✍️ Другое", callback_data="kw_tsrc:custom")
    builder.button(text="❌ Չեղարկել" if lang == "hy" else "❌ Отмена", callback_data="kw_cancel")
    builder.adjust(2, 2, 1, 1)
    if edit_existing and target_message:
        try:
            await target_message.edit_text(prompt_text, parse_mode="Markdown", reply_markup=builder.as_markup())
            return
        except Exception:
            pass
    await target_message.answer(prompt_text, parse_mode="Markdown", reply_markup=builder.as_markup())


@dp.callback_query(F.data.startswith("kw_tdate:"))
async def callback_kw_transfer_date(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await ensure_db()
    lang = await get_user_language(user_id)

    if user_id in PROCESSING_USERS:
        await callback.answer()
        return

    pending = PENDING_PAYMENTS.get(user_id)
    if not pending or pending.get("state") != "need_transfer_date":
        await callback.answer("❌ Сессия устарела" if lang != "hy" else "❌ Սեսիան ավարտվել է", show_alert=True)
        return

    choice = callback.data.split(":", 1)[1]
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    now = datetime.now(tz)
    if choice == "yesterday":
        selected_date = (now - timedelta(days=1)).strftime("%d.%m.%Y")
    else:
        selected_date = now.strftime("%d.%m.%Y")

    await callback.answer(f"📅 {selected_date}")
    await _prompt_transfer_source(
        callback.message,
        user_id,
        pending,
        selected_date,
        lang,
        edit_existing=True,
    )


@dp.callback_query(F.data.startswith("kw_tsrc:"))
async def callback_kw_transfer_source(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await ensure_db()
    lang = await get_user_language(user_id)
    loc = await get_user_location(user_id)

    if user_id in PROCESSING_USERS:
        await callback.answer()
        return

    pending = PENDING_PAYMENTS.get(user_id)
    if not pending or pending.get("state") not in ("need_transfer_source", "need_transfer_source_custom"):
        await callback.answer("❌ Сессия устарела" if lang != "hy" else "❌ Սեսիան ավարտվել է", show_alert=True)
        return

    choice = callback.data.split(":", 1)[1]
    if choice == "custom":
        pending["state"] = "need_transfer_source_custom"
        await callback.answer()
        cancel_kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ Չեղարկել" if lang == "hy" else "❌ Отмена", callback_data="kw_cancel")
        ]])
        custom_prompt = t("transfer_source_custom_prompt", lang)
        if callback.message:
            try:
                await callback.message.edit_text(custom_prompt, reply_markup=cancel_kb)
                return
            except Exception:
                await callback.message.answer(custom_prompt, reply_markup=cancel_kb)
        return

    try:
        idx = int(choice)
        source_name = TRANSFER_SOURCES[idx]
    except (ValueError, IndexError):
        await callback.answer()
        return

    await callback.answer(f"🏦 {source_name}")
    PENDING_PAYMENTS.pop(user_id, None)
    PROCESSING_USERS.add(user_id)
    try:
        processing_msg = None
        if callback.message:
            try:
                processing_msg = await callback.message.edit_text(t("payment_processing", lang))
            except Exception:
                processing_msg = await callback.message.answer(t("payment_processing", lang))
        await _execute_payment(
            callback.message,
            pending["customer_id"],
            pending["payer_name"],
            pending["customer_name"],
            pending["amount"],
            pending["method_raw"],
            pending["response_text"],
            loc,
            lang,
            processing_msg,
            payment_date=pending["payment_date"],
            transfer_source=source_name,
        )
    finally:
        PROCESSING_USERS.discard(user_id)


@dp.callback_query(F.data.startswith("kw_sel:"))
async def callback_kw_select_candidate(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await ensure_db()
    lang = await get_user_language(user_id)
    loc = await get_user_location(user_id)

    if user_id in PROCESSING_USERS:
        await callback.answer()
        return
    pending = PENDING_PAYMENTS.get(user_id)
    if not pending or pending.get("state") != "select_multiple":
        await callback.answer("❌ Сессия устарела" if lang != "hy" else "❌ Սեսիան ավարտվել է", show_alert=True)
        return

    try:
        idx = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer()
        return

    candidates = pending.get("candidates") or []
    if not (0 <= idx < len(candidates)):
        await callback.answer()
        return

    await callback.answer()
    customer = candidates[idx]
    customer_name = customer.get("name", "")
    customer_id = customer.get("id")

    is_valid_loc = False
    if check_crm_prefix(customer_name, loc["crm_prefix"]):
        is_valid_loc = True
    else:
        valid_rooms = [v for v in loc["rooms"].values() if v is not None]
        is_valid_loc = await check_customer_rooms(customer_id, valid_rooms=valid_rooms)

    if not is_valid_loc:
        pending["state"] = "confirm_prefix"
        pending["customer"] = customer
        method_label = PAYMENT_METHODS.get(pending["method_raw"], pending["method_raw"])
        card_text, card_markup = render_confirm_prefix_card(
            customer_name=customer_name,
            crm_prefix=loc["crm_prefix"],
            amount=pending["amount"],
            method_label=method_label,
            lang=lang,
        )
        if callback.message:
            ok = await edit_card_message(API_TOKEN, callback.message.chat.id, callback.message.message_id, card_text, card_markup, get_http_client())
            if not ok:
                await send_card_message(API_TOKEN, callback.message.chat.id, card_text, card_markup, get_http_client())
        return

    PENDING_PAYMENTS.pop(user_id, None)
    PROCESSING_USERS.add(user_id)
    try:
        payer_name = customer.get("legal_name") or customer_name
        if normalize_payment_method(pending["method_raw"]) == 'c':
            await _prompt_transfer_date(
                callback.message, user_id, customer_id, payer_name, customer_name,
                pending["amount"], pending["method_raw"], pending["response_text"], lang, edit_existing=True
            )
            return
        processing_msg = None
        if callback.message:
            try:
                processing_msg = await callback.message.edit_text(t("payment_processing", lang))
            except Exception:
                processing_msg = await callback.message.answer(t("payment_processing", lang))
        await _execute_payment(
            callback.message,
            customer_id,
            payer_name,
            customer_name,
            pending["amount"],
            pending["method_raw"],
            pending["response_text"],
            loc,
            lang,
            processing_msg,
        )
    finally:
        PROCESSING_USERS.discard(user_id)


@dp.message(Command("kassa"))
async def cmd_kassa(message: types.Message):
    await ensure_db()
    user_id = message.from_user.id
    lang = await get_user_language(user_id)
    if user_id not in EXECUTORS:
        await message.answer(t("unreg_user", lang))
        return
    loc = await get_user_location(user_id)
    if not await user_can_access_location(user_id, loc["code"]):
        await message.answer("Нет доступа к этому филиалу. Обратитесь к администратору.")
        return
    executor_name = EXECUTORS.get(user_id, message.from_user.full_name)
    last_pay = LAST_PAYMENTS.get(user_id)
    webapp_url = get_kassa_webapp_url(loc["code"]) if message.chat.type == "private" else None
    text, markup = render_kassa_hub_card(loc["name"], executor_name, lang=lang, last_payment=last_pay, webapp_url=webapp_url)
    await send_card_message(API_TOKEN, message.chat.id, text, markup, get_http_client())


@dp.message(Command("kassawidget"))
async def cmd_kassawidget(message: types.Message):
    """Admin-only toggle for interactive kassa/payments widget (instant rollback to classic flow)."""
    await ensure_db()
    if message.from_user.id != ADMIN_ID:
        return

    args = message.text.replace("/kassawidget", "", 1).strip().lower()
    pool = await get_db_pool()
    env_override = _env_kassa_widget_override()

    if args in ("on", "1", "true", "enable"):
        await set_kassa_widget_enabled(pool, True)
        note = "\n⚠️ Внимание: в Vercel задана переменная `KASSA_WIDGET_ENABLED`, она имеет приоритет." if env_override is not None else ""
        await message.answer(f"✅ Интерактивный интерфейс кассы и платежей **включён**.{note}", parse_mode="Markdown")
        return
    if args in ("off", "0", "false", "disable", "rollback"):
        await set_kassa_widget_enabled(pool, False)
        note = "\n⚠️ Внимание: в Vercel задана переменная `KASSA_WIDGET_ENABLED`, она имеет приоритет." if env_override is not None else ""
        await message.answer(f"↩️ Виджет кассы **отключён** — платежи, `/rc`, `/check` и `/undo` возвращены к классическому виду.{note}", parse_mode="Markdown")
        return

    enabled = await is_kassa_widget_enabled(pool)
    status_str = "🟢 **Включён** (интерактивные карточки + Mini App)" if enabled else "🔴 **Отключён** (классический текстовый режим)"
    env_note = f"\n⚙️ Переопределено через `KASSA_WIDGET_ENABLED={os.getenv('KASSA_WIDGET_ENABLED')}`" if env_override is not None else ""

    builder = InlineKeyboardBuilder()
    builder.button(text="🟢 Включить виджет кассы", callback_data="kw_toggle_on")
    builder.button(text="↩️ Откатить (классика)", callback_data="kw_toggle_off")
    builder.adjust(2)
    await message.answer(
        f"💳 **Интерфейс Кассы и Платежей**\nСтатус: {status_str}{env_note}\n\nБыстрые команды: `/kassawidget on` / `/kassawidget off`",
        parse_mode="Markdown",
        reply_markup=builder.as_markup(),
    )


@dp.callback_query(F.data.in_({"kw_toggle_on", "kw_toggle_off"}))
async def callback_kassawidget_toggle(callback: types.CallbackQuery):
    await ensure_db()
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    enable = (callback.data == "kw_toggle_on")
    await set_kassa_widget_enabled(await get_db_pool(), enable)
    await callback.answer("✅ Включено" if enable else "↩️ Откачено на классический вид")

    env_override = _env_kassa_widget_override()
    status_str = "🟢 **Включён** (интерактивные карточки + Mini App)" if enable else "🔴 **Отключён** (классический текстовый режим)"
    env_note = f"\n⚙️ Переопределено через `KASSA_WIDGET_ENABLED={os.getenv('KASSA_WIDGET_ENABLED')}`" if env_override is not None else ""

    builder = InlineKeyboardBuilder()
    builder.button(text="🟢 Включить виджет кассы", callback_data="kw_toggle_on")
    builder.button(text="↩️ Откатить (классика)", callback_data="kw_toggle_off")
    builder.adjust(2)
    try:
        await callback.message.edit_text(
            f"💳 **Интерфейс Кассы и Платежей**\nСтатус: {status_str}{env_note}\n\nБыстрые команды: `/kassawidget on` / `/kassawidget off`",
            parse_mode="Markdown",
            reply_markup=builder.as_markup(),
        )
    except Exception:
        pass


@dp.callback_query(F.data.startswith("confirm_prefix_"))
async def callback_confirm_prefix(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await callback.answer()
    if user_id in PROCESSING_USERS:
        return
    if user_id not in PENDING_PAYMENTS:
        await callback.message.edit_text("Сессия истекла / Session expired.")
        return
        
    pending = PENDING_PAYMENTS[user_id]
    if pending.get('state') != 'confirm_prefix':
        await callback.message.edit_text("Неверное состояние / Invalid state.")
        return
        
    ans = callback.data.split("_")[-1]
    
    await ensure_db()
    loc  = await get_user_location(user_id)
    lang = await get_user_language(user_id)
    if not await user_can_access_location(user_id, loc["code"]):
        PENDING_PAYMENTS.pop(user_id, None)
        await callback.message.edit_text("Нет доступа к этому филиалу. Обратитесь к администратору.")
        return
    
    if ans == "yes":
        PENDING_PAYMENTS.pop(user_id, None)
        PROCESSING_USERS.add(user_id)
        try:
            customer = pending['customer']
            await callback.message.edit_text(callback.message.text + "\n\n✅ " + ("Հաստատված է" if lang=='hy' else "Подтверждено"))
            original_name = customer.get('name', '')
            new_name = apply_crm_prefix(original_name, loc['crm_prefix'])
            renamed = await update_alfacrm_customer_name(customer['id'], new_name)
            if not renamed:
                await callback.message.answer("Չհաջողվեց թարմացնել աշակերտի մասնաճյուղը Alfa CRM-ում։ Վճարումը չի կատարվել։" if lang == "hy" else "Не удалось обновить филиал ученика в Alfa CRM. Платёж не проведён.")
                return
            payer_name = customer.get('legal_name') or new_name
            if normalize_payment_method(pending['method_raw']) == 'c':
                await _prompt_transfer_date(
                    callback.message, user_id, customer['id'], payer_name, new_name,
                    pending['amount'], pending['method_raw'], pending['response_text'], lang, edit_existing=False
                )
                return
            processing_msg = await callback.message.answer(t("payment_processing", lang))
            await _execute_payment(callback.message, customer['id'], payer_name, new_name, pending['amount'], pending['method_raw'], pending['response_text'], loc, lang, processing_msg)
        finally:
            PROCESSING_USERS.discard(user_id)
    else:
        await callback.message.edit_text(callback.message.text + "\n\n❌ " + ("Մերժված է" if lang=='hy' else "Отклонено"))
        await callback.message.answer(t("payment_pending", lang), parse_mode="Markdown")
        pending['state'] = 'need_id'


@dp.message(Command("setrole"))
async def cmd_setrole(message: types.Message):
    if message.from_user.id != 1472817960:
        return
    parts = message.text.split()
    if len(parts) != 3:
        await message.answer("Формат: /setrole <user_id> <role>")
        return
    try:
        target_id = int(parts[1])
    except:
        await message.answer("Неверный user_id")
        return
        
    role = parts[2]
    await ensure_db()
    
    if target_id not in EXECUTORS:
        await message.answer("Этот пользователь не зарегистрирован как менеджер.")
        return
        
    conn = await asyncpg.connect(POSTGRES_URL)
    try:
        await conn.execute("UPDATE executors SET role = $1 WHERE user_id = $2", role, target_id)
        EXECUTOR_ROLES[target_id] = role
        await message.answer(f"Роль пользователя {EXECUTORS[target_id]} (ID: {target_id}) обновлена на '{role}'.")
    except Exception as e:
        await message.answer(f"Ошибка БД: {e}")
    finally:
        await conn.close()

@dp.message(Command("allowbranch"))
async def cmd_allowbranch(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await ensure_db()
    parts = message.text.split()
    if len(parts) != 3:
        await message.answer("Формат: /allowbranch <user_id> <GN|K|S>")
        return
    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("Некорректный user_id")
        return
    code = parts[2].upper()
    if code not in LOCATIONS:
        await message.answer("Неизвестный филиал. Используйте GN, K или S.")
        return
    try:
        await allow_user_location(target_id, code)
    except Exception as e:
        await message.answer(f"Не удалось обновить доступ: {e}")
        return
    await message.answer(f"Доступ к филиалу {LOCATIONS[code]['name']} выдан пользователю {target_id}.")

@dp.message(Command("allowuser"))
async def cmd_allowuser(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await ensure_db()
    parts = message.text.split()
    if len(parts) != 2:
        await message.answer("Формат: /allowuser <user_id>")
        return
    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("Некорректный user_id")
        return
    pool = await get_db_pool()
    if not pool:
        await message.answer("База данных временно недоступна.")
        return
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO authorized_executors(user_id, granted_by) VALUES($1,$2) ON CONFLICT DO NOTHING", target_id, ADMIN_ID)
    AUTHORIZED_EXECUTORS.add(target_id)
    await message.answer(f"Пользователь {target_id} теперь может зарегистрироваться. Назначьте ему филиалы командой /allowbranch.")

@dp.message(Command("denyuser"))
async def cmd_denyuser(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await ensure_db()
    parts = message.text.split()
    if len(parts) != 2:
        await message.answer("Формат: /denyuser <user_id>")
        return
    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("Некорректный user_id")
        return
    if target_id == ADMIN_ID:
        await message.answer("Нельзя отозвать доступ у администратора.")
        return
    pool = await get_db_pool()
    if not pool:
        await message.answer("База данных временно недоступна.")
        return
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM authorized_executors WHERE user_id=$1", target_id)
        await conn.execute("DELETE FROM user_allowed_locations WHERE user_id=$1", target_id)
        await conn.execute("DELETE FROM user_settings WHERE user_id=$1", target_id)
        await conn.execute("DELETE FROM executors WHERE user_id=$1", target_id)
    AUTHORIZED_EXECUTORS.discard(target_id)
    EXECUTORS.pop(target_id, None)
    EXECUTOR_ROLES.pop(target_id, None)
    USER_SETTINGS.pop(target_id, None)
    await message.answer(f"Доступ пользователя {target_id} отозван.")

@dp.message(Command("denybranch"))
async def cmd_denybranch(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await ensure_db()
    parts = message.text.split()
    if len(parts) != 3:
        await message.answer("Формат: /denybranch <user_id> <GN|K|S>")
        return
    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("Некорректный user_id")
        return
    code = parts[2].upper()
    if code not in LOCATIONS:
        await message.answer("Неизвестный филиал. Используйте GN, K или S.")
        return
    allowed = await get_allowed_locations(target_id)
    if code not in allowed:
        await message.answer("У пользователя нет доступа к этому филиалу.")
        return
    try:
        await allow_user_location(target_id, code, allowed=False)
    except Exception as e:
        await message.answer(f"Не удалось обновить доступ: {e}")
        return
    await message.answer(f"Доступ к филиалу {LOCATIONS[code]['name']} отозван у пользователя {target_id}.")

@dp.message(Command("roles"))
async def cmd_roles(message: types.Message):
    if message.from_user.id != 1472817960:
        return
    await ensure_db()
    if not EXECUTORS:
        await message.answer("Нет зарегистрированных пользователей.")
        return
        
    lines = ["Список пользователей и ролей:"]
    for uid, name in EXECUTORS.items():
        role = EXECUTOR_ROLES.get(uid, 'manager')
        lines.append(f"ID: <code>{uid}</code> | {name} | Роль: <b>{role}</b>")
    await message.answer("\n".join(lines), parse_mode="HTML")



PENDING_UPDATES = {}

@dp.message(Command("sendupdate"))
async def cmd_sendupdate(message: types.Message):
    if message.from_user.id != 1472817960:
        return
        
    ru_text = (
        "⚡️ <b>Обновление бота v4.0.0: «Перевод на карту»!</b>\n\n"
        "Мы добавили новый способ оплаты — <b>Перевод на карту</b> — в бот и в приложение Кассы (Mini App):\n\n"
        "1️⃣ <b>Новый маркер оплаты в чате:</b>\n"
        "• Напишите платёж как обычно, указав в конце букву <code>c</code> (также поддерживаются <code>с</code> и <code>ց</code> в любом регистре):\n"
        "  <i>Пример:</i> <code>Aram Grigoryan 50000 c</code>\n"
        "• Оплаты наличными (<code>n</code>) и через терминал (<code>b.n</code>) работают как раньше — без лишних шагов.\n\n"
        "2️⃣ <b>Дата перевода и источник (откуда перевод):</b>\n"
        "• Только при оплате <b>переводом на карту</b> бот дополнительно попросит:\n"
        "  — <b>Дату перевода:</b> кнопки <b>📅 Сегодня</b> / <b>🗓 Вчера</b> или ввод вручную (<code>ДД.ММ</code> / <code>ДД.ММ.ГГГГ</code>).\n"
        "  — <b>Откуда был перевод:</b> <code>RocketLine</code>, <code>Ameria Credit</code>, <code>IDbank transfer</code>, <code>AmeriaTransfer</code> или кнопка <b>✍️ Другое</b> (можно написать свой вариант вручную).\n"
        "• В <b>Alfa CRM</b> платёж запишется выбранной датой на счёт «На карту», а в <b>ДДС</b> — в безналичный приход (колонка <code>I</code>) с пометкой <code>Перевод на карту (источник)</code> в колонке <code>L</code>.\n\n"
        "3️⃣ <b>Отдельный топик для переводов:</b>\n"
        "• Уведомления о переводах на карту (с датой, источником, именем, суммой и типом оплаты) автоматически отправляются в отдельный топик переводов в группе.\n\n"
        "4️⃣ <b>Обновление Mini App (<code>/kassa</code>):</b>\n"
        "• В форме оплаты появилась кнопка <b>📲 Перевод на карту (c)</b>.\n"
        "• Выбор даты (<b>Сегодня / Вчера</b>) и источника перевода (включая поле <b>Другое...</b>) появляется автоматически только при выборе этого способа оплаты.\n\n"
        "<i>Если заметите какие-либо проблемы, сразу сообщайте нашему любимому Араму. Приятной работы!</i>"
    )
    hy_text = (
        "⚡️ <b>Բոտի թարմացում v4.0.0․ «Քարտային փոխանցում»</b>\n\n"
        "Ավելացրել ենք վճարման նոր եղանակ՝ <b>Քարտային փոխանցում (Перевод на карту)</b>՝ բոտում և Դրամարկղի հավելվածում (Mini App).\n\n"
        "1️⃣ <b>Վճարման նոր նշան չատում.</b>\n"
        "• Գրեք վճարումը սովորական ձևաչափով՝ վերջում նշելով <code>c</code> տառը (ընդունվում են նաև <code>ց</code> և <code>с</code> ցանկացած ռեգիստրով).\n"
        "  <i>Օրինակ՝</i> <code>Aram Grigoryan 50000 c</code>\n"
        "• Կանխիկ (<code>n</code>) և տերմինալով (<code>b.n</code>) վճարումներն աշխատում են ինչպես նախկինում՝ առանց լրացուցիչ քայլերի:\n\n"
        "2️⃣ <b>Փոխանցման ամսաթիվ և աղբյուր (որտեղից է փոխանցումը).</b>\n"
        "• Միայն <b>քարտային փոխանցման</b> դեպքում բոտը լրացուցիչ կհարցնի՝\n"
        "  — <b>Փոխանցման ամսաթիվը՝</b> <b>📅 Այսօր</b> / <b>🗓 Երեկ</b> կոճակները կամ ձեռքով մուտքագրում (<code>ՕՕ.ԱԱ</code> / <code>ՕՕ.ԱԱ.ՏՏՏՏ</code>):\n"
        "  — <b>Որտեղից է փոխանցումը՝</b> <code>RocketLine</code>, <code>Ameria Credit</code>, <code>IDbank transfer</code>, <code>AmeriaTransfer</code> կամ <b>✍️ Այլ</b> (կարող եք գրել ձեռքով):\n"
        "• <b>Alfa CRM</b>-ում վճարումը կգրանցվի ընտրված ամսաթվով («На карту» հաշվին), իսկ <b>ԴԴՍ</b> աղյուսակում՝ անկանխիկ մուտք (<code>I</code> սյունակ) և <code>L</code> սյունակում՝ <code>Перевод на карту (աղբյուր)</code> նշումով:\n\n"
        "3️⃣ <b>Առանձին թեմա փոխանցումների համար.</b>\n"
        "• Քարտային փոխանցումների ծանուցումները (ամսաթվով, աղբյուրով, անունով, գումարով և եղանակով) ավտոմատ ուղարկվում են խմբի առանձին փոխանցումների թեմա (topic):\n\n"
        "4️⃣ <b>Mini App-ի թարմացում (<code>/kassa</code>).</b>\n"
        "• Վճարման ձևում ավելացել է <b>📲 Քարտային փոխանցում (c)</b> կոճակը:\n"
        "• Ամսաթվի (<b>Այսօր / Երեկ</b>) և փոխանցման աղբյուրի ընտրությունը (ներառյալ <b>Այլ...</b> դաշտը) բացվում է ավտոմատ՝ միայն այս եղանակն ընտրելիս:\n\n"
        "<i>Եթե նկատեք որևէ խնդիր, անմիջապես տեղեկացրեք մեր բոլորի կողմից սիրելի Արամին։ Բարի աշխատանք։</i>"
    )
    
    PENDING_UPDATES[message.from_user.id] = {"ru": ru_text, "hy": hy_text}
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Отправить всем", callback_data="broadcast_yes"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast_no")
        ]
    ])
    
    preview_msg = "<b>Вот так выглядит текст (Русский):</b>\n\n" + ru_text + "\n\n<b>Вот так выглядит текст (Армянский):</b>\n\n" + hy_text + "\n\n<i>Отправить это сообщение всем пользователям?</i>"
    await message.answer(preview_msg, parse_mode="HTML", reply_markup=keyboard)

@dp.callback_query(F.data.in_({"broadcast_yes", "broadcast_no"}))
async def callback_broadcast(callback: types.CallbackQuery):
    if callback.from_user.id != 1472817960:
        return
        
    ans = callback.data.split("_")[1]
    if ans == "no":
        await callback.message.edit_text("❌ Рассылка отменена.")
        PENDING_UPDATES.pop(callback.from_user.id, None)
        return
        
    data = PENDING_UPDATES.get(callback.from_user.id)
    if not data:
        await callback.message.edit_text("❌ Сессия устарела.")
        return
        
    await callback.message.edit_text("✅ Рассылка запущена...")
    await ensure_db()
    count = 0
    for uid in EXECUTORS:
        try:
            lang = await get_user_language(uid)
            text = data["hy"] if lang == "hy" else data["ru"]
            await bot.send_message(uid, text, parse_mode="HTML")
            count += 1
        except Exception as e:
            print(f"Failed to send update to {uid}: {e}")
            
    await callback.message.reply(f"✅ Уведомление об обновлении успешно разослано {count} пользователям!")
    PENDING_UPDATES.pop(callback.from_user.id, None)



@dp.message(Command("rc"))
async def cmd_rc(message: types.Message):
    user_id = message.from_user.id
    if user_id not in EXECUTORS:
        await ensure_db()
        lang = await get_user_language(user_id)
        await message.answer(t("unreg_user", lang))
        return

    await ensure_db()
    loc = await get_user_location(user_id)
    if not await user_can_access_location(user_id, loc["code"]):
        await message.answer("Нет доступа к этому филиалу. Обратитесь к администратору.")
        return
    lang = await get_user_language(user_id)
    widget_on = await is_kassa_widget_enabled(await get_db_pool())

    parts = message.text.split(" ", 2)
    if len(parts) < 3:
        if widget_on:
            executor_name = EXECUTORS.get(user_id, message.from_user.full_name)
            webapp_url = get_kassa_webapp_url(loc["code"], tab="rc") if message.chat.type == "private" else None
            text, markup = render_kassa_hub_card(loc["name"], executor_name, lang=lang, last_payment=LAST_PAYMENTS.get(user_id), webapp_url=webapp_url)
            await send_card_message(API_TOKEN, message.chat.id, text, markup, get_http_client())
            return
        await message.answer("Формат: /rc [сумма] [причина]")
        return

    try:
        amount = int(parts[1].replace(',', '').replace('.', '').replace(' ', ''))
    except ValueError:
        await message.answer("Неверный формат суммы. Укажите число.")
        return

    reason = parts[2].strip()

    tab_name = loc.get("sheets_tab")
    if not tab_name:
        await message.answer("Вкладка ДДС для вашей локации не настроена.")
        return

    processing_msg = await message.answer(f"⏳ Добавляю расход для {loc['name']}...")

    import zoneinfo
    from datetime import datetime
    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    date_str = datetime.now(tz).strftime("%d.%m.%Y")

    operation_id = f"telegram_rc_{message.chat.id}_{message.message_id}"
    success, err, duplicate = await _append_expense_idempotent(operation_id, user_id, loc["code"], date_str, reason, amount, tab_name)
    if success:
        executor_name = EXECUTORS.get(user_id, "Неизвестный")
        if duplicate:
            await processing_msg.edit_text(f"✅ Этот расход уже был записан.\nСумма: {amount}\nПричина: {reason}\nФилиал: {loc['name']}")
            return
        if widget_on:
            webapp_url = get_kassa_webapp_url(loc["code"], tab="rc") if message.chat.type == "private" else None
            card_text, card_markup = render_expense_card(amount, reason, loc["name"], executor_name, lang=lang, webapp_url=webapp_url)
            ok = await edit_card_message(API_TOKEN, message.chat.id, processing_msg.message_id, card_text, card_markup, get_http_client())
            if not ok:
                await processing_msg.edit_text(f"✅ Расход успешно добавлен!\nСумма: {amount}\nПричина: {reason}\nФилиал: {loc['name']}")
        else:
            await processing_msg.edit_text(f"✅ Расход успешно добавлен!\nСумма: {amount}\nПричина: {reason}\nФилиал: {loc['name']}")
        if GROUP_CHAT_ID:
            try:
                chat_id_int = int(GROUP_CHAT_ID)
                thread_id_int = int(TOPIC_THREAD_ID) if TOPIC_THREAD_ID and str(TOPIC_THREAD_ID).strip() != "None" else None
                group_msg = f"💸 <b>Новый расход</b>\nФилиал: {loc['name']}\nСумма: {amount}\nПричина: {reason}\nДобавил(а): {executor_name}"
                await bot.send_message(
                    chat_id_int, 
                    group_msg,
                    message_thread_id=thread_id_int,
                    parse_mode="HTML"
                )
            except Exception as e:
                print(f"Failed to send expense notification to group: {e}")
    else:
        print(f"Telegram expense write failed request_id={operation_id}: {err}")
        await processing_msg.edit_text("❌ Не удалось подтвердить запись расхода. Проверьте ДДС перед повтором.")

@dp.message(Command("check"))
async def cmd_check_kassa(message: types.Message):
    user_id = message.from_user.id
    if user_id not in EXECUTORS:
        await ensure_db()
        lang = await get_user_language(user_id)
        await message.answer(t("unreg_user", lang))
        return

    await ensure_db()
    loc = await get_user_location(user_id)
    if not await user_can_access_location(user_id, loc["code"]):
        await message.answer("Нет доступа к этому филиалу. Обратитесь к администратору.")
        return
    lang = await get_user_language(user_id)
    widget_on = await is_kassa_widget_enabled(await get_db_pool())

    parts = message.text.split()
    if len(parts) < 2:
        if widget_on:
            executor_name = EXECUTORS.get(user_id, message.from_user.full_name)
            webapp_url = get_kassa_webapp_url(loc["code"], tab="check") if message.chat.type == "private" else None
            text, markup = render_kassa_hub_card(loc["name"], executor_name, lang=lang, last_payment=LAST_PAYMENTS.get(user_id), webapp_url=webapp_url)
            await send_card_message(API_TOKEN, message.chat.id, text, markup, get_http_client())
            return
        await message.answer("Формат: /check [сумма]")
        return

    try:
        summ = float(parts[1].replace(',', '.'))
        if summ.is_integer():
            summ = int(summ)
    except ValueError:
        await message.answer("Неверный формат суммы. Укажите число.")
        return

    tab_name = loc.get("sheets_tab")
    if not tab_name:
        await message.answer("Вкладка ДДС для вашей локации не настроена.")
        return

    processing_msg = await message.answer(f"⏳ Проверяю кассу для {loc['name']}...")

    success, val = await get_last_h_value(tab_name)
    if not success:
        print(f"DDS reconciliation read failed location={loc['code']}: {val}")
        await processing_msg.edit_text("❌ Не удалось получить остаток из ДДС. Попробуйте позже.")
        return

    try:
        last_h = float(str(val).replace(" ", "").replace("\xa0", "").replace(",", "."))
        if last_h.is_integer():
            last_h = int(last_h)
    except ValueError:
        last_h = val

    match = (summ == last_h)

    response_text = f"По ДДС: {last_h}\nКасса факт: {summ}\n\n"
    diff_text = ""
    if match:
        response_text += "✅ Суммы совпадают!"
    else:
        try:
            diff = summ - last_h
            diff_text = f" (разница: {diff:g})"
        except Exception:
            pass
        response_text += f"❌ Внимание! Суммы НЕ совпадают!{diff_text}"

    if widget_on:
        webapp_url = get_kassa_webapp_url(loc["code"], tab="check") if message.chat.type == "private" else None
        card_text, card_markup = render_kassa_check_card(last_h, summ, match, diff_text, loc["name"], lang=lang, webapp_url=webapp_url)
        ok = await edit_card_message(API_TOKEN, message.chat.id, processing_msg.message_id, card_text, card_markup, get_http_client())
        if not ok:
            await processing_msg.edit_text(response_text)
    else:
        await processing_msg.edit_text(response_text)
    
    # Отправка в группу
    executor_name = EXECUTORS[user_id]
    group_status = '✅ Совпадает' if match else f'❌ Расхождение!{diff_text}'
    group_msg = f"👤 {executor_name} проверял(а) кассу ({loc['crm_prefix']}):\nСумма по ДДС: {last_h}\nФакт: {summ}\n{group_status}"
    
    if GROUP_CHAT_ID:
        try:
            chat_id_int = int(GROUP_CHAT_ID)
            thread_id_int = int(TOPIC_THREAD_ID) if TOPIC_THREAD_ID and TOPIC_THREAD_ID.strip() != "None" else None
            await message.bot.send_message(
                chat_id_int, group_msg, message_thread_id=thread_id_int
            )
        except Exception as e:
            print(f"Failed to send kassa check to group: {e}")


@dp.message(F.chat.type == "private")
async def process_payment(message: types.Message):
    if not message.text or message.chat.type != "private":
        return
        
    text = message.text.strip()
    
    if text.startswith('/'):
        return

    user_id = message.from_user.id

    # Проверка, зарегистрировал ли пользователь свое имя
    if user_id not in EXECUTORS:
        await ensure_db()
        lang = await get_user_language(user_id)
        await message.answer(t("unreg_user", lang))
        return
        
    executor_name = EXECUTORS[user_id]
    
    await ensure_db()
    loc  = await get_user_location(user_id)
    if not await user_can_access_location(user_id, loc["code"]):
        lang = await get_user_language(user_id)
        await message.answer("Нет доступа к этому филиалу. Обратитесь к администратору.")
        return
    lang = await get_user_language(user_id)

    if user_id in PROCESSING_USERS:
        wait_msg = (
            "⏳ Նախորդ վճարումը դեռ մշակվում է, խնդրում ենք սպասել մի քանի վայրկյան..."
            if lang == "hy"
            else "⏳ Предыдущий платёж ещё обрабатывается, пожалуйста, подождите несколько секунд..."
        )
        await message.answer(wait_msg)
        return

    PROCESSING_USERS.add(user_id)
    try:
        ERROR_INSTRUCTION = t("payment_format_err", lang)

        parts = text.split()
        is_valid_payment_cmd = False
        if len(parts) >= 3:
            payment_method_raw = normalize_payment_method(parts[-1])
            payment_sum = parts[-2]
            clean_sum = payment_sum.replace('.', '').replace(',', '')
            if payment_method_raw in PAYMENT_METHODS and clean_sum.isdigit():
                is_valid_payment_cmd = True

        if not is_valid_payment_cmd:
            # User is replying with link or ID for pending payment, or confirming prefix/selection/date
            if user_id in PENDING_PAYMENTS:
                pending = PENDING_PAYMENTS[user_id]
                state = pending.get('state', 'need_id')
                
                if state == 'need_transfer_date':
                    parsed_date = parse_transfer_date(text)
                    if not parsed_date:
                        tz = zoneinfo.ZoneInfo("Asia/Yerevan")
                        now_dt = datetime.now(tz)
                        today_str = now_dt.strftime("%d.%m.%Y")
                        yesterday_str = (now_dt - timedelta(days=1)).strftime("%d.%m.%Y")
                        builder = InlineKeyboardBuilder()
                        builder.button(text=f"📅 {'Այսօր' if lang == 'hy' else 'Сегодня'} ({today_str[:5]})", callback_data="kw_tdate:today")
                        builder.button(text=f"🗓 {'Երեկ' if lang == 'hy' else 'Вчера'} ({yesterday_str[:5]})", callback_data="kw_tdate:yesterday")
                        builder.button(text="❌ Չեղարկել" if lang == "hy" else "❌ Отмена", callback_data="kw_cancel")
                        builder.adjust(2, 1)
                        await message.answer(
                            t("transfer_date_invalid", lang, example=today_str[:5], example_full=today_str),
                            parse_mode="Markdown",
                            reply_markup=builder.as_markup(),
                        )
                        return
                    await _prompt_transfer_source(
                        message,
                        user_id,
                        pending,
                        parsed_date,
                        lang,
                        edit_existing=False,
                    )
                    return

                if state in ('need_transfer_source', 'need_transfer_source_custom'):
                    src_text = text.strip()
                    if len(src_text) < 2:
                        await message.answer(t("transfer_source_invalid", lang))
                        return
                    PENDING_PAYMENTS.pop(user_id, None)
                    processing_msg = await message.answer(t("payment_processing", lang))
                    await _execute_payment(
                        message,
                        pending['customer_id'],
                        pending['payer_name'],
                        pending['customer_name'],
                        pending['amount'],
                        pending['method_raw'],
                        pending['response_text'],
                        loc,
                        lang,
                        processing_msg,
                        payment_date=pending['payment_date'],
                        transfer_source=src_text,
                    )
                    return

                if state == 'confirm_prefix':
                    ans = text.strip().lower()
                    if ans in ['да', 'yes', 'ayo', 'այո', 'иа', '1', '+']:
                        PENDING_PAYMENTS.pop(user_id, None)
                        customer = pending['customer']
                        new_name = apply_crm_prefix(customer.get('name', ''), loc['crm_prefix'])
                        await update_alfacrm_customer_name(customer['id'], new_name)
                        payer_name = customer.get('legal_name') or new_name
                        if normalize_payment_method(pending['method_raw']) == 'c':
                            await _prompt_transfer_date(
                                message, user_id, customer['id'], payer_name, new_name,
                                pending['amount'], pending['method_raw'], pending['response_text'], lang, edit_existing=False
                            )
                            return
                        processing_msg = await message.answer(t("payment_processing", lang))
                        await _execute_payment(message, customer['id'], payer_name, new_name, pending['amount'], pending['method_raw'], pending['response_text'], loc, lang, processing_msg)
                        return
                    elif ans in ['нет', 'no', 'voch', 'ոչ', '0', '-']:
                        await message.answer(t("payment_pending", lang), parse_mode="Markdown")
                        pending['state'] = 'need_id'
                        return
                    else:
                        await message.answer("Խնդրում ենք պատասխանել Այո կամ Ոչ (Yes/No):" if lang=='hy' else "Пожалуйста, ответьте Да или Нет (Yes/No):")
                        return
                        
                elif state == 'select_multiple':
                    if text.strip().isdigit():
                        idx = int(text.strip()) - 1
                        candidates = pending['candidates']
                        if 0 <= idx < len(candidates):
                            customer = candidates[idx]
                            customer_name = customer.get("name", "")
                            customer_id = customer.get("id")
                            
                            is_valid_loc = False
                            if check_crm_prefix(customer_name, loc['crm_prefix']):
                                is_valid_loc = True
                            else:
                                valid_rooms = [v for v in loc["rooms"].values() if v is not None]
                                is_valid_loc = await check_customer_rooms(customer_id, valid_rooms=valid_rooms)
                                
                            if not is_valid_loc:
                                pending['state'] = 'confirm_prefix'
                                pending['customer'] = customer
                                if await is_kassa_widget_enabled(await get_db_pool()):
                                    method_label = PAYMENT_METHODS.get(pending['method_raw'], pending['method_raw'])
                                    card_text, card_markup = render_confirm_prefix_card(customer_name, loc["crm_prefix"], pending["amount"], method_label, lang=lang)
                                    sent = await send_card_message(API_TOKEN, message.chat.id, card_text, card_markup, get_http_client())
                                    if sent:
                                        return
                                ask_text = f"Ընտրված աշակերտը «{customer_name}» չունի «{loc['crm_prefix']}» պրեֆիքս: Սա՞ է ճիշտ աշակերտը: (Այո/Ոչ)" if lang=='hy' else f"Выбранный клиент «{customer_name}» не имеет префикса «{loc['crm_prefix']}». Это правильный клиент? (Да/Нет)"
                                
                                builder = InlineKeyboardBuilder()
                                builder.button(text="✅ Այո" if lang == "hy" else "✅ Да", callback_data="conf_yes")
                                builder.button(text="❌ Ոչ" if lang == "hy" else "❌ Нет", callback_data="conf_no")
                                builder.adjust(2)
                                
                                await message.answer(ask_text, reply_markup=builder.as_markup())
                                return
                            else:
                                PENDING_PAYMENTS.pop(user_id, None)
                                payer_name = customer.get("legal_name") or customer_name
                                if normalize_payment_method(pending['method_raw']) == 'c':
                                    await _prompt_transfer_date(
                                        message, user_id, customer_id, payer_name, customer_name,
                                        pending['amount'], pending['method_raw'], pending['response_text'], lang, edit_existing=False
                                    )
                                    return
                                processing_msg = await message.answer(t("payment_processing", lang))
                                await _execute_payment(message, customer_id, payer_name, customer_name, pending['amount'], pending['method_raw'], pending['response_text'], loc, lang, processing_msg)
                                return
                        else:
                            await message.answer("Սխալ համար: Խնդրում ենք փորձել կրկին:" if lang=='hy' else "Неверный номер. Попробуйте еще раз:")
                            return
                    else:
                        await message.answer("Խնդրում ենք մուտքագրել համարը ցանկից:" if lang=='hy' else "Пожалуйста, введите номер из списка:")
                        return
                
                customer_id = extract_customer_id(text)
                if customer_id is not None:
                    processing_msg = await message.answer(t("payment_processing", lang))
                    customer = await get_alfacrm_customer_by_id(customer_id)
                    if not customer:
                        await processing_msg.edit_text(t("payment_not_found", lang))
                        return
                        
                    PENDING_PAYMENTS.pop(user_id, None)
                    payer_name = customer.get("legal_name") or customer.get("name", t("unknown", lang))
                    customer_name = customer.get("name", t("unknown", lang))
                    if normalize_payment_method(pending['method_raw']) == 'c':
                        await processing_msg.delete()
                        await _prompt_transfer_date(
                            message, user_id, customer_id, payer_name, customer_name,
                            pending['amount'], pending['method_raw'], pending['response_text'], lang, edit_existing=False
                        )
                        return
                    await _execute_payment(message, customer_id, payer_name, customer_name, pending['amount'], pending['method_raw'], pending['response_text'], loc, lang, processing_msg)
                    return
                else:
                    await message.answer(t("payment_pending", lang), parse_mode="Markdown")
                    return
            else:
                if is_url_or_link(text):
                    await message.answer(t("payment_no_pending", lang), parse_mode="Markdown")
                    return
                else:
                    await message.answer(ERROR_INSTRUCTION, parse_mode="Markdown")
                    return

        amount_int = int(clean_sum)
        name_english = " ".join(parts[:-2])
        name_russian = transliterate_name(name_english)
        payment_method = PAYMENT_METHODS.get(payment_method_raw, payment_method_raw)
        
        response_text = f"Платеж обработал(а): {executor_name}\n{loc['crm_prefix']} | {name_russian} | {payment_sum} | {payment_method}"
        
        processing_msg = await message.answer(t("payment_searching", lang))
        
        customers = await get_alfacrm_customers_by_name(name_russian)
        
        if not customers:
            await processing_msg.edit_text(t("payment_not_found", lang))
            PENDING_PAYMENTS[user_id] = {
                'amount': amount_int,
                'method_raw': payment_method_raw,
                'response_text': response_text,
                'state': 'need_id'
            }
            return
            
        if len(customers) > 1:
            await processing_msg.delete()
            PENDING_PAYMENTS[user_id] = {
                'amount': amount_int,
                'method_raw': payment_method_raw,
                'response_text': response_text,
                'state': 'select_multiple',
                'candidates': customers
            }
            if await is_kassa_widget_enabled(await get_db_pool()):
                card_text, card_markup = render_candidates_card(customers, amount_int, payment_method, loc["name"], lang=lang)
                sent = await send_card_message(API_TOKEN, message.chat.id, card_text, card_markup, get_http_client())
                if sent:
                    return

            def format_customer_row(index, c):
                phones = c.get('phone', [])
                phone_str = ""
                if phones and isinstance(phones, list):
                    phone_str = f", Тел: {', '.join(str(p) for p in phones)}"
                elif phones:
                    phone_str = f", Тел: {phones}"
                return f"{index+1}. {c.get('name')} (ID: {c.get('id')}{phone_str})"

            list_str = "\n".join([format_customer_row(i, c) for i, c in enumerate(customers)])
            ask_text = f"Գտնվել են մի քանի աշակերտներ:\n{list_str}\n\nԸնտրեք համարը:" if lang=='hy' else f"Найдено несколько клиентов:\n{list_str}\n\nВыберите номер:"
            await message.answer(ask_text)
            return
            
        customer = customers[0]
        customer_name = customer.get("name", "")
        customer_id = customer.get("id")
        
        is_valid_loc = False
        if check_crm_prefix(customer_name, loc['crm_prefix']):
            is_valid_loc = True
        else:
            valid_rooms = [v for v in loc["rooms"].values() if v is not None]
            is_valid_loc = await check_customer_rooms(customer_id, valid_rooms=valid_rooms)
            
        if not is_valid_loc:
            await processing_msg.delete()
            PENDING_PAYMENTS[user_id] = {
                'amount': amount_int,
                'method_raw': payment_method_raw,
                'response_text': response_text,
                'state': 'confirm_prefix',
                'customer': customer
            }
            if await is_kassa_widget_enabled(await get_db_pool()):
                card_text, card_markup = render_confirm_prefix_card(customer_name, loc["crm_prefix"], amount_int, payment_method, lang=lang)
                sent = await send_card_message(API_TOKEN, message.chat.id, card_text, card_markup, get_http_client())
                if sent:
                    return

            ask_text = f"Գտնվել է «{customer_name}» աշակերտը, բայց նա չունի «{loc['crm_prefix']}» պրեֆիքս: Սա՞ է ճիշտ աշակերտը: (Այո/Ոչ)" if lang=='hy' else f"Найден клиент «{customer_name}», но он не имеет префикса «{loc['crm_prefix']}». Это правильный клиент? (Да/Нет)"
            
            builder = InlineKeyboardBuilder()
            builder.button(text="✅ Այո" if lang == "hy" else "✅ Да", callback_data="conf_yes")
            builder.button(text="❌ Ոչ" if lang == "hy" else "❌ Нет", callback_data="conf_no")
            builder.adjust(2)
            
            await message.answer(ask_text, reply_markup=builder.as_markup())
            return
            
        payer_name = customer.get("legal_name") or customer_name
        if payment_method_raw == 'c':
            await processing_msg.delete()
            await _prompt_transfer_date(
                message, user_id, customer_id, payer_name, customer_name,
                amount_int, payment_method_raw, response_text, lang, edit_existing=False
            )
            return
        await _execute_payment(message, customer_id, payer_name, customer_name, amount_int, payment_method_raw, response_text, loc, lang, processing_msg)
    finally:
        PROCESSING_USERS.discard(user_id)

@app.post("/api/webhook")
async def webhook(request: Request):
    global PUBLIC_BASE_URL
    print("Webhook endpoint triggered")
    if not bot:
        print("Error: BOT_TOKEN is not set")
        return {"error": "BOT_TOKEN is not set"}

    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    if host and not host.startswith("localhost") and not host.startswith("127."):
        PUBLIC_BASE_URL = f"https://{host}"
        
    try:
        update_data = await request.json()
        update_id = update_data.get('update_id')
        print(f"Update received: {update_id}")
        if update_id is not None:
            if update_id in PROCESSED_UPDATES:
                print(f"Duplicate update_id {update_id} ignored")
                return {"status": "ok"}
            if len(PROCESSED_UPDATES) > 2000:
                PROCESSED_UPDATES.clear()
            PROCESSED_UPDATES.add(update_id)
        update = types.Update(**update_data)
        
        # Инициализируем базу данных и загружаем кэш
        await ensure_db()
        
        # Проверяем пользователя и сохраняем его, если он новый
        user_id = None
        user_obj = None
        if update.message and update.message.from_user:
            user_id = update.message.from_user.id
            user_obj = update.message.from_user
        elif update.callback_query and update.callback_query.from_user:
            user_id = update.callback_query.from_user.id
            user_obj = update.callback_query.from_user
            
        if user_id:
            if user_id in BANNED_USERS:
                print(f"Ignored update from banned user {user_id}")
                return {"status": "ok"}
                
            if user_id not in KNOWN_USERS:
                username = user_obj.username or ""
                full_name = user_obj.full_name or ""
                
                pool = await get_db_pool()
                if pool:
                    try:
                        async with pool.acquire() as conn:
                            await conn.execute(
                                "INSERT INTO all_users(user_id, username, full_name) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
                                user_id, username, full_name
                            )
                    except Exception as e:
                        print(f"Error saving user: {e}")
                KNOWN_USERS.add(user_id)
        
        print("Starting dp.feed_update")
        await asyncio.wait_for(dp.feed_update(bot, update), timeout=25.0)
        print("Finished dp.feed_update successfully")
    except asyncio.TimeoutError:
        print("CRITICAL ERROR: Timeout! The process hung for more than 25 seconds.")
        return {"error": "Timeout"}
    except Exception as e:
        print(f"CRITICAL ERROR: {repr(e)}")
        import traceback
        traceback.print_exc()
        return {"error": str(e)}
        
    return {"status": "ok"}

@app.get("/api/cron/warmup")
async def cron_warmup():
    await ensure_db()
    await get_alfacrm_token()
    return {"status": "warmed", "time": datetime.now().isoformat()}

@app.get("/api/cron/teachers")
async def cron_teachers():
    if not bot:
        return {"status": "error", "message": "Bot not initialized"}
    result = await check_uncompleted_lessons(bot)
    return result

@app.get("/api/cron/tasks")
async def cron_tasks():
    await ensure_db()
    tasks = await get_tasks()
    if not tasks:
        return {"status": "ok", "message": "No tasks"}
        
    if GROUP_CHAT_ID:
        try:
            chat_id_int = int(GROUP_CHAT_ID)
            thread_id_int = int(TOPIC_THREAD_ID) if TOPIC_THREAD_ID and TOPIC_THREAD_ID.strip() != "None" else None
            
            response = t("cron_tasks_header", "ru")
            for task in tasks:
                response += t("cron_task_item", "ru", id=task['id'], desc=task['description'])
                
            await bot.send_message(
                chat_id_int, 
                response,
                message_thread_id=thread_id_int,
                parse_mode="Markdown"
            )
        except Exception as e:
            print(f"Failed to send cron to group: {e}")
            
    return {"status": "ok", "count": len(tasks)}

@app.get("/api/cron/remind-kassa")
async def cron_remind_kassa():
    await ensure_db()
    if not bot:
        return {"status": "error", "message": "Bot not initialized"}
        
    count = 0
    for user_id in EXECUTORS:
        if EXECUTOR_ROLES.get(user_id) != 'admin':
            continue
        try:
            lang = await get_user_language(user_id)
            loc = await get_user_location(user_id)
            msg_text = f"⏰ <b>Напоминание</b>\nПожалуйста, сверьте кассу (ДДС) для филиала {loc['name']} и отправьте команду: \n<code>/check [сумма]</code>"
            await bot.send_message(user_id, msg_text, parse_mode="HTML")
            count += 1
        except Exception as e:
            print(f"Failed to send reminder to {user_id}: {e}")
            
    if GROUP_CHAT_ID:
        try:
            chat_id_int = int(GROUP_CHAT_ID)
            thread_id_int = int(TOPIC_THREAD_ID) if TOPIC_THREAD_ID and TOPIC_THREAD_ID.strip() != "None" else None
            group_msg = f"🔔 Бот успешно разослал напоминания {count} администраторам о проверке кассы (ДДС)."
            await bot.send_message(
                chat_id_int, 
                group_msg,
                message_thread_id=thread_id_int
            )
        except Exception as e:
            print(f"Failed to send kassa reminder to group: {e}")
            
    return {"status": "ok", "sent_to": count}


# ─────────────────────── Telegram Mini App: Tasks Board ───────────────────────

async def _auth_webapp_request(request: Request):
    init_data = request.headers.get("x-telegram-init-data", "")
    user = validate_telegram_init_data(init_data, API_TOKEN or "")
    if not user:
        return None, JSONResponse({"detail": "Unauthorized"}, status_code=401)
    user_id = int(user["id"])
    if user_id in BANNED_USERS:
        return None, JSONResponse({"detail": "Доступ к боту ограничен."}, status_code=403)
    if user_id not in AUTHORIZED_EXECUTORS:
        return None, JSONResponse({"detail": "Доступ к Mini App не выдан. Обратитесь к администратору."}, status_code=403)
    return user, None


def _serialize_tasks(rows) -> list:
    return [
        {
            "id": int(r["id"]),
            "description": r["description"] or "",
            "priority": normalize_priority(r["priority"] if "priority" in r else "N"),
        }
        for r in rows
    ]


async def _resolve_webapp_location(user_id: int, requested_loc: Optional[str]):
    code = str(requested_loc or (await get_user_location(user_id))["code"]).strip().upper()
    loc = get_location(code)
    if not loc or code not in await get_allowed_locations(user_id):
        return None
    return loc


async def get_completed_tasks(location: str, limit: int = 50):
    pool = await get_db_pool()
    if not pool:
        return []
    async with pool.acquire() as conn:
        return await conn.fetch("SELECT c.task_id AS id, c.description, c.priority, c.completed_by, c.completed_at, COALESCE(e.name, 'ID ' || c.completed_by::text, '') AS completed_by_name FROM completed_tasks c LEFT JOIN executors e ON e.user_id=c.completed_by WHERE c.location=$1 ORDER BY c.completed_at DESC LIMIT $2", location, limit)


async def update_task(task_id: int, location: str, description: str, priority: str) -> bool:
    pool = await get_db_pool()
    if not pool:
        return False
    async with pool.acquire() as conn:
        result = await conn.execute("UPDATE tasks SET description=$1, priority=$2 WHERE id=$3 AND location=$4", description, normalize_priority(priority), task_id, location)
    return result.endswith(" 1")


@app.get("/webapp/tasks", response_class=HTMLResponse)
async def webapp_tasks_page():
    return HTMLResponse(TASKS_WEBAPP_HTML)


@app.get("/api/webapp/tasks")
async def api_webapp_get_tasks(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    loc = await _resolve_webapp_location(user_id, request.query_params.get("loc"))
    if not loc or user_id not in EXECUTORS:
        return JSONResponse({"detail": "Нет доступа к этому филиалу или аккаунт не зарегистрирован"}, status_code=403)
    lang = await get_user_language(user_id)
    rows = await get_tasks(location=loc["code"])
    return {
        "location_code": loc["code"],
        "location_name": loc["name"],
        "lang": lang,
        "tasks": _serialize_tasks(rows),
    }


@app.post("/api/webapp/tasks")
async def api_webapp_create_task(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    if user_id not in EXECUTORS:
        return JSONResponse({"detail": "Сначала зарегистрируйте имя в боте командой /start"}, status_code=403)
    body = await request.json()
    description = str(body.get("description") or "").strip()
    if not description:
        return JSONResponse({"detail": "Укажите описание задачи."}, status_code=400)

    priority = normalize_priority(body.get("priority"))
    loc = await _resolve_webapp_location(user_id, body.get("location"))
    if not loc:
        return JSONResponse({"detail": "Нет доступа к этому филиалу"}, status_code=403)
    lang = await get_user_language(user_id)

    task_id = await add_task(description[:1000], location=loc["code"], priority=priority)
    if not task_id:
        return JSONResponse({"detail": "Не удалось сохранить задачу. Попробуйте позже."}, status_code=503)
    username = user.get("username")
    full_name = " ".join(filter(None, [user.get("first_name"), user.get("last_name")])) or str(user_id)
    user_info = f"@{username}" if username else full_name
    try:
        await _broadcast_new_task(loc["code"], loc["name"], user_info, description, priority, lang, is_komitas=(loc["code"] == "K"))
    except Exception as e:
        print(f"api_webapp_create_task broadcast error: {e}")

    rows = await get_tasks(location=loc["code"])
    return {"ok": True, "task_id": task_id, "tasks": _serialize_tasks(rows)}


@app.get("/api/webapp/tasks/history")
async def api_webapp_task_history(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    loc = await _resolve_webapp_location(user_id, request.query_params.get("loc"))
    if not loc or user_id not in EXECUTORS:
        return JSONResponse({"detail": "Нет доступа к этому филиалу или аккаунт не зарегистрирован"}, status_code=403)
    rows = await get_completed_tasks(loc["code"])
    return {"tasks": [{"id": int(r["id"]), "description": r["description"] or "", "priority": normalize_priority(r["priority"]), "completed_at": r["completed_at"].isoformat() if r["completed_at"] else None, "completed_by": r["completed_by_name"] or ""} for r in rows]}


@app.patch("/api/webapp/tasks/{task_id}")
async def api_webapp_edit_task(task_id: int, request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    if user_id not in EXECUTORS:
        return JSONResponse({"detail": "Сначала зарегистрируйте имя в боте командой /start"}, status_code=403)
    body = await request.json()
    loc = await _resolve_webapp_location(user_id, body.get("location"))
    if not loc:
        return JSONResponse({"detail": "Нет доступа к этому филиалу"}, status_code=403)
    description = str(body.get("description") or "").strip()
    if not description:
        return JSONResponse({"detail": "Описание задачи не может быть пустым"}, status_code=400)
    ok = await update_task(task_id, loc["code"], description[:1000], body.get("priority", "N"))
    if not ok:
        return JSONResponse({"detail": "Задача не найдена в этом филиале"}, status_code=404)
    return {"ok": True, "tasks": _serialize_tasks(await get_tasks(location=loc["code"]))}


@app.post("/api/webapp/tasks/{task_id}/complete")
async def api_webapp_complete_task(task_id: int, request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    try:
        body = await request.json()
    except Exception:
        body = {}

    loc = await _resolve_webapp_location(user_id, body.get("location"))
    if not loc or user_id not in EXECUTORS:
        return JSONResponse({"detail": "Нет доступа к этому филиалу или аккаунт не зарегистрирован"}, status_code=403)
    lang = await get_user_language(user_id)
    task_desc = await delete_task(task_id, location=loc["code"], completed_by=user_id)

    if task_desc:
        username = user.get("username")
        full_name = " ".join(filter(None, [user.get("first_name"), user.get("last_name")])) or str(user_id)
        user_info = f"@{username}" if username else full_name
        try:
            await _notify_task_done(user_info, task_id, task_desc, lang)
        except Exception as e:
            print(f"api_webapp_complete_task notify error: {e}")

    rows = await get_tasks(location=loc["code"])
    if not task_desc:
        return JSONResponse({"detail": "Задача не найдена в этом филиале или уже выполнена"}, status_code=404)
    return {"ok": True, "tasks": _serialize_tasks(rows)}


@app.patch("/api/webapp/tasks/{task_id}/priority")
async def api_webapp_update_priority(task_id: int, request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    body = await request.json()
    priority = normalize_priority(body.get("priority"))
    loc = await _resolve_webapp_location(user_id, body.get("location"))
    if not loc or user_id not in EXECUTORS:
        return JSONResponse({"detail": "Нет доступа к этому филиалу или аккаунт не зарегистрирован"}, status_code=403)
    ok = await update_task_priority(task_id, priority, location=loc["code"])
    if not ok:
        return JSONResponse({"detail": "Задача не найдена в этом филиале"}, status_code=404)
    rows = await get_tasks(location=loc["code"])
    return {"ok": ok, "tasks": _serialize_tasks(rows)}


# ─────────────────────── Telegram Mini App: Kassa & Payments ───────────────────────

@app.get("/webapp/kassa", response_class=HTMLResponse)
async def webapp_kassa_page():
    return HTMLResponse(KASSA_WEBAPP_HTML)


@app.get("/api/webapp/kassa/state")
async def api_webapp_kassa_state(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    loc = await _resolve_webapp_location(user_id, request.query_params.get("loc"))
    if not loc:
        return JSONResponse({"detail": "Нет доступа к этому филиалу"}, status_code=403)
    lang = await get_user_language(user_id)
    is_reg = user_id in EXECUTORS
    exec_name = EXECUTORS.get(user_id) or " ".join(filter(None, [user.get("first_name"), user.get("last_name")])) or str(user_id)
    last_pay = LAST_PAYMENTS.get(user_id)
    if not last_pay:
        pool = await get_db_pool()
        if pool:
            async with pool.acquire() as conn:
                row = await conn.fetchrow("SELECT * FROM recent_payments WHERE owner_id=$1 AND status IN ('completed','undo_partial','undoing') AND undone_at IS NULL ORDER BY created_at DESC LIMIT 1", user_id)
            if row:
                last_pay = {"pay_id": row["pay_id"], "name": row["customer_name"], "amount": row["amount"], "dedup_key": row["dedup_key"], "method_raw": row["method"], "sheet_row": row["sheet_row"], "tab_name": row["tab_name"], "executor_name": row["executor_name"], "loc_code": row["location_code"], "crm_undone": row["crm_undone"], "sheet_undone": row["sheet_undone"]}
                LAST_PAYMENTS[user_id] = last_pay
    return {
        "location_code": loc["code"],
        "location_name": loc["name"],
        "crm_prefix": loc["crm_prefix"],
        "executor_name": exec_name,
        "is_registered": is_reg,
        "lang": lang,
        "last_payment": (
            {"pay_id": last_pay.get("pay_id"), "name": last_pay.get("name"), "amount": last_pay.get("amount")}
            if last_pay and last_pay.get("pay_id")
            else None
        ),
    }


@app.get("/api/webapp/kassa/customers")
async def api_webapp_kassa_customers(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    if user_id not in EXECUTORS:
        return JSONResponse({"detail": "Сначала зарегистрируйте имя в боте командой /start"}, status_code=403)
    q = (request.query_params.get("q") or "").strip()
    if len(q) < 2 and not q.isdigit():
        return {"customers": []}

    loc = await _resolve_webapp_location(user_id, request.query_params.get("loc"))
    if not loc:
        return JSONResponse({"detail": "Нет доступа к этому филиалу"}, status_code=403)
    crm_prefix = loc["crm_prefix"]

    cid = extract_customer_id(q) if (q.isdigit() or is_url_or_link(q)) else None
    raw_list = []
    if cid is not None:
        c_obj = await get_alfacrm_customer_by_id(cid)
        if c_obj:
            raw_list = [c_obj]
    if not raw_list:
        raw_list = await get_alfacrm_customers_by_name(q)

    results = []
    for c in raw_list:
        if len(results) >= 15:
            break
        c_name = c.get("name") or ""
        customer_loc = c.get("location_id")
        try:
            if customer_loc is not None and int(customer_loc) != int(loc["location_id"]):
                continue
        except (TypeError, ValueError):
            pass
        tagged_elsewhere = any(other_code != loc["code"] and check_crm_prefix(c_name, other["crm_prefix"]) for other_code, other in LOCATIONS.items())
        if tagged_elsewhere:
            continue
        phones = c.get("phone", [])
        if phones and isinstance(phones, list):
            p_str = ", ".join(str(p) for p in phones)
        elif phones:
            p_str = str(phones)
        else:
            p_str = ""
        results.append({
            "id": int(c.get("id")),
            "name": c_name,
            "legal_name": c.get("legal_name") or c_name,
            "phones": p_str,
            "has_prefix": check_crm_prefix(c_name, crm_prefix),
        })

    # Sort candidates that already have this branch's prefix first
    results.sort(key=lambda item: (0 if item["has_prefix"] else 1, item["name"]))
    return {"customers": results}


@app.get("/api/webapp/kassa/dds")
async def api_webapp_kassa_dds(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    if user_id not in EXECUTORS:
        return JSONResponse({"detail": "Сначала зарегистрируйте имя в боте командой /start"}, status_code=403)
    loc = await _resolve_webapp_location(user_id, request.query_params.get("loc"))
    if not loc:
        return JSONResponse({"detail": "Нет доступа к этому филиалу"}, status_code=403)
    tab_name = loc.get("sheets_tab")
    if not tab_name:
        return JSONResponse({"detail": "Вкладка ДДС не настроена"}, status_code=400)
    ok, val = await get_last_h_value(tab_name)
    if not ok:
        print(f"DDS balance read failed location={loc['code']}: {val}")
        return JSONResponse({"detail": "Не удалось получить остаток из ДДС. Попробуйте позже."}, status_code=502)
    return {"ok": True, "dds_balance": val}


@app.post("/api/webapp/kassa/pay")
async def api_webapp_kassa_pay(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    if user_id not in EXECUTORS:
        return JSONResponse({"detail": "Сначала зарегистрируйте имя в боте командой /start"}, status_code=403)
    if user_id in PROCESSING_USERS:
        return JSONResponse({"detail": "Предыдущий платёж ещё обрабатывается, подождите пару секунд"}, status_code=429)

    body = await request.json()
    try:
        customer_id = int(body.get("customer_id"))
        amount_int = int(body.get("amount"))
    except (TypeError, ValueError):
        return JSONResponse({"detail": "Неверные параметры ученика или суммы"}, status_code=400)

    method_raw = normalize_payment_method(body.get("method") or "n")
    if method_raw not in PAYMENT_METHODS or amount_int <= 0:
        return JSONResponse({"detail": "Неверная сумма или способ оплаты"}, status_code=400)

    payment_date = None
    transfer_source = ""
    if method_raw == 'c':
        raw_date = str(body.get("payment_date") or "").strip()
        payment_date = parse_transfer_date(raw_date)
        if not payment_date:
            return JSONResponse({"detail": "Укажите корректную дату перевода (ДД.ММ или ДД.ММ.ГГГГ)"}, status_code=400)
        transfer_source = str(body.get("transfer_source") or "").strip()
        if len(transfer_source) < 2:
            return JSONResponse({"detail": "Укажите, откуда был перевод на карту"}, status_code=400)

    loc = await _resolve_webapp_location(user_id, body.get("location"))
    if not loc:
        return JSONResponse({"detail": "Нет доступа к этому филиалу"}, status_code=403)
    lang = await get_user_language(user_id)
    executor_name = EXECUTORS[user_id]
    method_label = PAYMENT_METHODS[method_raw]

    PROCESSING_USERS.add(user_id)
    try:
        customer = await get_alfacrm_customer_by_id(customer_id)
        if not customer:
            return JSONResponse({"detail": "Ученик не найден в Alfa CRM"}, status_code=404)

        customer_name = customer.get("name") or ""
        customer_loc = customer.get("location_id")
        try:
            if customer_loc is not None and int(customer_loc) != int(loc["location_id"]):
                return JSONResponse({"detail": "Ученик относится к другому филиалу. Проверьте выбранный филиал."}, status_code=403)
        except (TypeError, ValueError):
            pass
        if any(other_code != loc["code"] and check_crm_prefix(customer_name, other["crm_prefix"]) for other_code, other in LOCATIONS.items()):
            return JSONResponse({"detail": "Ученик отмечен как клиент другого филиала."}, status_code=403)
        if body.get("apply_prefix") and not check_crm_prefix(customer_name, loc["crm_prefix"]):
            customer_name = apply_crm_prefix(customer_name, loc["crm_prefix"])
            renamed = await update_alfacrm_customer_name(customer_id, customer_name)
            if not renamed:
                return JSONResponse({"detail": "Не удалось обновить филиал ученика в Alfa CRM. Платёж не проведён."}, status_code=502)

        payer_name = customer.get("legal_name") or customer_name
        result = await record_payment_core(
            state_owner_id=user_id,
            executor_name=executor_name,
            customer_id=customer_id,
            payer_name=payer_name,
            customer_name=customer_name,
            amount_int=amount_int,
            payment_method_raw=method_raw,
            loc=loc,
            payment_date=payment_date,
            transfer_source=transfer_source,
            bot_instance=bot,
        )

        st = result["status"]
        if st == "location_forbidden":
            return JSONResponse({"detail": "Нет доступа к выбранному филиалу. Платёж не проведён."}, status_code=403)
        if st in ("duplicate_processing", "duplicate_completed"):
            return JSONResponse({"detail": "Этот платёж уже был только что проведён (защита от дубля)"}, status_code=409)
        if st == "crm_error":
            print(f"AlfaCRM payment failed user_id={user_id}: {result['error']}")
            return JSONResponse({"detail": "Alfa CRM не подтвердила платёж. Проверьте историю операций перед повтором."}, status_code=502)

        sheet_success = result["sheet_ok"]
        sheet_err = result["sheet_err"]
        effective_date = result["effective_date"]
        receipt_date = effective_date if method_raw == 'c' else None
        receipt_source = result["transfer_source"] if method_raw == 'c' else None

        # Send receipt card to user's private chat
        try:
            webapp_url = get_kassa_webapp_url(loc["code"])
            card_text, card_markup = render_payment_receipt_card(
                customer_name=customer_name,
                amount=amount_int,
                method_label=method_label,
                executor_name=executor_name,
                loc_name=loc["name"],
                lang=lang,
                sheet_warning=("" if sheet_success else ("ԴԴՍ-ում գրառումը չի հաստատվել։ Ստուգեք աղյուսակը։" if lang == "hy" else "Запись в ДДС не подтверждена. Проверьте таблицу.")),
                webapp_url=webapp_url,
                payment_date=receipt_date,
                transfer_source=receipt_source,
            )
            await send_card_message(API_TOKEN, user_id, card_text, card_markup, get_http_client())
        except Exception as e:
            print(f"api_webapp_kassa_pay private receipt error: {e}")

        return {
            "ok": True,
            "customer_name": customer_name,
            "amount": amount_int,
            "method_label": method_label,
            "payment_date": receipt_date,
            "transfer_source": receipt_source,
            "sheet_ok": sheet_success,
            "sheet_error": "",
            "last_payment": {"pay_id": result["pay_id"], "name": customer_name, "amount": amount_int},
        }
    finally:
        PROCESSING_USERS.discard(user_id)


@app.post("/api/webapp/kassa/undo")
async def api_webapp_kassa_undo(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    lang = await get_user_language(user_id)
    full_name = " ".join(filter(None, [user.get("first_name"), user.get("last_name")])) or str(user_id)
    ok, text, _ = await _perform_undo_payment(user_id, full_name, lang)
    if not ok:
        return JSONResponse({"detail": text}, status_code=400)
    try:
        if bot:
            await bot.send_message(user_id, text)
    except Exception:
        pass
    return {"ok": True, "message": text}


async def _append_expense_idempotent(request_id: str, user_id: int, location_code: str,
                                     date_str: str, reason: str, amount: int, tab_name: str):
    pool = await get_db_pool()
    if not pool:
        return False, "Database unavailable", False
    async with pool.acquire() as conn:
        inserted = await conn.fetchval("INSERT INTO kassa_expense_requests(request_id,user_id,location_code,amount,reason,state) VALUES($1,$2,$3,$4,$5,'processing') ON CONFLICT(request_id) DO NOTHING RETURNING request_id", request_id, user_id, location_code, amount, reason)
        if not inserted:
            existing = await conn.fetchrow("SELECT * FROM kassa_expense_requests WHERE request_id=$1", request_id)
            if not existing or existing["user_id"] != user_id or existing["location_code"] != location_code or existing["amount"] != amount or existing["reason"] != reason:
                return False, "Operation id conflicts with a different request", False
            if existing["state"] == "completed":
                return True, "Already recorded", True
            if existing["state"] == "processing":
                age = datetime.now(zoneinfo.ZoneInfo("UTC")) - existing["created_at"]
                if age.total_seconds() < 300:
                    return False, "Operation is still processing", False
            await conn.execute("UPDATE kassa_expense_requests SET state='processing', created_at=NOW() WHERE request_id=$1", request_id)

    # Share the same per-tab lock with payment inserts so concurrent ledger writes don't select one row.
    async with pool.acquire() as conn:
        await conn.fetchval("SELECT pg_advisory_lock(hashtext($1))", tab_name)
        try:
            from api.sheets import append_expense_to_sheet
            success, sheet_err = await append_expense_to_sheet(date_str, reason, amount, tab_name=tab_name, operation_id=request_id)
        finally:
            await conn.fetchval("SELECT pg_advisory_unlock(hashtext($1))", tab_name)
    if not success:
        async with pool.acquire() as conn:
            await conn.execute("UPDATE kassa_expense_requests SET state='failed' WHERE request_id=$1", request_id)
        return False, sheet_err, False
    result = {"ok": True, "amount": amount, "reason": reason, "request_id": request_id}
    async with pool.acquire() as conn:
        await conn.execute("UPDATE kassa_expense_requests SET state='completed', result=$2::jsonb WHERE request_id=$1", request_id, json.dumps(result, ensure_ascii=False))
    return True, "Recorded", False


@app.post("/api/webapp/kassa/expense")
async def api_webapp_kassa_expense(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    if user_id not in EXECUTORS:
        return JSONResponse({"detail": "Сначала зарегистрируйте имя в боте командой /start"}, status_code=403)

    body = await request.json()
    try:
        amount = int(body.get("amount"))
    except (TypeError, ValueError):
        return JSONResponse({"detail": "Неверная сумма"}, status_code=400)
    reason = str(body.get("reason") or "").strip()
    if amount <= 0 or not reason:
        return JSONResponse({"detail": "Укажите сумму и причину расхода"}, status_code=400)
    request_id = str(body.get("request_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", request_id):
        return JSONResponse({"detail": "Не удалось подтвердить идентификатор операции. Обновите приложение."}, status_code=400)

    loc = await _resolve_webapp_location(user_id, body.get("location"))
    if not loc:
        return JSONResponse({"detail": "Нет доступа к этому филиалу"}, status_code=403)
    lang = await get_user_language(user_id)
    tab_name = loc.get("sheets_tab")
    if not tab_name:
        return JSONResponse({"detail": "Вкладка ДДС не настроена"}, status_code=400)

    tz = zoneinfo.ZoneInfo("Asia/Yerevan")
    date_str = datetime.now(tz).strftime("%d.%m.%Y")
    success, sheet_err, duplicate = await _append_expense_idempotent(request_id, user_id, loc["code"], date_str, reason, amount, tab_name)
    if duplicate and success:
        return {"ok": True, "amount": amount, "reason": reason, "request_id": request_id}
    if not success:
        print(f"Expense write failed request_id={request_id}: {sheet_err}")
        return JSONResponse({"detail": f"Не удалось подтвердить запись расхода. Код операции: {request_id}. Проверьте ДДС перед повтором."}, status_code=502)

    executor_name = EXECUTORS.get(user_id, "Неизвестный")
    try:
        webapp_url = get_kassa_webapp_url(loc["code"], tab="rc")
        card_text, card_markup = render_expense_card(amount, reason, loc["name"], executor_name, lang=lang, webapp_url=webapp_url)
        await send_card_message(API_TOKEN, user_id, card_text, card_markup, get_http_client())
    except Exception as e:
        print(f"api_webapp_kassa_expense private card error: {e}")

    if GROUP_CHAT_ID and bot:
        try:
            chat_id_int = int(GROUP_CHAT_ID)
            thread_id_int = int(TOPIC_THREAD_ID) if TOPIC_THREAD_ID and str(TOPIC_THREAD_ID).strip() != "None" else None
            group_msg = f"💸 <b>Новый расход</b>\nФилиал: {loc['name']}\nСумма: {amount}\nПричина: {reason}\nДобавил(а): {executor_name}"
            await bot.send_message(chat_id_int, group_msg, message_thread_id=thread_id_int, parse_mode="HTML")
        except Exception as e:
            print(f"api_webapp_kassa_expense group error: {e}")

    result = {"ok": True, "amount": amount, "reason": reason, "request_id": request_id}
    return result


@app.post("/api/webapp/kassa/check")
async def api_webapp_kassa_check(request: Request):
    await ensure_db()
    user, err = await _auth_webapp_request(request)
    if err:
        return err
    user_id = int(user["id"])
    if user_id not in EXECUTORS:
        return JSONResponse({"detail": "Сначала зарегистрируйте имя в боте командой /start"}, status_code=403)

    body = await request.json()
    try:
        summ = float(body.get("amount"))
        if summ.is_integer():
            summ = int(summ)
    except (TypeError, ValueError):
        return JSONResponse({"detail": "Неверный формат суммы"}, status_code=400)

    loc = await _resolve_webapp_location(user_id, body.get("location"))
    if not loc:
        return JSONResponse({"detail": "Нет доступа к этому филиалу"}, status_code=403)
    lang = await get_user_language(user_id)
    tab_name = loc.get("sheets_tab")
    if not tab_name:
        return JSONResponse({"detail": "Вкладка ДДС не настроена"}, status_code=400)

    success, val = await get_last_h_value(tab_name)
    if not success:
        print(f"DDS reconciliation read failed location={loc['code']}: {val}")
        return JSONResponse({"detail": "Не удалось сверить остаток с ДДС. Попробуйте позже."}, status_code=502)

    try:
        last_h = float(str(val).replace(" ", "").replace("\xa0", "").replace(",", "."))
        if last_h.is_integer():
            last_h = int(last_h)
    except ValueError:
        last_h = val

    match = (summ == last_h)
    diff_text = ""
    diff_str = "0"
    if not match:
        try:
            diff = summ - last_h
            diff_str = f"{diff:+g}"
            diff_text = f" (разница: {diff:g})"
        except Exception:
            pass

    try:
        webapp_url = get_kassa_webapp_url(loc["code"], tab="check")
        card_text, card_markup = render_kassa_check_card(last_h, summ, match, diff_text, loc["name"], lang=lang, webapp_url=webapp_url)
        await send_card_message(API_TOKEN, user_id, card_text, card_markup, get_http_client())
    except Exception as e:
        print(f"api_webapp_kassa_check private card error: {e}")

    executor_name = EXECUTORS[user_id]
    group_status = "✅ Совпадает" if match else f"❌ Расхождение!{diff_text}"
    group_msg = f"👤 {executor_name} проверял(а) кассу ({loc['crm_prefix']}):\nСумма по ДДС: {last_h}\nФакт: {summ}\n{group_status}"
    if GROUP_CHAT_ID and bot:
        try:
            chat_id_int = int(GROUP_CHAT_ID)
            thread_id_int = int(TOPIC_THREAD_ID) if TOPIC_THREAD_ID and TOPIC_THREAD_ID.strip() != "None" else None
            await bot.send_message(chat_id_int, group_msg, message_thread_id=thread_id_int)
        except Exception as e:
            print(f"api_webapp_kassa_check group error: {e}")

    return {
        "ok": True,
        "dds_balance": last_h,
        "actual_amount": summ,
        "match": match,
        "diff_str": diff_str,
    }
