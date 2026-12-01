# -*- coding: utf-8 -*-
"""
Automated Verification & Non-Destructive Tests for Ban Loung School Telegram Bot.
Run unit tests offline:
    python test_bot_logic.py
Run live read-only Firebase connectivity smoke test (reads only, NEVER writes):
    python test_bot_logic.py --live-readonly
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from datetime import date
from pathlib import Path

from config import (
    BotConfig,
    KHMER_MONTH_NAMES,
    SCORE_SKILLS,
    SEMESTER_EXAM_SUBJECTS,
    format_khmer_date,
    get_holiday_name,
    normalize_class_token,
    parse_teacher_class_map,
    parse_validated_score,
)
from bot import SchoolTelegramBot, build_application
from firebase_client import ClassMeta, FirebaseSchoolClient, StudentLite, _parse_records_container
from state_store import BotStateStore


def test_khmer_numbers_and_score_validation() -> None:
    cases_valid = [
        ("0", 0),
        ("10", 10),
        ("8", 8),
        ("8.5", 8.5),
        ("8,5", 8.5),
        ("៩", 9),
        ("៩.៥", 9.5),
        ("១០", 10),
        ("7.44", 7.4),
        (" 6,55 ", 6.6),
    ]
    for raw, expected in cases_valid:
        ok, val, err = parse_validated_score(raw, 10.0)
        assert ok, f"Expected valid for {raw!r}, got err={err!r}"
        assert val == expected, f"Expected {expected!r} for {raw!r}, got {val!r}"

    cases_invalid = ["", "   ", "-1", "-0.5", "10.1", "11", "១១", "abc", "ល្អ", "NaN", "inf", "8.5.1"]
    for raw in cases_invalid:
        ok, val, err = parse_validated_score(raw, 10.0)
        assert not ok and val is None and err, f"Expected invalid for {raw!r}, got ok={ok}, val={val}"


def test_teacher_class_map_and_permissions() -> None:
    assert normalize_class_token("0") == "CLS_មត្តេយ្យ១"
    assert normalize_class_token("មត្តេយ្យ") == "CLS_មត្តេយ្យ១"
    assert normalize_class_token("1") == "CLS_G1"
    assert normalize_class_token("ថ្នាក់ទី២") == "CLS_G2"
    assert normalize_class_token("CLS_G6") == "CLS_G6"

    tmap = parse_teacher_class_map("101:0, 102:CLS_G1, 103:ថ្នាក់ទី៣|4")
    assert tmap[101] == ["CLS_មត្តេយ្យ១"]
    assert tmap[102] == ["CLS_G1"]
    assert tmap[103] == ["CLS_G3", "CLS_G4"]

    tmap_json = parse_teacher_class_map('{"201": "5", "202": ["CLS_G6", "0"]}')
    assert tmap_json[201] == ["CLS_G5"]
    assert tmap_json[202] == ["CLS_G6", "CLS_មត្តេយ្យ១"]

    cfg_strict = BotConfig(
        bot_token="test",
        firebase_url="https://example.firebaseio.com",
        firebase_root="banloung_school_db",
        firebase_secret="",
        google_credentials_path="",
        academic_year="២០២៦-២០២៧",
        admin_user_ids=[999],
        teacher_class_map=tmap,
        allow_unmapped_users=False,
    )
    assert cfg_strict.is_admin(999) is True
    assert cfg_strict.is_admin(101) is False
    assert cfg_strict.get_mapped_classes_for_user(999) is None
    assert cfg_strict.get_mapped_classes_for_user(102) == ["CLS_G1"]
    assert cfg_strict.get_mapped_classes_for_user(555) == []

    cfg_open = BotConfig(
        bot_token="test",
        firebase_url="https://example.firebaseio.com",
        firebase_root="banloung_school_db",
        firebase_secret="",
        google_credentials_path="",
        academic_year="២០២៦-២០២៧",
        admin_user_ids=[999],
        teacher_class_map=tmap,
        allow_unmapped_users=True,
    )
    assert cfg_open.get_mapped_classes_for_user(555) is None
    assert cfg_open.is_admin(555) is False


def _extract_callback_data(markup) -> list[str]:
    if not markup:
        return []
    out = []
    for row in markup.inline_keyboard:
        for btn in row:
            if btn.callback_data:
                out.append(btn.callback_data)
    return out


def test_per_class_env_vars_and_admin_ids() -> None:
    import os

    old_env = os.environ.copy()
    try:
        for k in list(os.environ.keys()):
            if k.startswith(("TEACHER_", "ADMIN_", "ALLOW_UNMAPPED")):
                os.environ.pop(k, None)

        os.environ["ADMIN_IDS"] = "9001, 9002"
        os.environ["ADMIN_USER_IDS"] = "9002,9003"
        os.environ["TEACHER_KINDERGARTEN_IDS"] = "100"
        os.environ["TEACHER_G1_IDS"] = "101, 102"
        os.environ["TEACHER_G2_IDS"] = "102"
        os.environ["TEACHER_G3_IDS"] = "103"
        os.environ["TEACHER_G4_IDS"] = "104"
        os.environ["TEACHER_G5_IDS"] = "105"
        os.environ["TEACHER_G6_IDS"] = "106"
        os.environ["TEACHER_CLASS_MAP"] = "107:CLS_G1"

        cfg = BotConfig.from_env(require_token=False)
        assert cfg.allow_unmapped_users is False
        assert cfg.admin_user_ids == [9001, 9002, 9003]
        assert cfg.is_admin(9001) and cfg.is_admin(9003) and not cfg.is_admin(101)
        assert cfg.get_mapped_classes_for_user(100) == ["CLS_មត្តេយ្យ១"]
        assert cfg.get_mapped_classes_for_user(101) == ["CLS_G1"]
        assert cfg.get_mapped_classes_for_user(102) == ["CLS_G1", "CLS_G2"]
        assert cfg.get_mapped_classes_for_user(103) == ["CLS_G3"]
        assert cfg.get_mapped_classes_for_user(104) == ["CLS_G4"]
        assert cfg.get_mapped_classes_for_user(105) == ["CLS_G5"]
        assert cfg.get_mapped_classes_for_user(106) == ["CLS_G6"]
        assert cfg.get_mapped_classes_for_user(107) == ["CLS_G1"]
        assert cfg.get_mapped_classes_for_user(888888) == []
    finally:
        os.environ.clear()
        os.environ.update(old_env)


def test_firebase_sparse_records_and_non_destructive_patches() -> None:
    # 1. Sparse list from Firebase
    raw_list = [None, {"status": "P", "reason": ""}, {"status": "L", "reason": "ឈឺ"}]
    parsed = _parse_records_container(raw_list)
    assert parsed == {
        "1": {"status": "P", "reason": ""},
        "2": {"status": "L", "reason": "ឈឺ"},
    }

    # 2. Dict format
    parsed_dict = _parse_records_container({"1": {"status": "A", "reason": "ធុរៈ"}})
    assert parsed_dict == {"1": {"status": "A", "reason": "ធុរៈ"}}

    cfg = BotConfig(
        bot_token="test",
        firebase_url="https://example.firebaseio.com",
        firebase_root="banloung_school_db",
        firebase_secret="",
        google_credentials_path="",
        academic_year="២០២៦-២០២៧",
    )
    fb = FirebaseSchoolClient(cfg)
    cls = ClassMeta(
        index=1,
        id="CLS_G1",
        grade="ថ្នាក់ទី១",
        academic_year="២០២៦-២០២៧",
        teacher="ផាន ផុស",
        student_count=2,
    )
    students = [
        StudentLite(0, 1, "101", "ក", "សុខ", "ក សុខ", "ប្រុស"),
        StudentLite(1, 2, "102", "ខ", "ចាន់", "ខ ចាន់", "ស្រី"),
    ]

    # New day toggle -> initializes full attendanceRecords/{dateStr} + updates ONLY target student + _syncMeta
    day_recs: dict = {}
    patch_new = fb.build_attendance_toggle_patch(
        cls=cls,
        students=students,
        date_str="2026-12-01",
        target_student=students[1],
        new_status="L",
        reason="ឈឺ",
        day_existed=False,
        day_records=day_recs,
    )
    assert "classes/1/attendanceRecords/2026-12-01" in patch_new
    assert patch_new["classes/1/attendanceRecords/2026-12-01"]["summary"] == {
        "total": 2,
        "present": 1,
        "excused": 1,
        "unexcused": 0,
    }
    assert "classes/1/students/1/dailyAttendance/2026-12-01" in patch_new
    assert "classes/1/students/0/dailyAttendance/2026-12-01" not in patch_new
    assert patch_new["_syncMeta"]["updatedClassIndex"] == 1
    assert patch_new["_syncMeta"]["updatedClassId"] == "CLS_G1"
    # Verify NO root or sibling class keys exist
    assert not any(k.startswith("classes/0") or k == "classes" for k in patch_new.keys())

    # Existing day toggle -> writes ONLY leaf record for target student
    existing_recs = {"1": {"status": "P", "reason": ""}, "2": {"status": "L", "reason": "ឈឺ"}}
    patch_exist = fb.build_attendance_toggle_patch(
        cls=cls,
        students=students,
        date_str="2026-12-01",
        target_student=students[0],
        new_status="A",
        reason="",
        day_existed=True,
        day_records=existing_recs,
    )
    assert "classes/1/attendanceRecords/2026-12-01" not in patch_exist
    assert patch_exist["classes/1/attendanceRecords/2026-12-01/records/1"] == {"status": "A", "reason": ""}
    assert patch_exist["classes/1/attendanceRecords/2026-12-01/summary"] == {
        "total": 2,
        "present": 0,
        "excused": 1,
        "unexcused": 1,
    }

    # Monthly score leaf patch
    m_patch = fb.build_score_patch(cls, "monthly", "មករា", 2, "kh_listen", 8.5)
    assert set(m_patch.keys()) == {
        "classes/1/monthlyScores/មករា/2/kh_listen",
        "classes/1/clearedScores/មករា",
        "_syncMeta",
    }
    assert m_patch["classes/1/monthlyScores/មករា/2/kh_listen"] == 8.5

    # Semester score leaf patch
    s_patch = fb.build_score_patch(cls, "semester", "1", 2, "math", 9)
    assert set(s_patch.keys()) == {
        "classes/1/semesterScores/1/2/math",
        "classes/1/clearedSemesterScores/1",
        "_syncMeta",
    }
    assert s_patch["classes/1/semesterScores/1/2/math"] == 9


def test_state_store_persistence() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        p = Path(tmpdir) / "bot_state.json"
        store1 = BotStateStore(p, default_notify=True)
        assert store1.is_admin_notify_enabled() is True
        assert store1.toggle_admin_notify() is False
        store1.record_submission({"type": "attendance", "grade": "ថ្នាក់ទី១"})

        store2 = BotStateStore(p, default_notify=True)
        assert store2.is_admin_notify_enabled() is False
        assert len(store2.get_recent_submissions()) == 1


def test_constants_match_webapp() -> None:
    assert len(KHMER_MONTH_NAMES) == 12
    assert len(SCORE_SKILLS) == 16
    assert len(SEMESTER_EXAM_SUBJECTS) == 12
    assert get_holiday_name(date(2026, 11, 9)) == "ពិធីបុណ្យឯករាជ្យជាតិ"
    assert "២០២៦" in format_khmer_date(date(2026, 12, 1))


async def live_readonly_smoke_test() -> None:
    cfg = BotConfig.from_env(require_token=False)
    fb = FirebaseSchoolClient(cfg)
    try:
        classes = await fb.get_active_classes(force_refresh=True)
        print(f"[LIVE] Active classes loaded: {len(classes)}")
        assert len(classes) >= 7, "Expected at least 7 active classes"
        for c in classes:
            print(f"  - [{c.index}] {c.id}: {c.grade} ({c.teacher}) | students={c.student_count}")

        students = await fb.get_class_students(classes[0].index)
        print(f"[LIVE] Loaded students for {classes[0].grade}: {len(students)}, first={students[0].full_name}")

        att_statuses = await fb.get_all_classes_attendance_status("2026-11-30")
        recorded = sum(1 for x in att_statuses if x["recorded"])
        print(f"[LIVE] Attendance status for 2026-11-30: {recorded}/{len(att_statuses)} recorded")

        scr_statuses = await fb.get_all_classes_scores_status("monthly", "មករា")
        print(f"[LIVE] Monthly scores status (មករា): {len(scr_statuses)} classes checked")
    finally:
        await fb.close()


async def test_bot_flows_mocked() -> None:
    """Test bot handlers, keyboard callback_data sizes, and interactive state transitions cleanly with mocks."""
    from types import SimpleNamespace
    from telegram.constants import ChatType

    class FakeFirebase:
        def __init__(self) -> None:
            self.patches = []
            self.classes = [
                ClassMeta(0, "CLS_មត្តេយ្យ១", "ថ្នាក់មត្តេយ្យ", "២០២៦-២០២៧", "លី ស្រីនូ", 2),
                ClassMeta(1, "CLS_G1", "ថ្នាក់ទី១", "២០២៦-២០២៧", "ផាន ផុស", 2),
            ]
            self.students = {
                0: [StudentLite(0, 1, "317", "កេត", "សុផាន់ណា", "កេត សុផាន់ណា", "ប្រុស"), StudentLite(1, 2, "308", "ខន", "លក្ខិណា", "ខន លក្ខិណា", "ស្រី")],
                1: [StudentLite(0, 1, "101", "ក", "សុខ", "ក សុខ", "ប្រុស"), StudentLite(1, 2, "102", "ខ", "ចាន់", "ខ ចាន់", "ស្រី")],
            }
            self.att = {1: {}}
            self.scores = {1: {"មករា": {"1": {"kh_listen": 7.5}}}}

        def invalidate_cache(self) -> None:
            pass

        async def get_active_classes(self, force_refresh: bool = False):
            return self.classes

        async def get_class_by_index(self, idx: int):
            return next((c for c in self.classes if c.index == idx), None)

        async def get_class_students(self, idx: int, force_refresh: bool = False):
            return self.students[idx]

        async def get_month_recorded_dates(self, idx: int, y: int, m: int):
            return set(self.att.get(idx, {}).keys())

        async def get_class_day_attendance(self, idx: int, date_str: str):
            day = self.att.get(idx, {}).get(date_str)
            return (day is not None, dict(day or {}), None)

        def _compute_day_summary(self, students, records):
            return FirebaseSchoolClient._compute_day_summary(students, records)

        async def save_student_day_status(self, cls, students, date_str, target_student, new_status, reason, day_existed, day_records):
            self.att.setdefault(cls.index, {}).setdefault(date_str, {})
            for s in students:
                day_records.setdefault(str(s.num), {"status": "P", "reason": ""})
            day_records[str(target_student.num)] = {"status": new_status, "reason": reason}
            self.att[cls.index][date_str] = dict(day_records)
            self.patches.append(("att_toggle", cls.index, date_str, target_student.num, new_status))
            return self._compute_day_summary(students, day_records)

        async def commit_full_day_attendance(self, cls, students, date_str, day_records, mark_all_present=False):
            for s in students:
                if mark_all_present:
                    day_records[str(s.num)] = {"status": "P", "reason": ""}
                else:
                    day_records.setdefault(str(s.num), {"status": "P", "reason": ""})
            self.att.setdefault(cls.index, {})[date_str] = dict(day_records)
            self.patches.append(("att_commit", cls.index, date_str))
            return self._compute_day_summary(students, day_records)

        async def get_available_score_months(self, idx: int):
            return set(self.scores.get(idx, {}).keys())

        async def get_available_semester_scores(self, idx: int):
            return {"1"}

        async def get_class_scores_period(self, idx: int, period_type: str, period_key: str):
            return dict(self.scores.get(idx, {}).get(period_key, {}))

        async def save_student_subject_score(self, cls, period_type, period_key, student_num, subject_key, score_value):
            self.scores.setdefault(cls.index, {}).setdefault(period_key, {}).setdefault(str(student_num), {})[subject_key] = score_value
            self.patches.append(("score_save", cls.index, period_key, student_num, subject_key, score_value))

        async def get_all_classes_attendance_status(self, date_str: str):
            return [
                {"class": c, "recorded": c.index == 1, "saved_at": None, "total": 2, "present": 2, "excused": 0, "unexcused": 0, "excused_nums": [], "unexcused_nums": [], "records": {}}
                for c in self.classes
            ]

        async def get_all_classes_scores_status(self, period_type: str, period_key: str):
            return [
                {"class": c, "has_node": True, "total_students": 2, "students_with_scores": 1, "total_subjects": 16, "completed_subjects": 0, "partial_subjects": 1, "subject_counts": {"kh_listen": 1}}
                for c in self.classes
            ]

    sent_messages = []

    class FakeMessage:
        def __init__(self, text=""):
            self.text = text

        async def reply_text(self, text, parse_mode=None, reply_markup=None):
            if reply_markup:
                for row in reply_markup.inline_keyboard:
                    for btn in row:
                        if btn.callback_data:
                            assert len(btn.callback_data.encode("utf-8")) <= 64, f"callback_data too long: {btn.callback_data}"
            sent_messages.append((text, reply_markup))

    class FakeCallbackQuery:
        def __init__(self, data: str):
            self.data = data
            self.message = FakeMessage()
            self.answers = []

        async def answer(self, text=None, show_alert=False):
            self.answers.append(text)

        async def edit_message_text(self, text, parse_mode=None, reply_markup=None):
            if reply_markup:
                for row in reply_markup.inline_keyboard:
                    for btn in row:
                        if btn.callback_data:
                            assert len(btn.callback_data.encode("utf-8")) <= 64, f"callback_data too long: {btn.callback_data}"
            sent_messages.append((text, reply_markup))

    class FakeBot:
        username = "banloung_test_bot"

        async def send_message(self, chat_id, text, parse_mode=None):
            sent_messages.append((f"[NOTIFY:{chat_id}] {text}", None))

    with tempfile.TemporaryDirectory() as tmpdir:
        cfg = BotConfig(
            bot_token="123456:TESTTOKEN",
            firebase_url="https://example.firebaseio.com",
            firebase_root="banloung_school_db",
            firebase_secret="",
            google_credentials_path="",
            academic_year="២០២៦-២០២៧",
            admin_user_ids=[999],
            teacher_class_map={102: ["CLS_G1"]},
            allow_unmapped_users=False,
        )
        # Ensure ApplicationBuilder validates cleanly without network call
        app, _ = build_application(cfg)
        assert app is not None

        fb = FakeFirebase()
        store = BotStateStore(Path(tmpdir) / "state.json", default_notify=True)
        bot = SchoolTelegramBot(cfg, fb, store)
        ctx = SimpleNamespace(bot=FakeBot())

        def make_update(uid: int, cb_data: str = None, text: str = None):
            user = SimpleNamespace(id=uid, full_name=f"User{uid}")
            chat = SimpleNamespace(type=ChatType.PRIVATE)
            q = FakeCallbackQuery(cb_data) if cb_data else None
            m = q.message if q else FakeMessage(text or "")
            return SimpleNamespace(
                effective_user=user,
                effective_chat=chat,
                effective_message=m,
                callback_query=q,
                get_bot=lambda: ctx.bot,
            )

        # 1. Unauthorized/unmapped user blocked cleanly, sees User ID and waiting notice
        sent_messages.clear()
        await bot.cmd_start(make_update(555, text="/start"), ctx)
        unmapped_msg, unmapped_kb = sent_messages[-1]
        assert "555" in unmapped_msg
        assert "រង់ចាំការកំណត់សិទ្ធិ" in unmapped_msg
        assert "att:entry" not in _extract_callback_data(unmapped_kb)

        # 2. Mapped single-class teacher (102 -> CLS_G1) on /start sees ONLY their class, zero class-picker buttons
        sent_messages.clear()
        await bot.cmd_start(make_update(102, text="/start"), ctx)
        home_msg, home_kb = sent_messages[-1]
        home_cbs = _extract_callback_data(home_kb)
        assert "ថ្នាក់ទី១" in home_msg
        assert "att:entry" in home_cbs and "scr:entry" in home_cbs
        assert "adm:menu" not in home_cbs
        assert not any(cb.startswith(("att:c:", "scr:c:")) for cb in home_cbs)

        # 2b. Attendance flow auto-selects CLS_G1 (no class picker, no switch-class button)
        sent_messages.clear()
        await bot.on_callback(make_update(102, cb_data="att:entry"), ctx)
        att_menu_msg, att_menu_kb = sent_messages[-1]
        att_cbs = _extract_callback_data(att_menu_kb)
        assert "ថ្នាក់ទី១" in att_menu_msg
        assert any(cb.startswith("att:d:1:") for cb in att_cbs)
        assert "att:entry" not in att_cbs

        # Cross-class tampering blocked strictly (cannot access or edit class index 0)
        patches_before = list(fb.patches)
        await bot.on_callback(make_update(102, cb_data="att:c:0"), ctx)
        await bot.on_callback(make_update(102, cb_data="att:d:0:2026-12-01"), ctx)
        await bot.on_callback(make_update(102, cb_data="att:t:0:2026-12-01:1:0"), ctx)
        await bot.on_callback(make_update(102, cb_data="att:save:0:2026-12-01"), ctx)
        await bot.on_callback(make_update(102, cb_data="scr:c:0"), ctx)
        await bot.on_callback(make_update(102, cb_data="adm:menu"), ctx)
        assert fb.patches == patches_before

        # Valid attendance save inside mapped class CLS_G1
        await bot.on_callback(make_update(102, cb_data="att:d:1:2026-12-01"), ctx)
        await bot.on_callback(make_update(102, cb_data="att:t:1:2026-12-01:2:0"), ctx)
        await bot.on_callback(make_update(102, cb_data="att:save:1:2026-12-01"), ctx)
        assert ("att_toggle", 1, "2026-12-01", 2, "L") in fb.patches
        assert ("att_commit", 1, "2026-12-01") in fb.patches
        assert any("[NOTIFY:999]" in msg for msg, _ in sent_messages)

        # 3. Mapped teacher score entry flow auto-selects CLS_G1 + invalid input rejection + valid save
        sent_messages.clear()
        await bot.on_callback(make_update(102, cb_data="scr:entry"), ctx)
        scr_menu_msg, scr_menu_kb = sent_messages[-1]
        assert "ថ្នាក់ទី១" in scr_menu_msg
        assert "scr:entry" not in _extract_callback_data(scr_menu_kb)
        await bot.on_callback(make_update(102, cb_data="scr:pm:m:0"), ctx)
        await bot.on_callback(make_update(102, cb_data="scr:sub:0"), ctx)
        await bot.on_text_message(make_update(102, text="15"), ctx)  # invalid > 10
        assert "ត្រូវស្ថិតនៅចន្លោះ" in sent_messages[-1][0]
        await bot.on_text_message(make_update(102, text="៩.៥"), ctx)
        assert ("score_save", 1, "មករា", 1, "kh_listen", 9.5) in fb.patches
        await bot.on_callback(make_update(102, cb_data="scr:done"), ctx)
        assert any("[NOTIFY:999]" in msg for msg, _ in sent_messages)

        # 4. Admin can still view ALL classes and monitor via adm:*
        sent_messages.clear()
        await bot.on_callback(make_update(999, cb_data="att:entry"), ctx)
        adm_att_cbs = _extract_callback_data(sent_messages[-1][1])
        assert "att:c:0" in adm_att_cbs and "att:c:1" in adm_att_cbs
        await bot.on_callback(make_update(999, cb_data="adm:menu"), ctx)
        await bot.on_callback(make_update(999, cb_data="adm:att:2026-12-01"), ctx)
        await bot.on_callback(make_update(999, cb_data="adm:scr_v:m:0"), ctx)
        await bot.on_callback(make_update(999, cb_data="adm:toggle_notify"), ctx)
        assert store.is_admin_notify_enabled() is False


def test_env_wizard_non_tty() -> None:
    """Verify ensure_env_file_ready creates .env from .env.example cleanly without crashing in non-TTY."""
    import contextlib
    import io
    import os
    import shutil
    from types import SimpleNamespace
    import bot as bot_module

    real_example = bot_module.BASE_DIR / ".env.example"
    assert real_example.exists(), ".env.example must exist"

    old_base_dir = bot_module.BASE_DIR
    old_stdin = sys.stdin
    old_env = os.environ.copy()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            shutil.copyfile(real_example, tmp_path / ".env.example")
            bot_module.BASE_DIR = tmp_path
            os.environ.pop("TELEGRAM_BOT_TOKEN", None)
            sys.stdin = SimpleNamespace(isatty=lambda: False)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ready_missing = bot_module.ensure_env_file_ready()

            created_env = tmp_path / ".env"
            assert created_env.exists(), ".env should be auto-created from .env.example"
            env_text = created_env.read_text(encoding="utf-8")
            assert "TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here" in env_text
            assert "ADMIN_IDS=" in env_text
            assert "TEACHER_G1_IDS=" in env_text
            assert "ALLOW_UNMAPPED_USERS=false" in env_text
            assert ready_missing is False

            os.environ["TELEGRAM_BOT_TOKEN"] = "123456:TESTTOKEN"
            assert bot_module.ensure_env_file_ready() is True
    finally:
        bot_module.BASE_DIR = old_base_dir
        sys.stdin = old_stdin
        os.environ.clear()
        os.environ.update(old_env)


def main() -> None:
    test_khmer_numbers_and_score_validation()
    test_teacher_class_map_and_permissions()
    test_per_class_env_vars_and_admin_ids()
    test_firebase_sparse_records_and_non_destructive_patches()
    test_state_store_persistence()
    test_constants_match_webapp()
    test_env_wizard_non_tty()
    asyncio.run(test_bot_flows_mocked())
    print("[PASS] All offline unit, callback length, and end-to-end mocked bot tests passed!")

    if "--live-readonly" in sys.argv:
        asyncio.run(live_readonly_smoke_test())
        print("[PASS] Live read-only Firebase smoke test passed!")


if __name__ == "__main__":
    main()
