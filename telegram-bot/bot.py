# -*- coding: utf-8 -*-
"""
Ban Loung Primary School Telegram Bot (ប្រព័ន្ធគ្រប់គ្រងសាលាបឋមសិក្សា បាន្លួង)
Allows homeroom teachers to submit daily attendance and student scores in private chat
with instant non-destructive sync to Firebase Realtime Database, and gives Admins
real-time monitoring and completion notifications.
"""

from __future__ import annotations

import calendar
import html
import logging
import os
import re
import shutil
import sys
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from dotenv import load_dotenv

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatType, ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import (
    BASE_DIR,
    BotConfig,
    KHMER_DAYS_OF_WEEK_SHORT,
    KHMER_MONTH_NAMES,
    SCORE_SKILLS,
    SEMESTER_EXAM_SUBJECTS,
    format_khmer_date,
    get_holiday_name,
    is_off_day,
    normalize_class_token,
    now_kh,
    parse_validated_score,
    to_khmer_num,
    today_kh,
)
from firebase_client import ClassMeta, FirebaseSchoolClient, StudentLite
from state_store import BotStateStore

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("banloung-bot")

# Academic month display order (Nov -> Oct)
ACADEMIC_MONTH_ORDER = [11, 12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
ATTENDANCE_PAGE_SIZE = 10
SCORE_JUMP_PAGE_SIZE = 12


def esc(text: object) -> str:
    return html.escape("" if text is None else str(text), quote=False)


def status_icon(code: str) -> str:
    if code == "L":
        return "🟡 ច្បាប់ (P)"
    if code == "A":
        return "🔴 អវត្តមាន (A)"
    return "✅ វត្តមាន"


def next_att_status(code: str) -> str:
    if code == "P":
        return "L"
    if code == "L":
        return "A"
    return "P"


def default_year_for_academic_month(month_num: int, academic_year: str) -> int:
    # e.g. "២០២៦-២០២៧" -> 2026 for Oct/Nov/Dec, 2027 for Jan..Sep
    clean = academic_year.translate(str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789"))
    try:
        start_y = int(clean.split("-")[0])
    except Exception:
        start_y = today_kh().year
    if month_num >= 10:
        return start_y
    return start_y + 1


def format_score_val(v: Any) -> str:
    if v is None or v == "":
        return "-"
    try:
        f = float(v)
        if f == int(f):
            return str(int(f))
        return f"{f:.1f}"
    except Exception:
        return str(v)


def _trim_tg_html(text: str, limit: int = 3900) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 30] + "\n... (ទិន្នន័យត្រូវបានកាត់សង្ខេប)"


class SchoolTelegramBot:
    def __init__(
        self,
        config: BotConfig,
        firebase: FirebaseSchoolClient,
        state_store: BotStateStore,
    ) -> None:
        self.config = config
        self.firebase = firebase
        self.state_store = state_store
        self.sessions: Dict[int, Dict[str, Any]] = {}

    def get_session(self, user_id: int) -> Dict[str, Any]:
        return self.sessions.setdefault(user_id, {})

    def clear_awaiting(self, user_id: int) -> None:
        sess = self.get_session(user_id)
        sess.pop("awaiting", None)
        sess.pop("att_reason_target", None)

    async def get_allowed_classes_for_user(self, user_id: int) -> List[ClassMeta]:
        all_classes = await self.firebase.get_active_classes()
        allowed_tokens = self.config.get_mapped_classes_for_user(user_id)
        if allowed_tokens is None:
            return all_classes
        if not allowed_tokens:
            return []
        matched: List[ClassMeta] = []
        for cls in all_classes:
            cls_tokens = {
                cls.id,
                normalize_class_token(cls.grade),
                cls.grade.strip(),
            }
            if any(tok in cls_tokens for tok in allowed_tokens):
                matched.append(cls)
        return matched

    async def safe_reply(
        self,
        update: Update,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
        prefer_edit: bool = True,
    ) -> None:
        text = _trim_tg_html(text)
        query = update.callback_query
        if query and prefer_edit and query.message:
            try:
                await query.edit_message_text(
                    text=text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=reply_markup,
                )
                return
            except BadRequest as e:
                if "message is not modified" in str(e).lower():
                    return
                logger.warning("edit_message_text fallback: %s", e)
        if update.effective_message:
            await update.effective_message.reply_text(
                text=text,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup,
            )

    async def _send_unmapped_waiting_notice(self, update: Update, user_id: int) -> None:
        if update.callback_query:
            try:
                await update.callback_query.answer("⏳ គណនីកំពុងរង់ចាំការកំណត់សិទ្ធិ!", show_alert=False)
            except Exception:
                pass
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🆔 មើល User ID របស់ខ្ញុំ", callback_data="menu:myid")]
        ])
        msg = (
            "⏳ <b>គណនីរបស់អ្នកកំពុងរង់ចាំការកំណត់សិទ្ធិ (មិនទាន់ភ្ជាប់ថ្នាក់រៀន)</b>\n\n"
            f"🆔 <b>Telegram User ID របស់អ្នកគឺ៖</b> <code>{user_id}</code>\n\n"
            "📌 ដើម្បីការពារទិន្នន័យតាមគោលការណ៍ «ថ្នាក់ណាមើល និងធ្វើបានតែថ្នាក់ហ្នឹង» "
            "សូមផ្ញើលេខ ID ខាងលើទៅកាន់ <b>អ្នកគ្រប់គ្រងសាលា (Admin)</b> ដើម្បីបញ្ចូលក្នុងឯកសារ <code>.env</code> "
            "(ដូចជា <code>TEACHER_G1_IDS</code>..<code>TEACHER_G6_IDS</code>, <code>TEACHER_KINDERGARTEN_IDS</code> ឬ <code>ADMIN_IDS</code>) រួចចាប់ផ្ដើម Bot ឡើងវិញ។"
        )
        await self.safe_reply(update, msg, reply_markup=kb)

    async def _guard_private_and_access(
        self, update: Update, require_teacher_or_admin: bool = True
    ) -> Optional[List[ClassMeta]]:
        user = update.effective_user
        chat = update.effective_chat
        if not user or not chat:
            return None

        if self.config.restrict_private_chat_only and chat.type != ChatType.PRIVATE:
            bot_username = update.get_bot().username
            kb = None
            if bot_username:
                kb = InlineKeyboardMarkup([
                    [InlineKeyboardButton("💬 ចូល Chat ផ្ទាល់ខ្លួនជាមួយ Bot", url=f"https://t.me/{bot_username}")]
                ])
            msg = (
                "🔒 <b>ដើម្បីសុវត្ថិភាពទិន្នន័យសិស្ស និងពិន្ទុ</b>\n"
                "សូមប្រើមុខងារចុះវត្តមាន និងបញ្ចូលពិន្ទុនៅក្នុង <b>Chat ផ្ទាល់ខ្លួន (Private Chat)</b> ជាមួយ Bot ប៉ុណ្ណោះ។"
            )
            if update.callback_query:
                await update.callback_query.answer("សូមប្រើក្នុង Private Chat ជាមួយ Bot!", show_alert=True)
            else:
                await self.safe_reply(update, msg, reply_markup=kb, prefer_edit=False)
            return None

        if not require_teacher_or_admin:
            return []

        mapped_tokens = self.config.get_mapped_classes_for_user(user.id)
        if mapped_tokens is not None and len(mapped_tokens) == 0 and not self.config.is_admin(user.id):
            await self._send_unmapped_waiting_notice(update, user.id)
            return None

        try:
            allowed = await self.get_allowed_classes_for_user(user.id)
        except Exception as e:
            logger.exception("Firebase load classes failed")
            await self.safe_reply(
                update,
                f"⚠️ មិនអាចភ្ជាប់ទៅ Firebase Realtime Database បានទេនៅពេលនេះ។\n<code>{esc(e)}</code>",
            )
            return None

        if not allowed and not self.config.is_admin(user.id):
            await self._send_unmapped_waiting_notice(update, user.id)
            return None

        return allowed

    # ------------------------------------------------------------------
    # Command Handlers
    # ------------------------------------------------------------------

    async def cmd_myid(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if not user:
            return
        is_adm = self.config.is_admin(user.id)
        mapped = self.config.teacher_class_map.get(user.id, [])
        if is_adm:
            role_text = "🛡️ អ្នកគ្រប់គ្រង (Admin — មើលគ្រប់ថ្នាក់)"
            hint_line = ""
        elif mapped:
            role_text = f"👨‍🏫 គ្រូបន្ទុកថ្នាក់ ({', '.join(mapped)}) — ចាក់សោតែថ្នាក់ខ្លួនឯង"
            hint_line = ""
        elif self.config.allow_unmapped_users:
            role_text = "🔓 អ្នកប្រើទូទៅ (ALLOW_UNMAPPED_USERS=true)"
            hint_line = ""
        else:
            role_text = "⏳ កំពុងរង់ចាំការកំណត់សិទ្ធិ (មិនទាន់ភ្ជាប់ថ្នាក់)"
            hint_line = (
                "\n\n📌 សូមផ្ញើលេខ <b>User ID</b> ខាងលើទៅអ្នកគ្រប់គ្រង ដើម្បីដាក់ក្នុង <code>.env</code> "
                "(ឧ. <code>TEACHER_G1_IDS</code>..<code>TEACHER_G6_IDS</code> ឬ <code>ADMIN_IDS</code>)។"
            )
        text = (
            "🆔 <b>ព័ត៌មាន Telegram User ID របស់អ្នក</b>\n\n"
            f"• ឈ្មោះ៖ <b>{esc(user.full_name)}</b>\n"
            f"• User ID៖ <code>{user.id}</code>\n"
            f"• ស្ថានភាព៖ {esc(role_text)}"
            f"{hint_line}"
        )
        await self.safe_reply(update, text, prefer_edit=False)

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        is_adm = bool(user and self.config.is_admin(user.id))
        text = (
            "📖 <b>ការណែនាំប្រើប្រាស់ Bot សាលាបឋមសិក្សា បាន្លួង</b>\n\n"
            "• <code>/menu</code> ឬ <code>/start</code> — បើកម៉ឺនុយដើម\n"
            "• <code>/attendance</code> — ចុះវត្តមានសិស្សប្រចាំថ្ងៃតាមថ្នាក់\n"
            "• <code>/scores</code> — បញ្ចូលពិន្ទុប្រចាំខែ ឬឆមាសតាមមុខវិជ្ជា\n"
            "• <code>/cancel</code> — បោះបង់ការវាយបញ្ចូលបច្ចុប្បន្ន\n"
            "• <code>/myid</code> — បង្ហាញ Telegram User ID របស់អ្នក\n"
        )
        if is_adm:
            text += (
                "\n🛡️ <b>សម្រាប់អ្នកគ្រប់គ្រង (Admin)៖</b>\n"
                "• <code>/admin</code> — បើកផ្ទាំងតាមដានវត្តមាន ពិន្ទុ និងកំណត់ការជូនដំណឹង\n"
            )
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home")]])
        await self.safe_reply(update, text, reply_markup=kb, prefer_edit=False)

    async def cmd_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if user:
            self.clear_awaiting(user.id)
        await self.show_main_menu(update, prefer_edit=False)

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if user:
            self.clear_awaiting(user.id)
        await self.show_main_menu(update, prefer_edit=False)

    async def cmd_attendance(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if user:
            self.clear_awaiting(user.id)
        allowed = await self._guard_private_and_access(update)
        if allowed is None:
            return
        await self._enter_attendance(update, user.id, allowed, prefer_edit=False)

    async def cmd_scores(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if user:
            self.clear_awaiting(user.id)
        allowed = await self._guard_private_and_access(update)
        if allowed is None:
            return
        await self._enter_scores(update, user.id, allowed, prefer_edit=False)

    async def cmd_admin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if not user:
            return
        self.clear_awaiting(user.id)
        if not self.config.is_admin(user.id):
            await self.safe_reply(
                update,
                f"🚫 មុខងារនេះសម្រាប់តែ <b>អ្នកគ្រប់គ្រង (Admin)</b> ប៉ុណ្ណោះ។\n🆔 ID របស់អ្នក៖ <code>{user.id}</code>",
                prefer_edit=False,
            )
            return
        await self._show_admin_menu(update, prefer_edit=False)

    async def show_main_menu(self, update: Update, prefer_edit: bool = True) -> None:
        user = update.effective_user
        if not user:
            return
        allowed = await self._guard_private_and_access(update)
        if allowed is None:
            return

        is_adm = self.config.is_admin(user.id)
        t_today = today_kh()
        if is_adm:
            role_line = f"🛡️ តួនាទី៖ <b>អ្នកគ្រប់គ្រង (Admin)</b> — គ្រប់ថ្នាក់ ({len(allowed)} ថ្នាក់)"
            rows: List[List[InlineKeyboardButton]] = [
                [
                    InlineKeyboardButton("📝 ចុះវត្តមាន", callback_data="att:entry"),
                    InlineKeyboardButton("📊 បញ្ចូលពិន្ទុ", callback_data="scr:entry"),
                ],
                [InlineKeyboardButton("🛡️ ផ្ទាំងអ្នកគ្រប់គ្រង (Admin)", callback_data="adm:menu")],
            ]
        elif len(allowed) == 1:
            c = allowed[0]
            role_line = (
                f"👨‍🏫 ថ្នាក់បន្ទុក៖ <b>{esc(c.grade)}</b> (គ្រូ៖ {esc(c.teacher)})\n"
                f"🔒 សិទ្ធិប្រើប្រាស់៖ <i>ចាក់សោឱ្យមើល និងធ្វើបានតែ <b>{esc(c.grade)}</b> ប៉ុណ្ណោះ</i>"
            )
            rows = [
                [InlineKeyboardButton(f"📝 ចុះវត្តមាន ({c.grade})", callback_data="att:entry")],
                [InlineKeyboardButton(f"📊 បញ្ចូលពិន្ទុ ({c.grade})", callback_data="scr:entry")],
            ]
        else:
            grades_str = ", ".join(c.grade for c in allowed)
            role_line = (
                f"👨‍🏫 ថ្នាក់ដែលអាចប្រើ៖ <b>{esc(grades_str)}</b>\n"
                "🔒 សិទ្ធិប្រើប្រាស់៖ <i>ចាក់សោឱ្យមើល និងធ្វើបានតែថ្នាក់ដែលបានកំណត់ប៉ុណ្ណោះ</i>"
            )
            rows = [
                [
                    InlineKeyboardButton("📝 ចុះវត្តមាន", callback_data="att:entry"),
                    InlineKeyboardButton("📊 បញ្ចូលពិន្ទុ", callback_data="scr:entry"),
                ]
            ]

        text = (
            "🏫 <b>ប្រព័ន្ធគ្រប់គ្រងសាលាបឋមសិក្សា បាន្លួង</b>\n"
            f"📅 {format_khmer_date(t_today)}\n"
            f"{role_line}\n"
            "━━━━━━━━━━━━━━━\n"
            "សូមជ្រើសរើសមុខងារខាងក្រោម៖"
        )

        rows.append([
            InlineKeyboardButton("🔄 ធ្វើបច្ចុប្បន្នភាពទិន្នន័យ", callback_data="menu:refresh"),
            InlineKeyboardButton("🆔 User ID", callback_data="menu:myid"),
        ])

        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(rows), prefer_edit=prefer_edit)

    # ------------------------------------------------------------------
    # ATTENDANCE WORKFLOW
    # ------------------------------------------------------------------

    async def _enter_attendance(
        self, update: Update, user_id: int, allowed: List[ClassMeta], prefer_edit: bool = True
    ) -> None:
        if not allowed:
            await self.safe_reply(update, "⚠️ មិនមានថ្នាក់រៀនសម្រាប់ឆ្នាំសិក្សានេះទេ។", prefer_edit=prefer_edit)
            return
        if len(allowed) == 1 and not self.config.is_admin(user_id):
            await self._show_att_month_menu(update, user_id, allowed[0], prefer_edit=prefer_edit)
            return

        buttons: List[List[InlineKeyboardButton]] = []
        row: List[InlineKeyboardButton] = []
        for cls in allowed:
            row.append(
                InlineKeyboardButton(
                    f"🏫 {cls.grade} ({cls.student_count})",
                    callback_data=f"att:c:{cls.index}",
                )
            )
            if len(row) == 2:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)
        buttons.append([InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home")])

        text = (
            "📝 <b>ចុះវត្តមានសិស្សប្រចាំថ្ងៃ</b>\n"
            "សូមជ្រើសរើស <b>ថ្នាក់រៀន</b> ខាងក្រោម៖"
        )
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(buttons), prefer_edit=prefer_edit)

    async def _show_att_month_menu(
        self,
        update: Update,
        user_id: int,
        cls: ClassMeta,
        selected_year: Optional[int] = None,
        prefer_edit: bool = True,
    ) -> None:
        sess = self.get_session(user_id)
        sess["att_class_idx"] = cls.index
        t_today = today_kh()
        if selected_year is not None:
            sess["att_picker_year"] = selected_year

        rows: List[List[InlineKeyboardButton]] = [
            [
                InlineKeyboardButton(
                    f"⚡ ថ្ងៃនេះ ({to_khmer_num(f'{t_today.day:02d}')} {KHMER_MONTH_NAMES[t_today.month - 1]} {to_khmer_num(t_today.year)})",
                    callback_data=f"att:d:{cls.index}:{t_today.isoformat()}",
                )
            ]
        ]

        # Allow quick year override if needed
        if selected_year is None:
            year_note = "តាមឆ្នាំសិក្សាស្វ័យប្រវត្តិ (២០២៦-២០២៧)"
            rows.append([
                InlineKeyboardButton("📆 ប្រើឆ្នាំ ២០២៦", callback_data=f"att:yr:{cls.index}:2026"),
                InlineKeyboardButton("📆 ប្រើឆ្នាំ ២០២៧", callback_data=f"att:yr:{cls.index}:2027"),
            ])
        else:
            year_note = f"ឆ្នាំ {to_khmer_num(selected_year)} ({selected_year})"
            other_yr = 2027 if selected_year == 2026 else 2026
            rows.append([
                InlineKeyboardButton(f"✓ ឆ្នាំ {to_khmer_num(selected_year)}", callback_data="noop"),
                InlineKeyboardButton(f"ប្ដូរទៅ {to_khmer_num(other_yr)}", callback_data=f"att:yr:{cls.index}:{other_yr}"),
                InlineKeyboardButton("ស្វ័យប្រវត្តិ", callback_data=f"att:yr:{cls.index}:auto"),
            ])

        m_row: List[InlineKeyboardButton] = []
        for m_num in ACADEMIC_MONTH_ORDER:
            y_val = selected_year if selected_year else default_year_for_academic_month(m_num, cls.academic_year)
            m_name = KHMER_MONTH_NAMES[m_num - 1]
            m_row.append(
                InlineKeyboardButton(
                    f"{m_name} {str(y_val)[2:]}",
                    callback_data=f"att:m:{cls.index}:{y_val}:{m_num}",
                )
            )
            if len(m_row) == 3:
                rows.append(m_row)
                m_row = []
        if m_row:
            rows.append(m_row)

        nav_row: List[InlineKeyboardButton] = []
        if self.config.is_admin(user_id) or len(await self.get_allowed_classes_for_user(user_id)) > 1:
            nav_row.append(InlineKeyboardButton("⬅️ ប្ដូរថ្នាក់", callback_data="att:entry"))
        nav_row.append(InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home"))
        rows.append(nav_row)

        text = (
            "📝 <b>ចុះវត្តមានសិស្ស — ជ្រើសរើសខែ ឬថ្ងៃនេះ</b>\n"
            f"🏫 ថ្នាក់៖ <b>{esc(cls.grade)}</b> (គ្រូ៖ {esc(cls.teacher)})\n"
            f"📆 កំណត់ឆ្នាំ៖ {year_note}"
        )
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(rows), prefer_edit=prefer_edit)

    async def _show_att_day_menu(
        self, update: Update, user_id: int, cls: ClassMeta, year: int, month: int
    ) -> None:
        sess = self.get_session(user_id)
        sess["att_class_idx"] = cls.index
        recorded_dates = await self.firebase.get_month_recorded_dates(cls.index, year, month)
        days_in_month = calendar.monthrange(year, month)[1]
        t_today = today_kh()
        m_name = KHMER_MONTH_NAMES[month - 1]

        rows: List[List[InlineKeyboardButton]] = []
        day_row: List[InlineKeyboardButton] = []
        for d in range(1, days_in_month + 1):
            d_obj = date(year, month, d)
            d_str = d_obj.isoformat()
            off, _ = is_off_day(d_obj)
            is_saved = d_str in recorded_dates
            if d_obj == t_today:
                label = f"📍{d}" + ("✅" if is_saved else "")
            elif is_saved:
                label = f"✅{d}"
            elif off:
                label = f"🔴{d}"
            else:
                label = f"{d}"
            day_row.append(InlineKeyboardButton(label, callback_data=f"att:d:{cls.index}:{d_str}"))
            if len(day_row) == 6:
                rows.append(day_row)
                day_row = []
        if day_row:
            rows.append(day_row)

        rows.append([
            InlineKeyboardButton("⬅️ ជ្រើសខែផ្សេង", callback_data=f"att:c:{cls.index}"),
            InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home"),
        ])

        text = (
            f"📅 <b>ជ្រើសរើសថ្ងៃនៃខែ {m_name} ឆ្នាំ {to_khmer_num(year)}</b>\n"
            f"🏫 ថ្នាក់៖ <b>{esc(cls.grade)}</b>\n\n"
            "សម្គាល់៖ <code>✅</code> បានចុះរួច | <code>📍</code> ថ្ងៃនេះ | <code>🔴</code> អាទិត្យ/បុណ្យជាតិ"
        )
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(rows))

    async def _open_att_sheet(
        self,
        update: Update,
        user_id: int,
        cls: ClassMeta,
        date_str: str,
        page: int = 0,
        reload_from_cloud: bool = True,
    ) -> None:
        students = await self.firebase.get_class_students(cls.index)
        sess = self.get_session(user_id)
        att_sess = sess.get("att_view")

        if reload_from_cloud or not att_sess or att_sess.get("class_index") != cls.index or att_sess.get("date_str") != date_str:
            existed, records, saved_at = await self.firebase.get_class_day_attendance(cls.index, date_str)
            att_sess = {
                "class_index": cls.index,
                "date_str": date_str,
                "day_existed": existed,
                "records": records,
                "saved_at": saved_at,
                "page": page,
            }
            sess["att_view"] = att_sess
        else:
            att_sess["page"] = page

        records: Dict[str, Dict[str, str]] = att_sess["records"]
        summary = self.firebase._compute_day_summary(students, records)

        d_obj = date.fromisoformat(date_str)
        off, hol_name = is_off_day(d_obj)
        total_pages = max(1, (len(students) + ATTENDANCE_PAGE_SIZE - 1) // ATTENDANCE_PAGE_SIZE)
        page = max(0, min(page, total_pages - 1))
        att_sess["page"] = page

        excused_list: List[str] = []
        unexcused_list: List[str] = []
        for st in students:
            r = records.get(str(st.num)) or {}
            code = r.get("status", "P")
            rz = (r.get("reason") or "").strip()
            tag = f"{to_khmer_num(st.num)}. {esc(st.full_name)}" + (f" ({esc(rz)})" if rz else "")
            if code == "L":
                excused_list.append(tag)
            elif code == "A":
                unexcused_list.append(tag)

        cloud_badge = "☁️ មានទិន្នន័យក្នុងប្រព័ន្ធរួច" if att_sess["day_existed"] else "🆕 មិនទាន់រក្សាទុកថ្ងៃនេះ (លំនាំដើម៖ ✓ ទាំងអស់)"
        holiday_line = f"⚠️ <i>ថ្ងៃឈប់សម្រាក៖ {esc(hol_name)}</i>\n" if off and hol_name else ""

        lines = [
            f"📋 <b>ចុះវត្តមានប្រចាំថ្ងៃ — {esc(cls.grade)}</b>",
            f"📅 {format_khmer_date(d_obj)} (<code>{date_str}</code>)",
            holiday_line + f"🔖 ស្ថានភាព៖ {cloud_badge}",
            "",
            f"📊 សរុប៖ <b>{summary['total']}</b> | ✅ វត្តមាន៖ <b>{summary['present']}</b> | 🟡 ច្បាប់៖ <b>{summary['excused']}</b> | 🔴 អវត្តមាន៖ <b>{summary['unexcused']}</b>",
        ]
        if excused_list:
            lines.append("🟡 <b>មានច្បាប់៖</b> " + ", ".join(excused_list[:10]) + (" ..." if len(excused_list) > 10 else ""))
        if unexcused_list:
            lines.append("🔴 <b>អវត្តមាន៖</b> " + ", ".join(unexcused_list[:10]) + (" ..." if len(unexcused_list) > 10 else ""))

        lines.append("")
        lines.append(f"👇 ចុចលើឈ្មោះសិស្សដើម្បីប្ដូរ (ទំព័រ {page + 1}/{total_pages}) — <i>រក្សាទុកចូល Firebase ស្វ័យប្រវត្តិ</i>")

        start = page * ATTENDANCE_PAGE_SIZE
        end = start + ATTENDANCE_PAGE_SIZE
        rows: List[List[InlineKeyboardButton]] = []
        for st in students[start:end]:
            st_code = (records.get(str(st.num)) or {}).get("status", "P")
            btn_text = f"{to_khmer_num(st.num)}. {st.full_name} — {status_icon(st_code)}"
            rows.append([
                InlineKeyboardButton(btn_text, callback_data=f"att:t:{cls.index}:{date_str}:{st.num}:{page}")
            ])

        if total_pages > 1:
            nav = []
            if page > 0:
                nav.append(InlineKeyboardButton("⬅️ មុន", callback_data=f"att:p:{cls.index}:{date_str}:{page - 1}"))
            nav.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
            if page + 1 < total_pages:
                nav.append(InlineKeyboardButton("បន្ទាប់ ➡️", callback_data=f"att:p:{cls.index}:{date_str}:{page + 1}"))
            rows.append(nav)

        action_row_1 = [
            InlineKeyboardButton("✅ វត្តមានទាំងអស់", callback_data=f"att:all:{cls.index}:{date_str}"),
            InlineKeyboardButton("💾 រក្សាទុក & ផ្ញើសង្ខេប", callback_data=f"att:save:{cls.index}:{date_str}"),
        ]
        rows.append(action_row_1)

        if excused_list or unexcused_list:
            rows.append([
                InlineKeyboardButton("📝 ដាក់មូលហេតុ (ច្បាប់/អវត្តមាន)", callback_data=f"att:rsn_menu:{cls.index}:{date_str}")
            ])

        rows.append([
            InlineKeyboardButton("📅 រើសថ្ងៃផ្សេង", callback_data=f"att:m:{cls.index}:{d_obj.year}:{d_obj.month}"),
            InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home"),
        ])

        await self.safe_reply(update, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))

    async def _send_admin_notification(
        self, context: ContextTypes.DEFAULT_TYPE, message_html: str
    ) -> None:
        if not self.state_store.is_admin_notify_enabled():
            return
        for admin_id in self.config.admin_user_ids:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=_trim_tg_html(message_html),
                    parse_mode=ParseMode.HTML,
                )
            except Exception as e:
                logger.warning("Failed to send admin notification to %s: %s", admin_id, e)

    async def _notify_attendance_saved(
        self,
        context: ContextTypes.DEFAULT_TYPE,
        actor_name: str,
        cls: ClassMeta,
        students: List[StudentLite],
        date_str: str,
        records: Dict[str, Dict[str, str]],
        summary: Dict[str, int],
    ) -> str:
        d_obj = date.fromisoformat(date_str)
        exc_names = []
        unexc_names = []
        for st in students:
            r = records.get(str(st.num)) or {}
            st_code = r.get("status", "P")
            rz = (r.get("reason") or "").strip()
            lbl = f"{to_khmer_num(st.num)}. {esc(st.full_name)}" + (f" ({esc(rz)})" if rz else "")
            if st_code == "L":
                exc_names.append(lbl)
            elif st_code == "A":
                unexc_names.append(lbl)

        detail_lines = [
            f"🏫 ថ្នាក់៖ <b>{esc(cls.grade)}</b> (គ្រូ៖ {esc(cls.teacher)})",
            f"📅 កាលបរិច្ឆេទ៖ {format_khmer_date(d_obj)} (<code>{date_str}</code>)",
            f"📊 សរុប៖ <b>{summary['total']}</b> នាក់ | ✅ វត្តមាន៖ <b>{summary['present']}</b> | 🟡 ច្បាប់៖ <b>{summary['excused']}</b> | 🔴 អវត្តមាន៖ <b>{summary['unexcused']}</b>",
        ]
        if exc_names:
            detail_lines.append("🟡 មានច្បាប់៖ " + ", ".join(exc_names))
        if unexc_names:
            detail_lines.append("🔴 អវត្តមាន៖ " + ", ".join(unexc_names))

        teacher_receipt = (
            "✅ <b>បានរក្សាទុកវត្តមានចូល Firebase ដោយជោគជ័យ!</b>\n"
            "ទិន្នន័យបានលោតចូលប្រព័ន្ធ Web App ដោយស្វ័យប្រវត្តិ។\n\n"
            + "\n".join(detail_lines)
        )

        admin_msg = (
            "🔔 <b>របាយការណ៍សង្ខេបវត្តមានថ្មី (ពី Telegram Bot)</b>\n"
            f"👤 រក្សាទុកដោយ៖ <b>{esc(actor_name)}</b>\n"
            f"🕒 ម៉ោង៖ {now_kh().strftime('%H:%M:%S')}\n\n"
            + "\n".join(detail_lines)
        )
        self.state_store.record_submission({
            "type": "attendance",
            "at": now_kh().strftime("%Y-%m-%d %H:%M:%S"),
            "actor": actor_name,
            "class_id": cls.id,
            "grade": cls.grade,
            "date": date_str,
            "summary": summary,
        })
        await self._send_admin_notification(context, admin_msg)
        return teacher_receipt

    # ------------------------------------------------------------------
    # SCORE ENTRY WORKFLOW
    # ------------------------------------------------------------------

    async def _enter_scores(
        self, update: Update, user_id: int, allowed: List[ClassMeta], prefer_edit: bool = True
    ) -> None:
        if not allowed:
            await self.safe_reply(update, "⚠️ មិនមានថ្នាក់រៀនសម្រាប់ឆ្នាំសិក្សានេះទេ។", prefer_edit=prefer_edit)
            return
        if len(allowed) == 1 and not self.config.is_admin(user_id):
            await self._show_scr_period_menu(update, user_id, allowed[0], prefer_edit=prefer_edit)
            return

        buttons: List[List[InlineKeyboardButton]] = []
        row: List[InlineKeyboardButton] = []
        for cls in allowed:
            row.append(
                InlineKeyboardButton(
                    f"🏫 {cls.grade} ({cls.student_count})",
                    callback_data=f"scr:c:{cls.index}",
                )
            )
            if len(row) == 2:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)
        buttons.append([InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home")])

        text = (
            "📊 <b>បញ្ចូលពិន្ទុសិស្សតាមមុខវិជ្ជា</b>\n"
            "សូមជ្រើសរើស <b>ថ្នាក់រៀន</b> ខាងក្រោម៖"
        )
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(buttons), prefer_edit=prefer_edit)

    async def _show_scr_period_menu(
        self, update: Update, user_id: int, cls: ClassMeta, prefer_edit: bool = True
    ) -> None:
        sess = self.get_session(user_id)
        sess["scr_class_idx"] = cls.index
        existing_months = await self.firebase.get_available_score_months(cls.index)
        existing_sems = await self.firebase.get_available_semester_scores(cls.index)

        rows: List[List[InlineKeyboardButton]] = [
            [
                InlineKeyboardButton(
                    ("📘 ឆមាសទី ១ ✅" if "1" in existing_sems else "📘 ប្រឡងឆមាសទី ១"),
                    callback_data="scr:pm:s:1",
                ),
                InlineKeyboardButton(
                    ("📗 ឆមាសទី ២ ✅" if "2" in existing_sems else "📗 ប្រឡងឆមាសទី ២"),
                    callback_data="scr:pm:s:2",
                ),
            ]
        ]

        m_row: List[InlineKeyboardButton] = []
        for idx, m_name in enumerate(KHMER_MONTH_NAMES):
            label = f"{m_name} ✅" if m_name in existing_months else m_name
            m_row.append(InlineKeyboardButton(label, callback_data=f"scr:pm:m:{idx}"))
            if len(m_row) == 3:
                rows.append(m_row)
                m_row = []
        if m_row:
            rows.append(m_row)

        nav: List[InlineKeyboardButton] = []
        if self.config.is_admin(user_id) or len(await self.get_allowed_classes_for_user(user_id)) > 1:
            nav.append(InlineKeyboardButton("⬅️ ប្ដូរថ្នាក់", callback_data="scr:entry"))
        nav.append(InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home"))
        rows.append(nav)

        text = (
            "📊 <b>ជ្រើសរើសខែ ឬការវាយតម្លៃ</b>\n"
            f"🏫 ថ្នាក់៖ <b>{esc(cls.grade)}</b> (គ្រូ៖ {esc(cls.teacher)})\n"
            "សម្គាល់៖ <code>✅</code> = មានទិន្នន័យពិន្ទុក្នុងប្រព័ន្ធស្រាប់"
        )
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(rows), prefer_edit=prefer_edit)

    async def _show_scr_subject_menu(
        self, update: Update, user_id: int, cls: ClassMeta, period_type: str, period_key: str
    ) -> None:
        students = await self.firebase.get_class_students(cls.index)
        scores_map = await self.firebase.get_class_scores_period(cls.index, period_type, period_key)
        subjects = SCORE_SKILLS if period_type == "monthly" else SEMESTER_EXAM_SUBJECTS
        total_stu = len(students)

        sess = self.get_session(user_id)
        sess["scr_view"] = {
            "class_index": cls.index,
            "period_type": period_type,
            "period_key": period_key,
            "scores_map": scores_map,
        }

        rows: List[List[InlineKeyboardButton]] = []
        row: List[InlineKeyboardButton] = []
        for idx, sub in enumerate(subjects):
            key = sub["key"]
            filled = 0
            for st in students:
                rec = scores_map.get(str(st.num))
                if isinstance(rec, dict) and key in rec and rec[key] not in (None, ""):
                    try:
                        if float(rec[key]) > 0:
                            filled += 1
                    except (ValueError, TypeError):
                        pass
            label = f"{sub['name']} ({filled}/{total_stu})"
            row.append(InlineKeyboardButton(label, callback_data=f"scr:sub:{idx}"))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)

        rows.append([
            InlineKeyboardButton("⬅️ ប្ដូរខែ/ឆមាស", callback_data=f"scr:c:{cls.index}"),
            InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home"),
        ])

        period_title = (
            f"ប្រចាំខែ {period_key}" if period_type == "monthly"
            else f"ប្រឡងឆមាសទី {to_khmer_num(period_key)}"
        )
        text = (
            f"📚 <b>ជ្រើសរើសមុខវិជ្ជា — {esc(cls.grade)}</b>\n"
            f"🗓️ ការវាយតម្លៃ៖ <b>{esc(period_title)}</b>\n"
            f"👥 សិស្សសរុប៖ {total_stu} នាក់\n"
            "👇 ចុចជ្រើសមុខវិជ្ជាដើម្បីចាប់ផ្ដើមបញ្ចូលពិន្ទុសិស្សម្នាក់ៗ៖"
        )
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(rows))

    async def _show_current_student_score_prompt(
        self,
        update: Update,
        user_id: int,
        cls: ClassMeta,
        prefer_edit: bool = True,
        extra_note: str = "",
    ) -> None:
        sess = self.get_session(user_id)
        scr_sess = sess.get("scr_view")
        if not scr_sess:
            await self.show_main_menu(update, prefer_edit=prefer_edit)
            return

        students = await self.firebase.get_class_students(cls.index)
        if not students:
            await self.safe_reply(update, "⚠️ គ្មានទិន្នន័យសិស្សក្នុងថ្នាក់នេះទេ។", prefer_edit=prefer_edit)
            return

        pos = int(scr_sess.get("student_pos", 0))
        if pos >= len(students):
            await self._finish_score_entry(update, None, user_id, cls, prefer_edit=prefer_edit)
            return
        if pos < 0:
            pos = 0
            scr_sess["student_pos"] = 0

        sess["awaiting"] = "score_input"
        st = students[pos]
        period_type = scr_sess["period_type"]
        period_key = scr_sess["period_key"]
        subj_key = scr_sess["subject_key"]
        subj_full = scr_sess["subject_full"]
        scores_map = scr_sess["scores_map"]

        cur_rec = scores_map.get(str(st.num)) or {}
        cur_val = format_score_val(cur_rec.get(subj_key))
        period_title = (
            f"ប្រចាំខែ {period_key}" if period_type == "monthly"
            else f"ប្រឡងឆមាសទី {to_khmer_num(period_key)}"
        )

        lines = []
        if extra_note:
            lines.append(extra_note)
            lines.append("")
        lines.extend([
            f"📊 <b>បញ្ចូលពិន្ទុ — {esc(cls.grade)}</b>",
            f"🗓️ {esc(period_title)} | 📚 <b>{esc(subj_full)}</b>",
            f"✏️ បានបញ្ចូលក្នុងវគ្គនេះ៖ {scr_sess.get('edited_count', 0)} នាក់",
            "━━━━━━━━━━━━━━━",
            f"👤 សិស្សទី <b>{pos + 1}/{len(students)}</b> (ល.រ {to_khmer_num(st.num)})",
            f"📛 ឈ្មោះ៖ <b>{esc(st.full_name)}</b> ({esc(st.gender or '-')})",
            f"📌 ពិន្ទុបច្ចុប្បន្នក្នុងប្រព័ន្ធ៖ <b>{esc(cur_val)}</b>",
            "━━━━━━━━━━━━━━━",
            f"✍️ សូមវាយបញ្ចូលពិន្ទុ (ពី <b>0</b> ដល់ <b>{self.config.max_score:g}</b> ឧ. <code>8.5</code> ឬ <code>៩</code>) ហើយផ្ញើមក៖",
        ])

        nav_row: List[InlineKeyboardButton] = []
        if pos > 0:
            nav_row.append(InlineKeyboardButton("⬅️ សិស្សមុន", callback_data="scr:nav:prev"))
        nav_row.append(InlineKeyboardButton("⏭️ រំលង (Skip)", callback_data="scr:nav:next"))

        rows = [
            nav_row,
            [
                InlineKeyboardButton("🔎 ជ្រើសសិស្សតាមលេខ", callback_data="scr:jump:0"),
                InlineKeyboardButton("✅ បញ្ចប់ការបញ្ចូល", callback_data="scr:done"),
            ],
            [
                InlineKeyboardButton("📚 ប្ដូរមុខវិជ្ជា", callback_data="scr:back_subs"),
                InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home"),
            ],
        ]
        await self.safe_reply(update, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows), prefer_edit=prefer_edit)

    async def _show_scr_jump_list(
        self, update: Update, user_id: int, cls: ClassMeta, page: int = 0
    ) -> None:
        sess = self.get_session(user_id)
        scr_sess = sess.get("scr_view")
        if not scr_sess:
            await self.show_main_menu(update)
            return
        self.clear_awaiting(user_id)
        students = await self.firebase.get_class_students(cls.index)
        subj_key = scr_sess["subject_key"]
        scores_map = scr_sess["scores_map"]

        total_pages = max(1, (len(students) + SCORE_JUMP_PAGE_SIZE - 1) // SCORE_JUMP_PAGE_SIZE)
        page = max(0, min(page, total_pages - 1))
        start = page * SCORE_JUMP_PAGE_SIZE
        end = start + SCORE_JUMP_PAGE_SIZE

        rows: List[List[InlineKeyboardButton]] = []
        row: List[InlineKeyboardButton] = []
        for idx in range(start, min(end, len(students))):
            st = students[idx]
            cur_v = format_score_val((scores_map.get(str(st.num)) or {}).get(subj_key))
            row.append(
                InlineKeyboardButton(
                    f"{st.num}. {st.full_name} ({cur_v})",
                    callback_data=f"scr:pick:{idx}",
                )
            )
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)

        if total_pages > 1:
            nav = []
            if page > 0:
                nav.append(InlineKeyboardButton("⬅️ មុន", callback_data=f"scr:jump:{page - 1}"))
            nav.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
            if page + 1 < total_pages:
                nav.append(InlineKeyboardButton("បន្ទាប់ ➡️", callback_data=f"scr:jump:{page + 1}"))
            rows.append(nav)

        rows.append([InlineKeyboardButton("🔙 ត្រឡប់ទៅបញ្ចូលពិន្ទុ", callback_data="scr:resume")])
        text = f"🔎 <b>ជ្រើសរើសសិស្សដើម្បីបញ្ចូល/កែពិន្ទុ ({esc(scr_sess['subject_full'])})</b>"
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(rows))

    async def _finish_score_entry(
        self,
        update: Update,
        context: Optional[ContextTypes.DEFAULT_TYPE],
        user_id: int,
        cls: ClassMeta,
        prefer_edit: bool = True,
    ) -> None:
        sess = self.get_session(user_id)
        scr_sess = sess.get("scr_view") or {}
        self.clear_awaiting(user_id)

        edited_entries: List[Dict[str, Any]] = scr_sess.get("edited_scores", [])
        period_type = scr_sess.get("period_type", "monthly")
        period_key = scr_sess.get("period_key", "")
        subj_full = scr_sess.get("subject_full", "")
        period_title = (
            f"ប្រចាំខែ {period_key}" if period_type == "monthly"
            else f"ប្រឡងឆមាសទី {to_khmer_num(period_key)}"
        )

        lines = [
            f"✅ <b>បានបញ្ចប់ការបញ្ចូលពិន្ទុ — {esc(cls.grade)}</b>",
            f"🗓️ ការវាយតម្លៃ៖ <b>{esc(period_title)}</b>",
            f"📚 មុខវិជ្ជា៖ <b>{esc(subj_full)}</b>",
            f"✏️ ចំនួនសិស្សដែលបានបញ្ចូល/កែប្រែថ្មី៖ <b>{len(edited_entries)}</b> នាក់",
        ]
        if edited_entries:
            vals = [float(x["score"]) for x in edited_entries]
            avg_v = sum(vals) / len(vals)
            lines.append(f"📈 មធ្យមភាគ (សិស្សបានបញ្ចូល)៖ <b>{avg_v:.2f}</b> | ខ្ពស់បំផុត៖ <b>{max(vals):g}</b> | ទាបបំផុត៖ <b>{min(vals):g}</b>")
            sample_preview = ", ".join(f"{x['num']}. {esc(x['name'])}: <b>{x['score']}</b>" for x in edited_entries[:12])
            if len(edited_entries) > 12:
                sample_preview += f" ... (+{len(edited_entries) - 12} នាក់)"
            lines.append(f"📝 បញ្ជី៖ {sample_preview}")
        lines.append("\n☁️ <i>ទិន្នន័យត្រូវបានរក្សាទុកចូល Firebase Realtime Database ភ្លាមៗ និង Sync ទៅ Web App រួចរាល់។</i>")

        rows = [
            [
                InlineKeyboardButton("📚 បញ្ចូលមុខវិជ្ជាផ្សេង", callback_data="scr:back_subs"),
                InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home"),
            ]
        ]
        await self.safe_reply(update, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows), prefer_edit=prefer_edit)

        if edited_entries and context is not None:
            actor = update.effective_user.full_name if update.effective_user else cls.teacher
            admin_msg = (
                "🔔 <b>របាយការណ៍បញ្ចូលពិន្ទុថ្មី (ពី Telegram Bot)</b>\n"
                f"👤 បញ្ចូលដោយ៖ <b>{esc(actor)}</b>\n"
                f"🏫 ថ្នាក់៖ <b>{esc(cls.grade)}</b>\n"
                f"🗓️ {esc(period_title)} | 📚 {esc(subj_full)}\n"
                f"✏️ បានរក្សាទុកសិស្ស៖ <b>{len(edited_entries)}</b> នាក់\n"
                f"🕒 ម៉ោង៖ {now_kh().strftime('%H:%M:%S')}"
            )
            self.state_store.record_submission({
                "type": "scores",
                "at": now_kh().strftime("%Y-%m-%d %H:%M:%S"),
                "actor": actor,
                "class_id": cls.id,
                "grade": cls.grade,
                "period": period_title,
                "subject": subj_full,
                "count": len(edited_entries),
            })
            await self._send_admin_notification(context, admin_msg)

    # ------------------------------------------------------------------
    # ADMIN MONITORING WORKFLOW
    # ------------------------------------------------------------------

    async def _show_admin_menu(self, update: Update, prefer_edit: bool = True) -> None:
        notify_on = self.state_store.is_admin_notify_enabled()
        notify_text = "🔔 ការជូនដំណឹងពេលគ្រូរក្សាទុក៖ <b>កំពុងបើក (ON)</b>" if notify_on else "🔕 ការជូនដំណឹងពេលគ្រូរក្សាទុក៖ <b>កំពុងបិទ (OFF)</b>"
        toggle_btn_label = "🔕 បិទការជូនដំណឹង" if notify_on else "🔔 បើកការជូនដំណឹង"

        t_today = today_kh()
        text = (
            "🛡️ <b>ផ្ទាំងតាមដានសម្រាប់អ្នកគ្រប់គ្រង (Admin)</b>\n"
            f"📅 {format_khmer_date(t_today)}\n"
            f"{notify_text}\n"
            "━━━━━━━━━━━━━━━\n"
            "សូមជ្រើសរើសរបាយការណ៍តាមដាន៖"
        )
        rows = [
            [InlineKeyboardButton("📋 ស្ថានភាពចុះវត្តមានប្រចាំថ្ងៃតាមថ្នាក់", callback_data=f"adm:att:{t_today.isoformat()}")],
            [InlineKeyboardButton("📊 ស្ថានភាពបញ្ចូលពិន្ទុតាមថ្នាក់ / មុខវិជ្ជា", callback_data="adm:scr_menu")],
            [InlineKeyboardButton(toggle_btn_label, callback_data="adm:toggle_notify")],
            [
                InlineKeyboardButton("📜 ប្រវត្តិសកម្មភាព Bot", callback_data="adm:logs"),
                InlineKeyboardButton("⚙️ ការកំណត់ Map គ្រូ", callback_data="adm:cfg"),
            ],
            [InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home")],
        ]
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(rows), prefer_edit=prefer_edit)

    async def _show_admin_att_status(self, update: Update, date_str: str) -> None:
        statuses = await self.firebase.get_all_classes_attendance_status(date_str)
        d_obj = date.fromisoformat(date_str)
        prev_d = (d_obj - timedelta(days=1)).isoformat()
        next_d = (d_obj + timedelta(days=1)).isoformat()
        t_today = today_kh()
        off, hol_name = is_off_day(d_obj)

        done_count = sum(1 for s in statuses if s["recorded"])
        tot_exc = sum(s["excused"] for s in statuses)
        tot_unexc = sum(s["unexcused"] for s in statuses)

        lines = [
            "📋 <b>ស្ថានភាពចុះវត្តមានប្រចាំថ្ងៃតាមថ្នាក់</b>",
            f"📅 {format_khmer_date(d_obj)} (<code>{date_str}</code>)",
        ]
        if off and hol_name:
            lines.append(f"⚠️ <i>ចំណាំ៖ {esc(hol_name)}</i>")
        lines.append(f"📌 បានចុះរួច៖ <b>{done_count}/{len(statuses)}</b> ថ្នាក់ | 🟡 ច្បាប់សរុប៖ <b>{tot_exc}</b> | 🔴 អវត្តមានសរុប៖ <b>{tot_unexc}</b>")
        lines.append("━━━━━━━━━━━━━━━")

        detail_buttons: List[InlineKeyboardButton] = []
        for item in statuses:
            cls: ClassMeta = item["class"]
            if item["recorded"]:
                lines.append(
                    f"✅ <b>{esc(cls.grade)}</b> ({esc(cls.teacher)}) — "
                    f"✓ <b>{item['present']}</b> | ច្បាប់ <b>{item['excused']}</b> | អវត្ត <b>{item['unexcused']}</b>"
                )
                if item["excused"] > 0 or item["unexcused"] > 0:
                    detail_buttons.append(
                        InlineKeyboardButton(
                            f"👁️ {cls.grade}",
                            callback_data=f"adm:att_det:{cls.index}:{date_str}",
                        )
                    )
            else:
                lines.append(f"⏳ <b>{esc(cls.grade)}</b> ({esc(cls.teacher)}) — <i>មិនទាន់ចុះវត្តមាន</i>")

        rows: List[List[InlineKeyboardButton]] = [
            [
                InlineKeyboardButton("◀ ម្សិលមិញ", callback_data=f"adm:att:{prev_d}"),
                InlineKeyboardButton("📅 ថ្ងៃនេះ", callback_data=f"adm:att:{t_today.isoformat()}"),
                InlineKeyboardButton("ស្អែក ▶", callback_data=f"adm:att:{next_d}"),
            ]
        ]
        if detail_buttons:
            # Split detail buttons in rows of 3
            for i in range(0, len(detail_buttons), 3):
                rows.append(detail_buttons[i : i + 3])
            lines.append("\n👇 ចុចប៊ូតុងខាងក្រោមដើម្បីមើលឈ្មោះសិស្សច្បាប់/អវត្តមាន៖")

        rows.append([
            InlineKeyboardButton("🔄 ផ្ទៀងផ្ទាត់ឡើងវិញ", callback_data=f"adm:att:{date_str}"),
            InlineKeyboardButton("🛡️ ផ្ទាំង Admin", callback_data="adm:menu"),
        ])
        await self.safe_reply(update, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))

    async def _show_admin_att_detail(self, update: Update, class_idx: int, date_str: str) -> None:
        cls = await self.firebase.get_class_by_index(class_idx)
        if not cls:
            await self.safe_reply(update, "⚠️ រកមិនឃើញថ្នាក់រៀនទេ។")
            return
        students = await self.firebase.get_class_students(class_idx)
        exists, recs, saved_at = await self.firebase.get_class_day_attendance(class_idx, date_str)
        d_obj = date.fromisoformat(date_str)

        exc_lines = []
        unexc_lines = []
        for st in students:
            r = recs.get(str(st.num)) or {}
            st_code = r.get("status", "P")
            rz = (r.get("reason") or "").strip()
            entry = f"• {to_khmer_num(st.num)}. <b>{esc(st.full_name)}</b>" + (f" — <i>{esc(rz)}</i>" if rz else "")
            if st_code == "L":
                exc_lines.append(entry)
            elif st_code == "A":
                unexc_lines.append(entry)

        lines = [
            f"👁️ <b>ព័ត៌មានលម្អិតអវត្តមាន — {esc(cls.grade)}</b>",
            f"📅 {format_khmer_date(d_obj)} (<code>{date_str}</code>)",
            f"👨‍🏫 គ្រូ៖ {esc(cls.teacher)}",
            "",
        ]
        if not exists:
            lines.append("⏳ មិនទាន់មានទិន្នន័យវត្តមានសម្រាប់ថ្ងៃនេះទេ។")
        else:
            if exc_lines:
                lines.append(f"🟡 <b>មានច្បាប់ ({len(exc_lines)} នាក់)៖</b>")
                lines.extend(exc_lines)
                lines.append("")
            if unexc_lines:
                lines.append(f"🔴 <b>អវត្តមាន ({len(unexc_lines)} នាក់)៖</b>")
                lines.extend(unexc_lines)
            if not exc_lines and not unexc_lines:
                lines.append("✅ សិស្សទាំងអស់មានវត្តមាន 100%!")

        rows = [
            [
                InlineKeyboardButton("⬅️ ត្រឡប់ទៅស្ថានភាពទូទៅ", callback_data=f"adm:att:{date_str}"),
                InlineKeyboardButton("🛡️ ផ្ទាំង Admin", callback_data="adm:menu"),
            ]
        ]
        await self.safe_reply(update, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))

    async def _show_admin_scores_menu(self, update: Update) -> None:
        rows: List[List[InlineKeyboardButton]] = [
            [
                InlineKeyboardButton("📘 ឆមាសទី ១", callback_data="adm:scr_v:s:1"),
                InlineKeyboardButton("📗 ឆមាសទី ២", callback_data="adm:scr_v:s:2"),
            ]
        ]
        m_row: List[InlineKeyboardButton] = []
        for idx, m_name in enumerate(KHMER_MONTH_NAMES):
            m_row.append(InlineKeyboardButton(m_name, callback_data=f"adm:scr_v:m:{idx}"))
            if len(m_row) == 3:
                rows.append(m_row)
                m_row = []
        if m_row:
            rows.append(m_row)
        rows.append([InlineKeyboardButton("🛡️ ផ្ទាំង Admin", callback_data="adm:menu")])
        text = "📊 <b>តាមដានស្ថានភាពបញ្ចូលពិន្ទុតាមថ្នាក់</b>\nសូមជ្រើសរើស <b>ខែ ឬ ឆមាស</b> ដើម្បីត្រួតពិនិត្យ៖"
        await self.safe_reply(update, text, reply_markup=InlineKeyboardMarkup(rows))

    async def _show_admin_scores_overview(self, update: Update, period_type: str, period_key: str) -> None:
        items = await self.firebase.get_all_classes_scores_status(period_type, period_key)
        period_title = (
            f"ប្រចាំខែ {period_key}" if period_type == "monthly"
            else f"ប្រឡងឆមាសទី {to_khmer_num(period_key)}"
        )
        p_token = f"m:{KHMER_MONTH_NAMES.index(period_key)}" if period_type == "monthly" else f"s:{period_key}"

        lines = [
            "📊 <b>ស្ថានភាពបញ្ចូលពិន្ទុតាមថ្នាក់</b>",
            f"🗓️ ការវាយតម្លៃ៖ <b>{esc(period_title)}</b>",
            "━━━━━━━━━━━━━━━",
        ]
        cls_buttons: List[InlineKeyboardButton] = []
        for it in items:
            cls: ClassMeta = it["class"]
            comp = it["completed_subjects"]
            tot_sub = it["total_subjects"]
            stu_with = it["students_with_scores"]
            tot_stu = it["total_students"]
            if comp == tot_sub and tot_sub > 0:
                icon = "✅"
            elif stu_with > 0:
                icon = "🟡"
            else:
                icon = "⏳"
            lines.append(
                f"{icon} <b>{esc(cls.grade)}</b> — សិស្សមានពិន្ទុ <b>{stu_with}/{tot_stu}</b> | មុខវិជ្ជាពេញ <b>{comp}/{tot_sub}</b>"
            )
            cls_buttons.append(
                InlineKeyboardButton(f"📚 {cls.grade}", callback_data=f"adm:scr_c:{cls.index}:{p_token}")
            )

        rows: List[List[InlineKeyboardButton]] = []
        for i in range(0, len(cls_buttons), 2):
            rows.append(cls_buttons[i : i + 2])
        rows.append([
            InlineKeyboardButton("⬅️ ប្ដូរខែ/ឆមាស", callback_data="adm:scr_menu"),
            InlineKeyboardButton("🛡️ ផ្ទាំង Admin", callback_data="adm:menu"),
        ])
        lines.append("\n👇 ចុចលើថ្នាក់ណាមួយដើម្បីមើលតាម <b>មុខវិជ្ជានីមួយៗ</b>៖")
        await self.safe_reply(update, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))

    async def _show_admin_scores_class_detail(
        self, update: Update, class_idx: int, period_type: str, period_key: str
    ) -> None:
        cls = await self.firebase.get_class_by_index(class_idx)
        if not cls:
            await self.safe_reply(update, "⚠️ រកមិនឃើញថ្នាក់រៀនទេ។")
            return
        all_items = await self.firebase.get_all_classes_scores_status(period_type, period_key)
        target = next((x for x in all_items if x["class"].index == class_idx), None)
        if not target:
            await self.safe_reply(update, "⚠️ មិនអាចទាញទិន្នន័យថ្នាក់នេះបានទេ។")
            return

        subjects = SCORE_SKILLS if period_type == "monthly" else SEMESTER_EXAM_SUBJECTS
        subj_counts = target["subject_counts"]
        tot_stu = target["total_students"]
        period_title = (
            f"ប្រចាំខែ {period_key}" if period_type == "monthly"
            else f"ប្រឡងឆមាសទី {to_khmer_num(period_key)}"
        )
        p_token = f"m:{KHMER_MONTH_NAMES.index(period_key)}" if period_type == "monthly" else f"s:{period_key}"

        lines = [
            f"📚 <b>ពិន្ទុតាមមុខវិជ្ជា — {esc(cls.grade)}</b>",
            f"🗓️ {esc(period_title)} | 👨‍🏫 {esc(cls.teacher)} | សិស្ស៖ {tot_stu} នាក់",
            "━━━━━━━━━━━━━━━",
        ]
        for sub in subjects:
            c = subj_counts.get(sub["key"], 0)
            icon = "✅" if (tot_stu > 0 and c >= tot_stu) else ("🟡" if c > 0 else "⏳")
            lines.append(f"{icon} {esc(sub['full'])}: <b>{c}/{tot_stu}</b> នាក់")

        rows = [
            [
                InlineKeyboardButton("⬅️ ត្រឡប់ទៅគ្រប់ថ្នាក់", callback_data=f"adm:scr_v:{p_token}"),
                InlineKeyboardButton("🛡️ ផ្ទាំង Admin", callback_data="adm:menu"),
            ]
        ]
        await self.safe_reply(update, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))

    # ------------------------------------------------------------------
    # Callback & Text Handlers
    # ------------------------------------------------------------------

    async def on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not query.data:
            return
        user = update.effective_user
        if not user:
            return

        data = query.data
        if data == "noop":
            await query.answer()
            return

        if data == "menu:myid":
            await query.answer()
            await self.cmd_myid(update, context)
            return

        if data == "menu:refresh":
            allowed_check = await self._guard_private_and_access(update)
            if allowed_check is None:
                return
            self.firebase.invalidate_cache()
            await query.answer("🔄 បានសម្អាត Cache និងទាញទិន្នន័យថ្មីរួចរាល់!")
            await self.show_main_menu(update)
            return

        if data == "menu:home":
            self.clear_awaiting(user.id)
            await query.answer()
            await self.show_main_menu(update)
            return

        allowed = await self._guard_private_and_access(update)
        if allowed is None:
            return
        allowed_map = {c.index: c for c in allowed}

        try:
            # ----- ATTENDANCE CALLBACKS -----
            if data == "att:entry":
                self.clear_awaiting(user.id)
                await query.answer()
                await self._enter_attendance(update, user.id, allowed)
                return

            if data.startswith("att:c:"):
                cls_idx = int(data.split(":")[2])
                cls = allowed_map.get(cls_idx)
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                await query.answer()
                await self._show_att_month_menu(update, user.id, cls)
                return

            if data.startswith("att:yr:"):
                _, _, cls_idx_s, val = data.split(":")
                cls = allowed_map.get(int(cls_idx_s))
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                sess = self.get_session(user.id)
                if val == "auto":
                    sess.pop("att_picker_year", None)
                    yr_sel = None
                else:
                    yr_sel = int(val)
                await query.answer()
                await self._show_att_month_menu(update, user.id, cls, selected_year=yr_sel)
                return

            if data.startswith("att:m:"):
                _, _, cls_idx_s, yr_s, m_s = data.split(":")
                cls = allowed_map.get(int(cls_idx_s))
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                await query.answer()
                await self._show_att_day_menu(update, user.id, cls, int(yr_s), int(m_s))
                return

            if data.startswith("att:d:"):
                _, _, cls_idx_s, date_str = data.split(":")
                cls = allowed_map.get(int(cls_idx_s))
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                self.get_session(user.id)["att_class_idx"] = cls.index
                await query.answer()
                await self._open_att_sheet(update, user.id, cls, date_str, page=0, reload_from_cloud=True)
                return

            if data.startswith("att:p:"):
                _, _, cls_idx_s, date_str, page_s = data.split(":")
                cls = allowed_map.get(int(cls_idx_s))
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                await query.answer()
                await self._open_att_sheet(update, user.id, cls, date_str, page=int(page_s), reload_from_cloud=False)
                return

            if data.startswith("att:t:"):
                _, _, cls_idx_s, date_str, stu_num_s, page_s = data.split(":")
                cls = allowed_map.get(int(cls_idx_s))
                stu_num = int(stu_num_s)
                page = int(page_s)
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                sess = self.get_session(user.id)
                att_sess = sess.get("att_view") or {}
                students = await self.firebase.get_class_students(cls.index)
                target_st = next((s for s in students if s.num == stu_num), None)
                if not target_st:
                    await query.answer("រកមិនឃើញសិស្ស!", show_alert=True)
                    return

                if att_sess.get("date_str") != date_str or att_sess.get("class_index") != cls.index:
                    existed, records, _ = await self.firebase.get_class_day_attendance(cls.index, date_str)
                    att_sess = {
                        "class_index": cls.index,
                        "date_str": date_str,
                        "day_existed": existed,
                        "records": records,
                        "page": page,
                    }
                    sess["att_view"] = att_sess

                records = att_sess["records"]
                cur_rec = records.get(str(stu_num)) or {"status": "P", "reason": ""}
                new_status = next_att_status(cur_rec.get("status", "P"))
                reason = "" if new_status == "P" else cur_rec.get("reason", "")

                await self.firebase.save_student_day_status(
                    cls=cls,
                    students=students,
                    date_str=date_str,
                    target_student=target_st,
                    new_status=new_status,
                    reason=reason,
                    day_existed=bool(att_sess.get("day_existed")),
                    day_records=records,
                )
                att_sess["day_existed"] = True
                await query.answer(f"{target_st.full_name} ➜ {status_icon(new_status)} (បានរក្សាទុក)")
                await self._open_att_sheet(update, user.id, cls, date_str, page=page, reload_from_cloud=False)
                return

            if data.startswith("att:all:") or data.startswith("att:save:"):
                parts = data.split(":")
                is_all = (parts[1] == "all")
                cls = allowed_map.get(int(parts[2]))
                date_str = parts[3]
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                sess = self.get_session(user.id)
                att_sess = sess.get("att_view") or {}
                students = await self.firebase.get_class_students(cls.index)
                if att_sess.get("date_str") != date_str or att_sess.get("class_index") != cls.index:
                    existed, records, _ = await self.firebase.get_class_day_attendance(cls.index, date_str)
                    att_sess = {
                        "class_index": cls.index,
                        "date_str": date_str,
                        "day_existed": existed,
                        "records": records,
                        "page": 0,
                    }
                    sess["att_view"] = att_sess

                summary = await self.firebase.commit_full_day_attendance(
                    cls=cls,
                    students=students,
                    date_str=date_str,
                    day_records=att_sess["records"],
                    mark_all_present=is_all,
                )
                att_sess["day_existed"] = True
                await query.answer("✅ បានរក្សាទុក និង Sync ចូល Firebase រួចរាល់!")
                await self._open_att_sheet(
                    update, user.id, cls, date_str, page=att_sess.get("page", 0), reload_from_cloud=False
                )
                receipt = await self._notify_attendance_saved(
                    context=context,
                    actor_name=user.full_name,
                    cls=cls,
                    students=students,
                    date_str=date_str,
                    records=att_sess["records"],
                    summary=summary,
                )
                await self.safe_reply(update, receipt, prefer_edit=False)
                return

            if data.startswith("att:rsn_menu:"):
                _, _, cls_idx_s, date_str = data.split(":")
                cls = allowed_map.get(int(cls_idx_s))
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                sess = self.get_session(user.id)
                att_sess = sess.get("att_view") or {}
                if att_sess.get("date_str") != date_str or att_sess.get("class_index") != cls.index:
                    existed, records, _ = await self.firebase.get_class_day_attendance(cls.index, date_str)
                    att_sess = {
                        "class_index": cls.index,
                        "date_str": date_str,
                        "day_existed": existed,
                        "records": records,
                        "page": 0,
                    }
                    sess["att_view"] = att_sess
                students = await self.firebase.get_class_students(cls.index)
                records = att_sess.get("records") or {}
                rows: List[List[InlineKeyboardButton]] = []
                for st in students:
                    r = records.get(str(st.num)) or {}
                    code = r.get("status", "P")
                    if code in ("L", "A"):
                        rz = f" ({r.get('reason')})" if r.get("reason") else ""
                        rows.append([
                            InlineKeyboardButton(
                                f"{st.num}. {st.full_name} — {status_icon(code)}{rz}",
                                callback_data=f"att:rsn_set:{cls.index}:{date_str}:{st.num}",
                            )
                        ])
                rows.append([InlineKeyboardButton("🔙 ត្រឡប់ទៅបញ្ជីវត្តមាន", callback_data=f"att:p:{cls.index}:{date_str}:{att_sess.get('page', 0)}")])
                await query.answer()
                await self.safe_reply(
                    update,
                    "📝 <b>ជ្រើសឈ្មោះសិស្សដើម្បីបញ្ចូលមូលហេតុ៖</b>",
                    reply_markup=InlineKeyboardMarkup(rows),
                )
                return

            if data.startswith("att:rsn_set:"):
                _, _, cls_idx_s, date_str, stu_num_s = data.split(":")
                cls = allowed_map.get(int(cls_idx_s))
                stu_num = int(stu_num_s)
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                sess = self.get_session(user.id)
                students = await self.firebase.get_class_students(cls.index)
                target_st = next((s for s in students if s.num == stu_num), None)
                if not target_st:
                    await query.answer("រកមិនឃើញសិស្ស!", show_alert=True)
                    return
                sess["awaiting"] = "att_reason"
                sess["att_reason_target"] = {"date_str": date_str, "stu_num": stu_num, "cls_idx": cls.index}
                await query.answer()
                await self.safe_reply(
                    update,
                    f"📝 សូមវាយបញ្ចូល <b>មូលហេតុ</b> សម្រាប់សិស្ស <b>{esc(target_st.full_name)}</b> (ឧ. ឈឺ, រវល់កម្មវិធីគ្រួសារ)\n"
                    "ឬវាយ <code>/cancel</code> ដើម្បីត្រឡប់ក្រោយ៖",
                )
                return

            # ----- SCORE ENTRY CALLBACKS -----
            if data == "scr:entry":
                self.clear_awaiting(user.id)
                await query.answer()
                await self._enter_scores(update, user.id, allowed)
                return

            if data.startswith("scr:c:"):
                self.clear_awaiting(user.id)
                cls_idx = int(data.split(":")[2])
                cls = allowed_map.get(cls_idx)
                if not cls:
                    await query.answer("អ្នកគ្មានសិទ្ធិលើថ្នាក់នេះទេ!", show_alert=True)
                    return
                await query.answer()
                await self._show_scr_period_menu(update, user.id, cls)
                return

            if data.startswith("scr:pm:"):
                self.clear_awaiting(user.id)
                parts = data.split(":")
                kind, val = parts[2], parts[3]
                sess = self.get_session(user.id)
                cls = allowed_map.get(sess.get("scr_class_idx"))
                if not cls and len(allowed) == 1:
                    cls = allowed[0]
                if not cls:
                    await query.answer("សូមជ្រើសថ្នាក់ជាមុន!", show_alert=True)
                    return
                if kind == "m":
                    p_type = "monthly"
                    p_key = KHMER_MONTH_NAMES[int(val)]
                else:
                    p_type = "semester"
                    p_key = val
                await query.answer()
                await self._show_scr_subject_menu(update, user.id, cls, p_type, p_key)
                return

            if data.startswith("scr:sub:"):
                subj_idx = int(data.split(":")[2])
                sess = self.get_session(user.id)
                scr_sess = sess.get("scr_view") or {}
                cls = allowed_map.get(scr_sess.get("class_index", sess.get("scr_class_idx")))
                if not cls:
                    await query.answer("សូមជ្រើសថ្នាក់ជាមុន!", show_alert=True)
                    return
                subjects = SCORE_SKILLS if scr_sess.get("period_type") == "monthly" else SEMESTER_EXAM_SUBJECTS
                if subj_idx < 0 or subj_idx >= len(subjects):
                    await query.answer("មុខវិជ្ជាមិនត្រឹមត្រូវ!", show_alert=True)
                    return
                sub = subjects[subj_idx]
                scr_sess["subject_key"] = sub["key"]
                scr_sess["subject_name"] = sub["name"]
                scr_sess["subject_full"] = sub["full"]
                scr_sess["student_pos"] = 0
                scr_sess["edited_count"] = 0
                scr_sess["edited_scores"] = []
                await query.answer()
                await self._show_current_student_score_prompt(update, user.id, cls)
                return

            if data == "scr:nav:next" or data == "scr:nav:prev":
                sess = self.get_session(user.id)
                scr_sess = sess.get("scr_view") or {}
                cls = allowed_map.get(scr_sess.get("class_index"))
                if not cls:
                    await query.answer("Session ផុតកំណត់!", show_alert=True)
                    return
                delta = 1 if data.endswith(":next") else -1
                scr_sess["student_pos"] = int(scr_sess.get("student_pos", 0)) + delta
                await query.answer()
                await self._show_current_student_score_prompt(update, user.id, cls)
                return

            if data.startswith("scr:jump:"):
                page = int(data.split(":")[2])
                sess = self.get_session(user.id)
                scr_sess = sess.get("scr_view") or {}
                cls = allowed_map.get(scr_sess.get("class_index"))
                if not cls:
                    await query.answer("Session ផុតកំណត់!", show_alert=True)
                    return
                await query.answer()
                await self._show_scr_jump_list(update, user.id, cls, page=page)
                return

            if data.startswith("scr:pick:"):
                pos = int(data.split(":")[2])
                sess = self.get_session(user.id)
                scr_sess = sess.get("scr_view") or {}
                cls = allowed_map.get(scr_sess.get("class_index"))
                if not cls:
                    await query.answer("Session ផុតកំណត់!", show_alert=True)
                    return
                scr_sess["student_pos"] = pos
                await query.answer()
                await self._show_current_student_score_prompt(update, user.id, cls)
                return

            if data == "scr:resume":
                sess = self.get_session(user.id)
                scr_sess = sess.get("scr_view") or {}
                cls = allowed_map.get(scr_sess.get("class_index"))
                if not cls:
                    await query.answer()
                    await self.show_main_menu(update)
                    return
                await query.answer()
                await self._show_current_student_score_prompt(update, user.id, cls)
                return

            if data == "scr:back_subs":
                self.clear_awaiting(user.id)
                sess = self.get_session(user.id)
                scr_sess = sess.get("scr_view") or {}
                cls = allowed_map.get(scr_sess.get("class_index"))
                if not cls:
                    await query.answer()
                    await self.show_main_menu(update)
                    return
                await query.answer()
                await self._show_scr_subject_menu(
                    update, user.id, cls, scr_sess["period_type"], scr_sess["period_key"]
                )
                return

            if data == "scr:done":
                sess = self.get_session(user.id)
                scr_sess = sess.get("scr_view") or {}
                cls = allowed_map.get(scr_sess.get("class_index"))
                if not cls:
                    await query.answer()
                    await self.show_main_menu(update)
                    return
                await query.answer("✅ បានបញ្ចប់!")
                await self._finish_score_entry(update, context, user.id, cls)
                return

            # ----- ADMIN MONITORING CALLBACKS -----
            if data.startswith("adm:"):
                self.clear_awaiting(user.id)
                if not self.config.is_admin(user.id):
                    await query.answer("🚫 សម្រាប់តែ Admin ប៉ុណ្ណោះ!", show_alert=True)
                    return

                if data == "adm:menu":
                    await query.answer()
                    await self._show_admin_menu(update)
                    return

                if data == "adm:toggle_notify":
                    new_val = self.state_store.toggle_admin_notify()
                    await query.answer("🔔 បានបើកការជូនដំណឹង" if new_val else "🔕 បានបិទការជូនដំណឹង")
                    await self._show_admin_menu(update)
                    return

                if data.startswith("adm:att:"):
                    date_str = data.split(":")[2]
                    await query.answer()
                    await self._show_admin_att_status(update, date_str)
                    return

                if data.startswith("adm:att_det:"):
                    _, _, cls_idx_s, date_str = data.split(":")
                    await query.answer()
                    await self._show_admin_att_detail(update, int(cls_idx_s), date_str)
                    return

                if data == "adm:scr_menu":
                    await query.answer()
                    await self._show_admin_scores_menu(update)
                    return

                if data.startswith("adm:scr_v:"):
                    _, _, kind, val = data.split(":")
                    p_type = "monthly" if kind == "m" else "semester"
                    p_key = KHMER_MONTH_NAMES[int(val)] if kind == "m" else val
                    await query.answer()
                    await self._show_admin_scores_overview(update, p_type, p_key)
                    return

                if data.startswith("adm:scr_c:"):
                    _, _, cls_idx_s, kind, val = data.split(":")
                    p_type = "monthly" if kind == "m" else "semester"
                    p_key = KHMER_MONTH_NAMES[int(val)] if kind == "m" else val
                    await query.answer()
                    await self._show_admin_scores_class_detail(update, int(cls_idx_s), p_type, p_key)
                    return

                if data == "adm:logs":
                    logs = self.state_store.get_recent_submissions(12)
                    lines = ["📜 <b>ប្រវត្តិសកម្មភាពរក្សាទុកពី Bot ថ្មីៗ</b>", "━━━━━━━━━━━━━━━"]
                    if not logs:
                        lines.append("<i>មិនទាន់មានកំណត់ត្រាថ្មីទេ។</i>")
                    else:
                        for entry in logs:
                            if entry.get("type") == "attendance":
                                sm = entry.get("summary") or {}
                                lines.append(
                                    f"• 📝 <b>{esc(entry.get('grade'))}</b> ({esc(entry.get('date'))}) — "
                                    f"✓ {sm.get('present', 0)}, ច្បាប់ {sm.get('excused', 0)}, អវត្ត {sm.get('unexcused', 0)} "
                                    f"— <i>{esc(entry.get('actor'))}</i> ({esc(entry.get('at'))})"
                                )
                            else:
                                lines.append(
                                    f"• 📊 <b>{esc(entry.get('grade'))}</b> ({esc(entry.get('period'))} - {esc(entry.get('subject'))}) — "
                                    f"{entry.get('count', 0)} នាក់ — <i>{esc(entry.get('actor'))}</i> ({esc(entry.get('at'))})"
                                )
                    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🛡️ ផ្ទាំង Admin", callback_data="adm:menu")]])
                    await query.answer()
                    await self.safe_reply(update, "\n".join(lines), reply_markup=kb)
                    return

                if data == "adm:cfg":
                    classes = await self.firebase.get_active_classes()
                    cls_by_token: Dict[str, str] = {}
                    for c in classes:
                        cls_by_token[c.id] = c.grade
                    lines = [
                        "⚙️ <b>ការកំណត់បច្ចុប្បន្នរបស់ Bot</b>",
                        f"• ឆ្នាំសិក្សា៖ <code>{esc(self.config.academic_year)}</code>",
                        f"• Firebase Root៖ <code>{esc(self.config.firebase_root)}</code>",
                        f"• Admin IDs៖ <code>{', '.join(str(x) for x in self.config.admin_user_ids) or 'គ្មាន'}</code>",
                        f"• អនុញ្ញាតគ្រូមិនទាន់ Map៖ <code>{self.config.allow_unmapped_users}</code>",
                        f"• ពិន្ទុអតិបរមា៖ <code>{self.config.max_score:g}</code>",
                        "",
                        "👨‍🏫 <b>បញ្ជី Map User ID ជាមួយថ្នាក់៖</b>",
                    ]
                    if not self.config.teacher_class_map:
                        lines.append("<i>មិនទាន់បាន Map User ID គ្រូតាមថ្នាក់ក្នុង .env ទេ។</i>")
                    else:
                        for uid, toks in self.config.teacher_class_map.items():
                            labels = [cls_by_token.get(t, t) for t in toks]
                            lines.append(f"• <code>{uid}</code> ➜ <b>{esc(', '.join(labels))}</b>")
                    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🛡️ ផ្ទាំង Admin", callback_data="adm:menu")]])
                    await query.answer()
                    await self.safe_reply(update, "\n".join(lines), reply_markup=kb)
                    return

            await query.answer()
        except Exception as e:
            logger.exception("Error handling callback %s", data)
            await query.answer("មានបញ្ហាបច្ចេកទេស!", show_alert=True)
            await self.safe_reply(
                update,
                f"⚠️ មានបញ្ហាក្នុងការដំណើរការទិន្នន័យ៖\n<code>{esc(e)}</code>",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu:home")]]),
                prefer_edit=False,
            )

    async def on_text_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        chat = update.effective_chat
        msg = update.effective_message
        if not user or not chat or not msg or not msg.text:
            return
        if self.config.restrict_private_chat_only and chat.type != ChatType.PRIVATE:
            return

        sess = self.get_session(user.id)
        awaiting = sess.get("awaiting")
        if not awaiting:
            await self.show_main_menu(update, prefer_edit=False)
            return

        allowed = await self._guard_private_and_access(update)
        if allowed is None:
            return
        allowed_map = {c.index: c for c in allowed}

        text = msg.text.strip()

        if awaiting == "att_reason":
            target = sess.get("att_reason_target") or {}
            cls = allowed_map.get(target.get("cls_idx"))
            date_str = target.get("date_str")
            stu_num = target.get("stu_num")
            if not cls or not date_str or not stu_num:
                self.clear_awaiting(user.id)
                await self.show_main_menu(update, prefer_edit=False)
                return
            students = await self.firebase.get_class_students(cls.index)
            target_st = next((s for s in students if s.num == stu_num), None)
            att_sess = sess.get("att_view") or {}
            records = att_sess.get("records") or {}
            cur_status = (records.get(str(stu_num)) or {}).get("status", "L")
            if cur_status == "P":
                cur_status = "L"
            if target_st:
                await self.firebase.save_student_day_status(
                    cls=cls,
                    students=students,
                    date_str=date_str,
                    target_student=target_st,
                    new_status=cur_status,
                    reason=text[:120],
                    day_existed=bool(att_sess.get("day_existed")),
                    day_records=records,
                )
                att_sess["day_existed"] = True
            self.clear_awaiting(user.id)
            await msg.reply_text(
                f"✅ បានរក្សាទុកមូលហេតុ «{esc(text[:120])}» សម្រាប់ <b>{esc(target_st.full_name if target_st else '')}</b> រួចរាល់!",
                parse_mode=ParseMode.HTML,
            )
            await self._open_att_sheet(
                update, user.id, cls, date_str, page=att_sess.get("page", 0), reload_from_cloud=False
            )
            return

        if awaiting == "score_input":
            scr_sess = sess.get("scr_view") or {}
            cls = allowed_map.get(scr_sess.get("class_index"))
            if not cls:
                self.clear_awaiting(user.id)
                await self.show_main_menu(update, prefer_edit=False)
                return

            ok, parsed_val, err_msg = parse_validated_score(text, self.config.max_score)
            if not ok or parsed_val is None:
                await self._show_current_student_score_prompt(
                    update, user.id, cls, prefer_edit=False, extra_note=err_msg
                )
                return

            students = await self.firebase.get_class_students(cls.index)
            pos = int(scr_sess.get("student_pos", 0))
            if pos >= len(students):
                await self._finish_score_entry(update, context, user.id, cls, prefer_edit=False)
                return

            st = students[pos]
            period_type = scr_sess["period_type"]
            period_key = scr_sess["period_key"]
            subj_key = scr_sess["subject_key"]

            await self.firebase.save_student_subject_score(
                cls=cls,
                period_type=period_type,
                period_key=period_key,
                student_num=st.num,
                subject_key=subj_key,
                score_value=parsed_val,
            )
            scores_map = scr_sess["scores_map"]
            scores_map.setdefault(str(st.num), {})[subj_key] = parsed_val
            scr_sess["edited_count"] = int(scr_sess.get("edited_count", 0)) + 1
            scr_sess.setdefault("edited_scores", []).append({
                "num": st.num,
                "name": st.full_name,
                "score": parsed_val,
            })
            scr_sess["student_pos"] = pos + 1

            saved_note = f"✅ បានរក្សាទុកពិន្ទុ <b>{to_khmer_num(st.num)}. {esc(st.full_name)}</b> = <b>{parsed_val}</b> ចូល Firebase!"
            if scr_sess["student_pos"] >= len(students):
                await msg.reply_text(saved_note, parse_mode=ParseMode.HTML)
                await self._finish_score_entry(update, context, user.id, cls, prefer_edit=False)
            else:
                await self._show_current_student_score_prompt(
                    update, user.id, cls, prefer_edit=False, extra_note=saved_note
                )


def build_application(config: BotConfig) -> tuple[Application, SchoolTelegramBot]:
    state_store = BotStateStore(BASE_DIR / "bot_state.json", default_notify=config.admin_notify_default)
    firebase = FirebaseSchoolClient(config)
    controller = SchoolTelegramBot(config=config, firebase=firebase, state_store=state_store)

    async def post_shutdown(app: Application) -> None:
        await firebase.close()

    app = ApplicationBuilder().token(config.bot_token).post_shutdown(post_shutdown).build()
    app.add_handler(CommandHandler("start", controller.cmd_start))
    app.add_handler(CommandHandler("menu", controller.cmd_start))
    app.add_handler(CommandHandler("attendance", controller.cmd_attendance))
    app.add_handler(CommandHandler("scores", controller.cmd_scores))
    app.add_handler(CommandHandler("admin", controller.cmd_admin))
    app.add_handler(CommandHandler("myid", controller.cmd_myid))
    app.add_handler(CommandHandler("help", controller.cmd_help))
    app.add_handler(CommandHandler("cancel", controller.cmd_cancel))
    app.add_handler(CallbackQueryHandler(controller.on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, controller.on_text_message))
    return app, controller


def ensure_env_file_ready() -> bool:
    """
    Create .env from .env.example automatically if missing, and guide beginners
    interactively in PowerShell if TELEGRAM_BOT_TOKEN is still blank.
    """
    env_path = BASE_DIR / ".env"
    example_path = BASE_DIR / ".env.example"

    if not env_path.exists() and example_path.exists():
        shutil.copyfile(example_path, env_path)
        load_dotenv(dotenv_path=env_path, override=True)
        print(f"Created {env_path} from .env.example cleanly.")

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if token and token != "your_telegram_bot_token_here":
        return True

    if not (sys.stdin and sys.stdin.isatty()):
        print("\n[!] មិនទាន់មាន TELEGRAM_BOT_TOKEN ក្នុង File .env ទេ!")
        print(f"សូមបើក File៖ {env_path}")
        print("ហើយបំពេញ TELEGRAM_BOT_TOKEN=... រួច Run ម្តងទៀត។\n")
        return False

    print("\n============================================================")
    print("  រៀបចំដំបូងសម្រាប់ Telegram Bot សាលាបឋមសិក្សា បាន្លួង")
    print("============================================================")
    print(f"File កំណត់សម្ងាត់៖ {env_path}")
    entered_token = input("១) សូមបិទភ្ជាប់ TELEGRAM_BOT_TOKEN (ពី @BotFather): ").strip()
    if not entered_token:
        print("មិនទាន់មាន Token ទេ។ សូមបំពេញក្នុង .env រួចសាកល្បងម្តងទៀត។")
        return False

    entered_admin = input(
        "២) សូមបញ្ចូល ADMIN_IDS (លេខ ID នាយក/អ្នកគ្រប់គ្រង បើមិនទាន់ដឹងចុច Enter រំលងសិន): "
    ).strip()

    content = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    if "TELEGRAM_BOT_TOKEN=" in content:
        content = re.sub(
            r"^TELEGRAM_BOT_TOKEN=.*$",
            f"TELEGRAM_BOT_TOKEN={entered_token}",
            content,
            flags=re.MULTILINE,
        )
    else:
        content += f"\nTELEGRAM_BOT_TOKEN={entered_token}\n"

    if entered_admin:
        if "ADMIN_IDS=" in content:
            content = re.sub(
                r"^ADMIN_IDS=.*$",
                f"ADMIN_IDS={entered_admin}",
                content,
                flags=re.MULTILINE,
            )
        elif "ADMIN_USER_IDS=" in content:
            content = re.sub(
                r"^ADMIN_USER_IDS=.*$",
                f"ADMIN_USER_IDS={entered_admin}",
                content,
                flags=re.MULTILINE,
            )
        else:
            content += f"ADMIN_IDS={entered_admin}\n"

    env_path.write_text(content, encoding="utf-8")
    load_dotenv(dotenv_path=env_path, override=True)
    print("✓ បានរក្សាទុកចូល .env រួចរាល់! កំពុងបើក Bot...\n")
    return True


def main() -> None:
    if not ensure_env_file_ready():
        sys.exit(1)
    config = BotConfig.from_env(require_token=True)
    app, _ = build_application(config)
    logger.info(
        "Ban Loung School Telegram Bot started! Firebase=%s/%s | Admins=%s | MappedTeachers=%s",
        config.firebase_url,
        config.firebase_root,
        config.admin_user_ids,
        list(config.teacher_class_map.keys()),
    )
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
