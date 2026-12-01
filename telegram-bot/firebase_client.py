# -*- coding: utf-8 -*-
"""
Non-destructive, Quota-Saving Firebase Realtime Database Async REST Client.

Key guarantees:
1. NEVER performs full-root PUT/SET overwrites.
2. Uses shallow reads, single-field reads, $key range queries, and in-memory
   metadata/roster caching to minimize Firebase download quota.
3. Writes ONLY targeted leaf paths via atomic multi-path PATCH on the root node,
   including `_syncMeta` (`updatedClassIndex`, `updatedClassId`, `lastUpdatedAt`)
   so the Ban Loung Web App detects updates in real time without touching
   any other class, date, student, or module node.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from config import BotConfig, SCORE_SKILLS, SEMESTER_EXAM_SUBJECTS


@dataclass
class ClassMeta:
    index: int
    id: str
    grade: str
    academic_year: str
    teacher: str
    student_count: int


@dataclass
class StudentLite:
    arr_idx: int
    num: int
    student_id: str
    last_name: str
    first_name: str
    full_name: str
    gender: str


def _parse_records_container(raw: Any) -> Dict[str, Dict[str, Any]]:
    """
    Firebase coerces numeric keys 1..N into a sparse JSON array [null, rec1, ...].
    Convert either list or dict cleanly into {'1': rec1, ...}.
    """
    out: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw, list):
        for i, item in enumerate(raw):
            if item is not None:
                if isinstance(item, dict):
                    out[str(i)] = item
                elif isinstance(item, str):
                    out[str(i)] = {"status": item, "reason": ""}
    elif isinstance(raw, dict):
        for k, item in raw.items():
            if item is not None:
                if isinstance(item, dict):
                    out[str(k)] = item
                elif isinstance(item, str):
                    out[str(k)] = {"status": item, "reason": ""}
    return out


class FirebaseSchoolClient:
    def __init__(self, config: BotConfig, cache_ttl_seconds: int = 600) -> None:
        self.config = config
        self.base_url = f"{config.firebase_url}/{config.firebase_root}"
        self.cache_ttl = cache_ttl_seconds
        self._client: Optional[httpx.AsyncClient] = None
        self._google_creds = None
        self._classes_cache: Optional[List[ClassMeta]] = None
        self._classes_cache_at: float = 0.0
        # Map class_index -> (timestamp, List[StudentLite])
        self._students_cache: Dict[int, tuple[float, List[StudentLite]]] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=20.0)
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    def _auth_params(self) -> Dict[str, str]:
        if self.config.firebase_secret:
            return {"auth": self.config.firebase_secret}
        if self.config.google_credentials_path:
            try:
                from google.oauth2 import service_account
                from google.auth.transport.requests import Request

                if self._google_creds is None:
                    self._google_creds = service_account.Credentials.from_service_account_file(
                        self.config.google_credentials_path,
                        scopes=[
                            "https://www.googleapis.com/auth/userinfo.email",
                            "https://www.googleapis.com/auth/firebase.database",
                        ],
                    )
                if not self._google_creds.valid:
                    self._google_creds.refresh(Request())
                if self._google_creds.token:
                    return {"access_token": self._google_creds.token}
            except Exception:
                pass
        return {}

    async def _get(self, rel_path: str, params: Optional[Dict[str, str]] = None) -> Any:
        client = await self._get_client()
        q = self._auth_params()
        if params:
            q.update(params)
        url = f"{self.base_url}/{rel_path.lstrip('/')}" if rel_path else f"{self.base_url}.json"
        resp = await client.get(url, params=q)
        resp.raise_for_status()
        return resp.json()

    async def _patch_root(self, updates: Dict[str, Any]) -> Any:
        """
        Atomic multi-path PATCH on /banloung_school_db.json.
        Only updates explicit leaf paths listed in `updates`.
        """
        client = await self._get_client()
        q = self._auth_params()
        url = f"{self.base_url}.json"
        resp = await client.patch(
            url,
            params=q,
            content=json.dumps(updates, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        resp.raise_for_status()
        return resp.json()

    def invalidate_cache(self) -> None:
        self._classes_cache = None
        self._classes_cache_at = 0.0
        self._students_cache.clear()

    def _build_sync_meta(self, cls: ClassMeta) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return {
            "lastUpdatedAt": now_iso,
            "clientApp": "banloung-telegram-bot",
            "schoolName": "សាលាបឋមសិក្សា បាន្លួង",
            "updatedClassId": cls.id,
            "updatedClassIndex": int(cls.index),
        }

    # ------------------------------------------------------------------
    # Lightweight Class Metadata & Single-Class Roster (Quota Saving)
    # ------------------------------------------------------------------

    async def get_active_classes(self, force_refresh: bool = False) -> List[ClassMeta]:
        now = time.monotonic()
        if (
            not force_refresh
            and self._classes_cache is not None
            and (now - self._classes_cache_at) < self.cache_ttl
        ):
            return self._classes_cache

        shallow = await self._get("classes.json", {"shallow": "true"})
        if not shallow or not isinstance(shallow, dict):
            return []

        indices = sorted(int(k) for k in shallow.keys() if str(k).isdigit())

        async def fetch_meta(idx: int) -> Optional[ClassMeta]:
            cid, grade, year, teacher, st_shallow = await asyncio.gather(
                self._get(f"classes/{idx}/id.json"),
                self._get(f"classes/{idx}/grade.json"),
                self._get(f"classes/{idx}/academicYear.json"),
                self._get(f"classes/{idx}/teacher.json"),
                self._get(f"classes/{idx}/students.json", {"shallow": "true"}),
            )
            if not cid and not grade:
                return None
            cnt = len(st_shallow) if isinstance(st_shallow, dict) else (len(st_shallow) if isinstance(st_shallow, list) else 0)
            return ClassMeta(
                index=idx,
                id=str(cid or f"CLS_{idx}"),
                grade=str(grade or f"ថ្នាក់ #{idx}"),
                academic_year=str(year or self.config.academic_year),
                teacher=str(teacher or ""),
                student_count=cnt,
            )

        metas_raw = await asyncio.gather(*(fetch_meta(i) for i in indices))
        target_year = self.config.academic_year
        active = [
            m for m in metas_raw
            if m is not None and m.academic_year == target_year and m.student_count > 0
        ]
        if not active:
            active = [m for m in metas_raw if m is not None and m.student_count > 0]
        active.sort(key=lambda c: c.index)
        self._classes_cache = active
        self._classes_cache_at = now
        return active

    async def get_class_by_index(self, class_index: int) -> Optional[ClassMeta]:
        classes = await self.get_active_classes()
        for c in classes:
            if c.index == class_index:
                return c
        return None

    async def get_class_students(self, class_index: int, force_refresh: bool = False) -> List[StudentLite]:
        now = time.monotonic()
        cached = self._students_cache.get(class_index)
        if not force_refresh and cached and (now - cached[0]) < self.cache_ttl:
            return cached[1]

        raw_students = await self._get(f"classes/{class_index}/students.json")
        lite_list: List[StudentLite] = []

        if isinstance(raw_students, list):
            items = [(idx, s) for idx, s in enumerate(raw_students) if isinstance(s, dict)]
        elif isinstance(raw_students, dict):
            items = [
                (int(k) if str(k).isdigit() else k, s)
                for k, s in sorted(
                    raw_students.items(),
                    key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 9999,
                )
                if isinstance(s, dict)
            ]
        else:
            items = []

        for arr_idx, s in items:
            ln = str(s.get("lastName") or "").strip()
            fn = str(s.get("firstName") or "").strip()
            full = str(s.get("fullName") or f"{ln} {fn}".strip()).strip()
            num_raw = s.get("num")
            num = int(num_raw) if str(num_raw).isdigit() else (int(arr_idx) + 1)
            lite_list.append(
                StudentLite(
                    arr_idx=int(arr_idx),
                    num=num,
                    student_id=str(s.get("studentId") or ""),
                    last_name=ln,
                    first_name=fn,
                    full_name=full or f"សិស្ស #{num}",
                    gender=str(s.get("gender") or ""),
                )
            )

        self._students_cache[class_index] = (now, lite_list)
        return lite_list

    # ------------------------------------------------------------------
    # Attendance Queries & Atomic Non-Destructive Saves
    # ------------------------------------------------------------------

    async def get_month_recorded_dates(self, class_index: int, year: int, month: int) -> set[str]:
        data = await self.get_month_attendance_range(class_index, year, month)
        return {k for k, v in data.items() if isinstance(v, dict) and v.get("records")}

    async def get_month_attendance_range(self, class_index: int, year: int, month: int) -> Dict[str, Any]:
        prefix = f"{year:04d}-{month:02d}"
        data = await self._get(
            f"classes/{class_index}/attendanceRecords.json",
            {"orderBy": '"$key"', "startAt": json.dumps(f"{prefix}-01"), "endAt": json.dumps(f"{prefix}-31")},
        )
        return data if isinstance(data, dict) else {}

    async def get_class_day_attendance(
        self, class_index: int, date_str: str
    ) -> tuple[bool, Dict[str, Dict[str, str]], Optional[str]]:
        """
        Fetch ONLY one day's attendanceRecords node (~1-2 KB).
        Returns (exists_in_cloud, {str(stu_num): {"status": ..., "reason": ...}}, saved_at).
        """
        day_obj = await self._get(f"classes/{class_index}/attendanceRecords/{date_str}.json")
        if not isinstance(day_obj, dict) or "records" not in day_obj:
            return False, {}, None
        recs = _parse_records_container(day_obj.get("records"))
        normed: Dict[str, Dict[str, str]] = {}
        for k, v in recs.items():
            normed[str(k)] = {
                "status": str(v.get("status") or "P"),
                "reason": str(v.get("reason") or ""),
            }
        return True, normed, day_obj.get("savedAt")

    @staticmethod
    def _compute_day_summary(students: List[StudentLite], day_records: Dict[str, Dict[str, str]]) -> Dict[str, int]:
        cnt_p = cnt_l = cnt_a = 0
        for st in students:
            rec = day_records.get(str(st.num))
            status = (rec or {}).get("status", "P")
            if status == "L":
                cnt_l += 1
            elif status == "A":
                cnt_a += 1
            else:
                cnt_p += 1
        return {
            "total": len(students),
            "present": cnt_p,
            "excused": cnt_l,
            "unexcused": cnt_a,
        }

    def build_attendance_toggle_patch(
        self,
        cls: ClassMeta,
        students: List[StudentLite],
        date_str: str,
        target_student: StudentLite,
        new_status: str,
        reason: str,
        day_existed: bool,
        day_records: Dict[str, Dict[str, str]],
    ) -> Dict[str, Any]:
        """
        Build atomic multi-path PATCH updates for toggling a single student's status.
        Initializes the full `records` map ONLY if this date does not exist yet in Cloud.
        """
        now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        updated_records = {str(k): dict(v) for k, v in day_records.items()}
        for st in students:
            updated_records.setdefault(str(st.num), {"status": "P", "reason": ""})
        updated_records[str(target_student.num)] = {"status": new_status, "reason": reason}

        summary = self._compute_day_summary(students, updated_records)
        base_cls = f"classes/{cls.index}"
        att_base = f"{base_cls}/attendanceRecords/{date_str}"
        stu_base = f"{base_cls}/students/{target_student.arr_idx}"

        updates: Dict[str, Any] = {}
        if not day_existed:
            updates[att_base] = {
                "date": date_str,
                "savedAt": now_iso,
                "records": updated_records,
                "summary": summary,
            }
        else:
            updates[f"{att_base}/records/{target_student.num}"] = {
                "status": new_status,
                "reason": reason,
            }
            updates[f"{att_base}/savedAt"] = now_iso
            updates[f"{att_base}/summary"] = summary

        updates[f"{stu_base}/dailyAttendance/{date_str}"] = {
            "status": new_status,
            "reason": reason,
        }
        updates[f"{stu_base}/todayStatus"] = new_status
        updates[f"{stu_base}/todayReason"] = reason
        updates[f"{stu_base}/activeAttDate"] = date_str
        updates[f"{base_cls}/clearedYearly"] = False
        updates["_syncMeta"] = self._build_sync_meta(cls)
        return updates

    async def save_student_day_status(
        self,
        cls: ClassMeta,
        students: List[StudentLite],
        date_str: str,
        target_student: StudentLite,
        new_status: str,
        reason: str,
        day_existed: bool,
        day_records: Dict[str, Dict[str, str]],
    ) -> Dict[str, int]:
        updates = self.build_attendance_toggle_patch(
            cls=cls,
            students=students,
            date_str=date_str,
            target_student=target_student,
            new_status=new_status,
            reason=reason,
            day_existed=day_existed,
            day_records=day_records,
        )
        await self._patch_root(updates)
        # Mutate in-memory dict cleanly after commit
        for st in students:
            day_records.setdefault(str(st.num), {"status": "P", "reason": ""})
        day_records[str(target_student.num)] = {"status": new_status, "reason": reason}
        return self._compute_day_summary(students, day_records)

    async def commit_full_day_attendance(
        self,
        cls: ClassMeta,
        students: List[StudentLite],
        date_str: str,
        day_records: Dict[str, Dict[str, str]],
        mark_all_present: bool = False,
    ) -> Dict[str, int]:
        """
        Ensure complete day record on Firebase and synchronize each student's
        `dailyAttendance/{dateStr}`, `monthlyAttendance/{YYYY-MM}`, and `attendance`
        without modifying any other date, month, or class.
        """
        now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        full_records: Dict[str, Dict[str, str]] = {}
        for st in students:
            if mark_all_present:
                full_records[str(st.num)] = {"status": "P", "reason": ""}
            else:
                prev = day_records.get(str(st.num)) or {}
                full_records[str(st.num)] = {
                    "status": str(prev.get("status") or "P"),
                    "reason": str(prev.get("reason") or ""),
                }

        parts = date_str.split("-")
        year_num, month_num = int(parts[0]), int(parts[1])
        month_prefix = f"{year_num:04d}-{month_num:02d}"

        # Fetch only this month's attendance records to compute accurate monthly totals
        month_data = await self.get_month_attendance_range(cls.index, year_num, month_num)
        month_data[date_str] = {
            "date": date_str,
            "savedAt": now_iso,
            "records": full_records,
        }

        summary = self._compute_day_summary(students, full_records)
        base_cls = f"classes/{cls.index}"
        updates: Dict[str, Any] = {
            f"{base_cls}/attendanceRecords/{date_str}": {
                "date": date_str,
                "savedAt": now_iso,
                "records": full_records,
                "summary": summary,
            },
            f"{base_cls}/clearedYearly": False,
            "_syncMeta": self._build_sync_meta(cls),
        }

        for st in students:
            rec_today = full_records[str(st.num)]
            stu_base = f"{base_cls}/students/{st.arr_idx}"
            updates[f"{stu_base}/dailyAttendance/{date_str}"] = rec_today
            updates[f"{stu_base}/todayStatus"] = rec_today["status"]
            updates[f"{stu_base}/todayReason"] = rec_today["reason"]
            updates[f"{stu_base}/activeAttDate"] = date_str

            m_exc = m_unexc = m_pres = m_tot = 0
            for d_key, d_obj in month_data.items():
                if not str(d_key).startswith(month_prefix) or not isinstance(d_obj, dict):
                    continue
                d_recs = _parse_records_container(d_obj.get("records"))
                r = d_recs.get(str(st.num))
                if r:
                    m_tot += 1
                    st_code = r.get("status")
                    if st_code == "L":
                        m_exc += 1
                    elif st_code == "A":
                        m_unexc += 1
                    elif st_code == "P":
                        m_pres += 1

            updates[f"{stu_base}/monthlyAttendance/{month_prefix}"] = {
                "excused": m_exc,
                "unexcused": m_unexc,
                "present": m_pres,
                "totalRecorded": m_tot,
            }
            updates[f"{stu_base}/attendance"] = {
                "excused": m_exc,
                "unexcused": m_unexc,
            }

        await self._patch_root(updates)
        day_records.clear()
        day_records.update(full_records)
        return summary

    # ------------------------------------------------------------------
    # Monthly & Semester Scores Queries + Instant Leaf Saves
    # ------------------------------------------------------------------

    async def get_available_score_months(self, class_index: int) -> set[str]:
        shallow = await self._get(f"classes/{class_index}/monthlyScores.json", {"shallow": "true"})
        return set(shallow.keys()) if isinstance(shallow, dict) else set()

    async def get_available_semester_scores(self, class_index: int) -> set[str]:
        shallow = await self._get(f"classes/{class_index}/semesterScores.json", {"shallow": "true"})
        return set(shallow.keys()) if isinstance(shallow, dict) else set()

    async def get_class_scores_period(
        self, class_index: int, period_type: str, period_key: str
    ) -> Dict[str, Dict[str, Any]]:
        """
        Fetch ONLY one month (`monthlyScores/{month_name}`) OR one semester (`semesterScores/{sem}`).
        """
        node = "monthlyScores" if period_type == "monthly" else "semesterScores"
        raw = await self._get(f"classes/{class_index}/{node}/{period_key}.json")
        return _parse_records_container(raw)

    def build_score_patch(
        self,
        cls: ClassMeta,
        period_type: str,
        period_key: str,
        student_num: int,
        subject_key: str,
        score_value: float | int,
    ) -> Dict[str, Any]:
        base_cls = f"classes/{cls.index}"
        if period_type == "monthly":
            updates: Dict[str, Any] = {
                f"{base_cls}/monthlyScores/{period_key}/{student_num}/{subject_key}": score_value,
                f"{base_cls}/clearedScores/{period_key}": False,
                "_syncMeta": self._build_sync_meta(cls),
            }
        else:
            updates = {
                f"{base_cls}/semesterScores/{period_key}/{student_num}/{subject_key}": score_value,
                f"{base_cls}/clearedSemesterScores/{period_key}": False,
                "_syncMeta": self._build_sync_meta(cls),
            }
        return updates

    async def save_student_subject_score(
        self,
        cls: ClassMeta,
        period_type: str,
        period_key: str,
        student_num: int,
        subject_key: str,
        score_value: float | int,
    ) -> None:
        updates = self.build_score_patch(
            cls=cls,
            period_type=period_type,
            period_key=period_key,
            student_num=student_num,
            subject_key=subject_key,
            score_value=score_value,
        )
        await self._patch_root(updates)

    # ------------------------------------------------------------------
    # Admin Monitoring Aggregations (Ultra-Light Concurrent Queries)
    # ------------------------------------------------------------------

    async def get_all_classes_attendance_status(self, date_str: str) -> List[Dict[str, Any]]:
        classes = await self.get_active_classes()

        async def inspect_one(cls: ClassMeta) -> Dict[str, Any]:
            exists, recs, saved_at = await self.get_class_day_attendance(cls.index, date_str)
            cnt_p = cnt_l = cnt_a = 0
            excused_nums: List[int] = []
            unexcused_nums: List[int] = []
            if exists:
                for k, r in recs.items():
                    st = r.get("status", "P")
                    if st == "L":
                        cnt_l += 1
                        if str(k).isdigit():
                            excused_nums.append(int(k))
                    elif st == "A":
                        cnt_a += 1
                        if str(k).isdigit():
                            unexcused_nums.append(int(k))
                    else:
                        cnt_p += 1
                # If sparse/incomplete dict, fill remaining students as P in counts
                accounted = cnt_p + cnt_l + cnt_a
                if cls.student_count > accounted:
                    cnt_p += cls.student_count - accounted
            return {
                "class": cls,
                "recorded": exists,
                "saved_at": saved_at,
                "total": cls.student_count,
                "present": cnt_p,
                "excused": cnt_l,
                "unexcused": cnt_a,
                "excused_nums": sorted(excused_nums),
                "unexcused_nums": sorted(unexcused_nums),
                "records": recs,
            }

        results = await asyncio.gather(*(inspect_one(c) for c in classes))
        return list(results)

    async def get_all_classes_scores_status(
        self, period_type: str, period_key: str
    ) -> List[Dict[str, Any]]:
        classes = await self.get_active_classes()
        subjects = SCORE_SKILLS if period_type == "monthly" else SEMESTER_EXAM_SUBJECTS

        async def inspect_one(cls: ClassMeta) -> Dict[str, Any]:
            scores_map = await self.get_class_scores_period(cls.index, period_type, period_key)
            students_with_any = 0
            subj_counts: Dict[str, int] = {s["key"]: 0 for s in subjects}

            for _, rec in scores_map.items():
                if not isinstance(rec, dict):
                    continue
                has_any_nonzero = False
                for s in subjects:
                    k = s["key"]
                    val = rec.get(k)
                    if val is not None and str(val).strip() != "":
                        try:
                            if float(val) > 0:
                                subj_counts[k] += 1
                                has_any_nonzero = True
                        except (ValueError, TypeError):
                            pass
                if has_any_nonzero:
                    students_with_any += 1

            completed_subjects = sum(1 for k, c in subj_counts.items() if cls.student_count > 0 and c >= cls.student_count)
            partial_subjects = sum(1 for k, c in subj_counts.items() if 0 < c < cls.student_count)
            return {
                "class": cls,
                "has_node": len(scores_map) > 0,
                "total_students": cls.student_count,
                "students_with_scores": students_with_any,
                "total_subjects": len(subjects),
                "completed_subjects": completed_subjects,
                "partial_subjects": partial_subjects,
                "subject_counts": subj_counts,
            }

        results = await asyncio.gather(*(inspect_one(c) for c in classes))
        return list(results)
