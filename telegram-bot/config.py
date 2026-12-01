# -*- coding: utf-8 -*-
"""
Configuration & Constants for Ban Loung Primary School Telegram Bot.
រក្សាទុកការកំណត់ មុខវិជ្ជា ខែខ្មែរ និងសិទ្ធិគ្រូ/Admin ពី .env។
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ROOT_PROJECT_DIR = BASE_DIR.parent

# Load .env inside telegram-bot/ first, then fallback to project root if present
for env_candidate in (BASE_DIR / ".env", ROOT_PROJECT_DIR / ".env"):
    if env_candidate.exists():
        load_dotenv(dotenv_path=env_candidate, override=False)

# Cambodia Timezone (UTC+7)
try:
    CAMBODIA_TZ = ZoneInfo("Asia/Phnom_Penh")
except Exception:
    CAMBODIA_TZ = timezone(timedelta(hours=7))


def now_kh() -> datetime:
    return datetime.now(CAMBODIA_TZ)


def today_kh() -> date:
    return now_kh().date()


# Khmer Month Names (exact match to app.js KHMER_MONTH_NAMES)
KHMER_MONTH_NAMES: List[str] = [
    "មករា", "កុម្ភៈ", "មីនា", "មេសា", "ឧសភា", "មិថុនា",
    "កក្កដា", "សីហា", "កញ្ញា", "តុលា", "វិច្ឆិកា", "ធ្នូ",
]

# Day of week aligned with JS Date.getDay() (0=Sunday..6=Saturday)
KHMER_DAYS_OF_WEEK_SHORT: List[str] = ["អា", "ច", "អ", "ពុ", "ព្រ", "សុ", "ស"]
KHMER_DAYS_OF_WEEK_FULL: List[str] = [
    "អាទិត្យ", "ចន្ទ", "អង្គារ", "ពុធ", "ព្រហស្បតិ៍", "សុក្រ", "សៅរ៍"
]

# 16 Official Monthly Score Subjects/Skills (exact match to app.js SCORE_SKILLS)
SCORE_SKILLS: List[Dict[str, str]] = [
    {"key": "kh_listen",   "name": "ស្ដាប់ (ខ្មែរ)",        "full": "ភាសាខ្មែរ — សមត្ថភាពស្ដាប់",  "group": "khmer"},
    {"key": "kh_write",    "name": "សរសេរ (ខ្មែរ)",       "full": "ភាសាខ្មែរ — សមត្ថភាពសរសេរ", "group": "khmer"},
    {"key": "kh_read",     "name": "អាន (ខ្មែរ)",          "full": "ភាសាខ្មែរ — សមត្ថភាពអាន",   "group": "khmer"},
    {"key": "kh_speak",    "name": "និយាយ (ខ្មែរ)",        "full": "ភាសាខ្មែរ — សមត្ថភាពនិយាយ", "group": "khmer"},
    {"key": "ma_num",      "name": "ចំនួន (គណិត)",        "full": "គណិតវិទ្យា — ចំនួន",         "group": "math"},
    {"key": "ma_meas",     "name": "រង្វាស់រង្វាល់ (គណិត)", "full": "គណិតវិទ្យា — រង្វាស់រង្វាល់", "group": "math"},
    {"key": "ma_geom",     "name": "ធរណីមាត្រ (គណិត)",    "full": "គណិតវិទ្យា — ធរណីមាត្រ",    "group": "math"},
    {"key": "ma_alg",      "name": "ពីជគណិត (គណិត)",      "full": "គណិតវិទ្យា — ពីជគណិត",      "group": "math"},
    {"key": "ma_stat",     "name": "ស្ថិតិ (គណិត)",        "full": "គណិតវិទ្យា — ស្ថិតិ",        "group": "math"},
    {"key": "science",     "name": "វិទ្យាសាស្ត្រ",         "full": "វិទ្យាសាស្ត្រ",               "group": "single"},
    {"key": "social",      "name": "សិក្សាសង្គម",          "full": "សិក្សាសង្គម",                "group": "single"},
    {"key": "pe_home_art", "name": "គេហវិទ្យា-សិល្បៈ",     "full": "គេហវិទ្យា-អប់រំសិល្បៈ",       "group": "pe"},
    {"key": "pe_sport",    "name": "អប់រំកាយ-កីឡា",       "full": "អប់រំកាយ-កីឡា",             "group": "pe"},
    {"key": "pe_health",   "name": "សុខភាព-អនាម័យ",       "full": "សុខភាព-អនាម័យ",             "group": "pe"},
    {"key": "lifeskills",  "name": "អប់រំបំណិនជីវិត",      "full": "អប់រំបំណិនជីវិត",            "group": "single"},
    {"key": "foreign",     "name": "ភាសាបរទេស",          "full": "ភាសាបរទេស",                "group": "single"},
]

# 12 Official Semester Exam Subjects (exact match to app.js SEMESTER_EXAM_SUBJECTS)
SEMESTER_EXAM_SUBJECTS: List[Dict[str, str]] = [
    {"key": "kh_read",      "name": "អំណាន",         "full": "ប្រឡងឆមាស — អំណាន"},
    {"key": "kh_dictation", "name": "តាមអាន",        "full": "ប្រឡងឆមាស — តាមអាន"},
    {"key": "kh_essay",     "name": "តែងសេចក្ដី",    "full": "ប្រឡងឆមាស — តែងសេចក្ដី"},
    {"key": "math",         "name": "គណិត",          "full": "ប្រឡងឆមាស — គណិតវិទ្យា"},
    {"key": "science",      "name": "វិទ្យាសាស្ត្រ",   "full": "ប្រឡងឆមាស — វិទ្យាសាស្ត្រ"},
    {"key": "moral",        "name": "សីលធម៌",        "full": "ប្រឡងឆមាស — សីលធម៌"},
    {"key": "geography",    "name": "ភូមិ",          "full": "ប្រឡងឆមាស — ភូមិវិទ្យា"},
    {"key": "history",      "name": "ប្រវត្តិ",       "full": "ប្រឡងឆមាស — ប្រវត្តិវិទ្យា"},
    {"key": "drawing",      "name": "គំនូរ",          "full": "ប្រឡងឆមាស — គំនូរ"},
    {"key": "sport",        "name": "កីឡា",          "full": "ប្រឡងឆមាស — កីឡា"},
    {"key": "craft",        "name": "ហត្ថកម្ម",       "full": "ប្រឡងឆមាស — ហត្ថកម្ម"},
    {"key": "lifeskills",   "name": "បំណិនជីវិត",    "full": "ប្រឡងឆមាស — បំណិនជីវិត"},
]

CAMBODIA_FIXED_HOLIDAYS: Dict[str, str] = {
    "1-1": "ទិវាចូលឆ្នាំសកល",
    "1-7": "ទិវាជ័យជម្នះលើរបបប្រល័យពូជសាសន៍",
    "3-8": "ទិវាអន្តរជាតិនារី",
    "4-13": "ពិធីបុណ្យចូលឆ្នាំថ្មីប្រពៃណីជាតិ",
    "4-14": "ពិធីបុណ្យចូលឆ្នាំថ្មីប្រពៃណីជាតិ",
    "4-15": "ពិធីបុណ្យចូលឆ្នាំថ្មីប្រពៃណីជាតិ",
    "4-16": "ពិធីបុណ្យចូលឆ្នាំថ្មីប្រពៃណីជាតិ",
    "5-1": "ទិវាពលកម្មអន្តរជាតិ",
    "5-14": "ព្រះរាជពិធីបុណ្យចម្រើនព្រះជន្ម ព្រះមហាក្សត្រ",
    "6-18": "ព្រះរាជពិធីបុណ្យចម្រើនព្រះជន្ម សម្តេចព្រះមហាក្សត្រី",
    "9-24": "ទិវាប្រកាសរដ្ឋធម្មនុញ្ញ",
    "10-15": "ទិវាគោរពព្រះវិញ្ញាណក្ខន្ធ ព្រះបរមរតនកោដ្ឋ",
    "10-29": "ព្រះរាជពិធីគ្រងព្រះបរមរាជសម្បត្តិ",
    "11-9": "ពិធីបុណ្យឯករាជ្យជាតិ",
}

CAMBODIA_YEARLY_HOLIDAYS: Dict[int, Dict[str, str]] = {
    2025: {
        "5-12": "ពិធីបុណ្យវិសាខបូជា",
        "5-16": "ព្រះរាជពិធីច្រត់ព្រះនង្គ័ល",
        "9-21": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "9-22": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "9-23": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "11-4": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
        "11-5": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
        "11-6": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
    },
    2026: {
        "5-1": "ពិធីបុណ្យវិសាខបូជា",
        "5-5": "ព្រះរាជពិធីច្រត់ព្រះនង្គ័ល",
        "10-10": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "10-11": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "10-12": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "11-23": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
        "11-24": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
        "11-25": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
    },
    2027: {
        "5-20": "ពិធីបុណ្យវិសាខបូជា",
        "5-24": "ព្រះរាជពិធីច្រត់ព្រះនង្គ័ល",
        "9-29": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "9-30": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "10-1": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "11-12": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
        "11-13": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
        "11-14": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
    },
    2028: {
        "5-8": "ពិធីបុណ្យវិសាខបូជា",
        "5-12": "ព្រះរាជពិធីច្រត់ព្រះនង្គ័ល",
        "9-18": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "9-19": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "9-20": "ពិធីបុណ្យភ្ជុំបិណ្ឌ",
        "11-1": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
        "11-2": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
        "11-3": "ពិធីបុណ្យអុំទូក បណ្តែតប្រទីប",
    },
}

_KHMER_DIGITS = "០១២៣៤៥៦៧៨៩"
_KHMER_TO_ARABIC = str.maketrans(_KHMER_DIGITS, "0123456789")
_ARABIC_TO_KHMER = str.maketrans("0123456789", _KHMER_DIGITS)


def to_khmer_num(val: object) -> str:
    if val is None:
        return ""
    return str(val).translate(_ARABIC_TO_KHMER)


def normalize_number_text(raw: str) -> str:
    if raw is None:
        return ""
    s = str(raw).strip().translate(_KHMER_TO_ARABIC)
    s = s.replace(",", ".")
    return s


def parse_validated_score(raw: str, max_score: float = 10.0) -> Tuple[bool, Optional[float | int], str]:
    """
    Validate score input (accepts Arabic & Khmer numerals, comma or dot decimal).
    Uses exact decimal half-up rounding to 1 decimal place (matches JS Math.round(x*10)/10).
    Returns (is_valid, normalized_number, error_message).
    """
    text = normalize_number_text(raw)
    if not text or not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text):
        return (
            False,
            None,
            f"⚠️ ទម្រង់ពិន្ទុមិនត្រឹមត្រូវ!\nសូមវាយជាលេខពី 0 ដល់ {max_score:g} (ឧ. 8 ឬ 8.5 ឬ ៩.៥)។",
        )
    try:
        dec = Decimal(text)
    except InvalidOperation:
        return (
            False,
            None,
            f"⚠️ មិនអាចបំប្លែងជាលេខបានទេ! សូមវាយពី 0 ដល់ {max_score:g}។",
        )
    if not dec.is_finite():
        return False, None, "⚠️ តម្លៃពិន្ទុមិនត្រឹមត្រូវ!"
    max_dec = Decimal(str(max_score))
    if dec < Decimal("0") or dec > max_dec:
        return (
            False,
            None,
            f"⚠️ ពិន្ទុត្រូវស្ថិតនៅចន្លោះពី 0 ដល់ {max_score:g} ប៉ុណ្ណោះ (អ្នកបានវាយ {float(dec):g})។",
        )
    rounded_dec = dec.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if rounded_dec == rounded_dec.to_integral_value():
        return True, int(rounded_dec), ""
    return True, float(rounded_dec), ""


def get_holiday_name(d: date) -> Optional[str]:
    key = f"{d.month}-{d.day}"
    if key in CAMBODIA_FIXED_HOLIDAYS:
        return CAMBODIA_FIXED_HOLIDAYS[key]
    return CAMBODIA_YEARLY_HOLIDAYS.get(d.year, {}).get(key)


def is_off_day(d: date) -> Tuple[bool, Optional[str]]:
    # Python weekday(): Monday=0 .. Sunday=6
    if d.weekday() == 6:
        return True, "ថ្ងៃអាទិត្យ"
    hol = get_holiday_name(d)
    if hol:
        return True, hol
    return False, None


def format_khmer_date(d: date) -> str:
    js_dow = (d.weekday() + 1) % 7
    dow_name = KHMER_DAYS_OF_WEEK_FULL[js_dow]
    m_name = KHMER_MONTH_NAMES[d.month - 1]
    return f"ថ្ងៃ{dow_name} ទី{to_khmer_num(f'{d.day:02d}')} ខែ{m_name} ឆ្នាំ{to_khmer_num(d.year)}"


def normalize_class_token(token: str) -> str:
    """
    Normalize aliases like '0', 'មត្តេយ្យ', '1', 'ថ្នាក់ទី១', 'CLS_G1' to canonical class IDs.
    """
    t = str(token or "").strip().translate(_KHMER_TO_ARABIC)
    if not t:
        return ""
    low = t.lower()
    if low == "*":
        return "*"
    if t.startswith("CLS_"):
        return t
    if low in {"0", "k", "kindergarten", "មត្តេយ្យ", "ថ្នាក់មត្តេយ្យ", "មត្តេយ្យ១"}:
        return "CLS_មត្តេយ្យ១"
    m = re.search(r"([1-6])", t)
    if m and ("g" in low or "ថ្នាក់" in t or t.isdigit()):
        return f"CLS_G{m.group(1)}"
    return t


TEACHER_CLASS_ENV_KEYS: List[Tuple[str, Tuple[str, ...]]] = [
    ("CLS_មត្តេយ្យ១", ("TEACHER_KINDERGARTEN_IDS", "TEACHER_K_IDS", "TEACHER_G0_IDS", "TEACHER_PRESCHOOL_IDS")),
    ("CLS_G1", ("TEACHER_G1_IDS", "TEACHER_GRADE1_IDS", "TEACHER_1_IDS")),
    ("CLS_G2", ("TEACHER_G2_IDS", "TEACHER_GRADE2_IDS", "TEACHER_2_IDS")),
    ("CLS_G3", ("TEACHER_G3_IDS", "TEACHER_GRADE3_IDS", "TEACHER_3_IDS")),
    ("CLS_G4", ("TEACHER_G4_IDS", "TEACHER_GRADE4_IDS", "TEACHER_4_IDS")),
    ("CLS_G5", ("TEACHER_G5_IDS", "TEACHER_GRADE5_IDS", "TEACHER_5_IDS")),
    ("CLS_G6", ("TEACHER_G6_IDS", "TEACHER_GRADE6_IDS", "TEACHER_6_IDS")),
]


def parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "y"}


def parse_int_list_text(raw: str) -> List[int]:
    text = (raw or "").strip()
    if not text:
        return []
    result: List[int] = []
    for part in re.split(r"[,;\s]+", text):
        part = part.strip()
        if not part:
            continue
        if re.fullmatch(r"-?\d+", part):
            uid = int(part)
            if uid not in result:
                result.append(uid)
    return result


def parse_int_list_env(name: str) -> List[int]:
    return parse_int_list_text(os.getenv(name, ""))


def parse_admin_ids_from_env() -> List[int]:
    """Read both ADMIN_IDS (preferred) and ADMIN_USER_IDS (legacy) and merge cleanly."""
    merged: List[int] = []
    for key in ("ADMIN_IDS", "ADMIN_USER_IDS"):
        for uid in parse_int_list_env(key):
            if uid not in merged:
                merged.append(uid)
    return merged


def parse_per_class_teacher_env() -> Dict[int, List[str]]:
    """Read per-class env vars such as TEACHER_KINDERGARTEN_IDS, TEACHER_G1_IDS..TEACHER_G6_IDS."""
    mapping: Dict[int, List[str]] = {}
    for cls_id, env_names in TEACHER_CLASS_ENV_KEYS:
        for env_name in env_names:
            for uid in parse_int_list_env(env_name):
                existing = mapping.setdefault(uid, [])
                if cls_id not in existing:
                    existing.append(cls_id)
    return mapping


def build_teacher_class_map(raw_map: Optional[str] = None) -> Dict[int, List[str]]:
    """Combine per-class env variables (TEACHER_G1_IDS, ...) with TEACHER_CLASS_MAP."""
    combined = parse_per_class_teacher_env()
    extra = parse_teacher_class_map(raw_map)
    for uid, tokens in extra.items():
        existing = combined.setdefault(uid, [])
        for tok in tokens:
            if tok and tok not in existing:
                existing.append(tok)
    return combined


def parse_teacher_class_map(raw: Optional[str] = None) -> Dict[int, List[str]]:
    """
    Parse TEACHER_CLASS_MAP from env.
    Supports either:
      - JSON: '{"12345": "CLS_G1", "67890": ["CLS_G2", "CLS_G3"]}'
      - CSV/Semicolon: '12345:CLS_G1,67890:CLS_G2|CLS_G3'
    """
    text = (os.getenv("TEACHER_CLASS_MAP", "") if raw is None else raw).strip()
    mapping: Dict[int, List[str]] = {}
    if not text:
        return mapping

    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if not re.fullmatch(r"-?\d+", str(k).strip()):
                        continue
                    uid = int(str(k).strip())
                    items = v if isinstance(v, list) else [v]
                    normed = [normalize_class_token(str(x)) for x in items if str(x).strip()]
                    if normed:
                        mapping[uid] = normed
                return mapping
        except Exception:
            pass

    for entry in re.split(r"[,;\n]+", text):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        uid_str, cls_part = entry.split(":", 1)
        uid_str = uid_str.strip()
        if not re.fullmatch(r"-?\d+", uid_str):
            continue
        uid = int(uid_str)
        tokens = [normalize_class_token(x) for x in re.split(r"[|+]", cls_part) if x.strip()]
        if tokens:
            existing = mapping.setdefault(uid, [])
            for tok in tokens:
                if tok and tok not in existing:
                    existing.append(tok)
    return mapping


@dataclass
class BotConfig:
    bot_token: str
    firebase_url: str
    firebase_root: str
    firebase_secret: str
    google_credentials_path: str
    academic_year: str
    admin_user_ids: List[int] = field(default_factory=list)
    teacher_class_map: Dict[int, List[str]] = field(default_factory=dict)
    allow_unmapped_users: bool = False
    restrict_private_chat_only: bool = True
    admin_notify_default: bool = True
    max_score: float = 10.0

    @classmethod
    def from_env(cls, require_token: bool = True) -> "BotConfig":
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        if require_token and (not token or token == "your_telegram_bot_token_here"):
            raise ValueError(
                "TELEGRAM_BOT_TOKEN មិនទាន់បានកំណត់ក្នុង .env ទេ! "
                "សូមចម្លង .env.example ទៅ .env ហើយបំពេញ Token ពី @BotFather។"
            )
        fb_url = os.getenv(
            "FIREBASE_DATABASE_URL",
            "https://banloung-school-db-default-rtdb.firebaseio.com",
        ).strip().rstrip("/")
        fb_root = os.getenv("FIREBASE_ROOT_NODE", "banloung_school_db").strip().strip("/")
        fb_secret = os.getenv("FIREBASE_DATABASE_SECRET", "").strip()
        g_creds = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        year = os.getenv("KHMER_ACADEMIC_YEAR", "២០២៦-២០២៧").strip()
        admins = parse_admin_ids_from_env()
        tmap = build_teacher_class_map()
        allow_unmapped = parse_bool_env("ALLOW_UNMAPPED_USERS", False)
        private_only = parse_bool_env("RESTRICT_PRIVATE_CHAT_ONLY", True)
        notify_default = parse_bool_env("ADMIN_NOTIFY_ON_SAVE", True)
        try:
            max_sc = float(os.getenv("MAX_SCORE", "10").strip() or "10")
            if max_sc <= 0:
                max_sc = 10.0
        except ValueError:
            max_sc = 10.0

        return cls(
            bot_token=token,
            firebase_url=fb_url,
            firebase_root=fb_root,
            firebase_secret=fb_secret,
            google_credentials_path=g_creds,
            academic_year=year,
            admin_user_ids=admins,
            teacher_class_map=tmap,
            allow_unmapped_users=allow_unmapped,
            restrict_private_chat_only=private_only,
            admin_notify_default=notify_default,
            max_score=max_sc,
        )

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_user_ids

    def get_mapped_classes_for_user(self, user_id: int) -> Optional[List[str]]:
        """
        Return list of allowed class IDs/grades, None for ALL classes, or [] if denied.
        """
        if self.is_admin(user_id):
            return None  # Admin can access all classes
        mapped = self.teacher_class_map.get(user_id)
        if mapped:
            if "*" in mapped:
                return None
            return mapped
        if self.allow_unmapped_users:
            return None
        return []
