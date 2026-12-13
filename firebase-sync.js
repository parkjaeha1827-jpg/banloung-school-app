/**
 * ==========================================================================
 * BANLOUNG PRIMARY SCHOOL APP - FIREBASE REALTIME DATABASE SYNC MANAGER
 * គ្រប់គ្រងការតភ្ជាប់ និងសមកាលកម្មទិន្នន័យកណ្ដាលជាមួយ Firebase Realtime Database
 * ប្រើប្រព័ន្ធ Granular Multi-Path Patch + Per-Section Revision (Cloud-First, Quota-Safe)
 * ==========================================================================
 */

(function () {
  'use strict';

  // 1. Firebase Configuration
  const firebaseConfig = {
    apiKey: "AIzaSyCvB9GGrmvOl6IUa5SLwoF_T6KhHA6bViQ",
    authDomain: "banloung-school-db.firebaseapp.com",
    databaseURL: "https://banloung-school-db-default-rtdb.firebaseio.com",
    projectId: "banloung-school-db",
    storageBucket: "banloung-school-db.firebasestorage.app",
    messagingSenderId: "391435229937",
    appId: "1:391435229937:web:2bb6bc1cc31393d5a91a18",
    measurementId: "G-LF3SNHMNZJ"
  };

  const DB_STORAGE_KEY = "banloung_school_db";
  const CUSTOM_PASSWORDS_STORAGE_KEY = "banloung_custom_passwords";
  const QUEUE_STORAGE_KEY = "banloung_pending_sync_queue";
  const CLOUD_STATE_STORAGE_KEY = "banloung_cloud_sync_state";

  const TOP_LEVEL_SECTIONS = [
    "schoolInfo",
    "schoolProfile",
    "teachers",
    "staffList",
    "examRooms",
    "hpvList",
    "studyBookProfiles",
    "customPasswords"
  ];
  const ARRAY_TOP_LEVEL_SECTIONS = new Set(["teachers", "staffList", "examRooms", "hpvList"]);

  function toAsciiDigits(str) {
    return String(str || "").replace(/[០-៩]/g, ch => String(ch.charCodeAt(0) - 0x17E0));
  }

  function getAcademicYearStorageKey(yearStr) {
    const ascii = toAsciiDigits(yearStr).trim();
    const m = ascii.match(/(\d{4})\s*-\s*(\d{4})/);
    return m ? (m[1] + "-" + m[2]) : "";
  }

  function isIsolatedAcademicYear(yearStr) {
    const key = getAcademicYearStorageKey(yearStr);
    if (!key) return false;
    const startYear = parseInt(key.split("-")[0], 10);
    return !isNaN(startYear) && startYear >= 2028;
  }

  function ensureIsolatedClassSlot(rootObj, clsObj) {
    if (!rootObj || !clsObj || !isIsolatedAcademicYear(clsObj.academicYear)) return null;
    const yearKey = getAcademicYearStorageKey(clsObj.academicYear);
    if (!yearKey) return null;
    if (!rootObj.academicYearData || typeof rootObj.academicYearData !== "object") {
      rootObj.academicYearData = {};
    }
    if (!rootObj.academicYearData[yearKey] || typeof rootObj.academicYearData[yearKey] !== "object") {
      rootObj.academicYearData[yearKey] = { classes: [] };
    }
    if (!Array.isArray(rootObj.academicYearData[yearKey].classes)) {
      rootObj.academicYearData[yearKey].classes = normalizeArrayLike(rootObj.academicYearData[yearKey].classes);
    }
    const yrClasses = rootObj.academicYearData[yearKey].classes;
    let slotIdx = yrClasses.findIndex(c => c && clsObj.id && c.id === clsObj.id);
    if (slotIdx < 0 && clsObj.grade) {
      slotIdx = yrClasses.findIndex(c => c && c.grade === clsObj.grade && getAcademicYearStorageKey(c.academicYear) === yearKey);
    }
    if (slotIdx < 0) {
      slotIdx = yrClasses.length;
      yrClasses.push(clsObj);
    } else {
      yrClasses[slotIdx] = clsObj;
    }
    return {
      yearKey,
      secKey: "ay_" + yearKey,
      slotIdx,
      basePrefix: "academicYearData/" + yearKey + "/classes/" + slotIdx
    };
  }

  function buildCloudRootPayloadData(db) {
    const cloned = deepClone(db) || {};
    const baseClasses = [];
    const mirroredIsolated = [];
    if (Array.isArray(cloned.classes)) {
      cloned.classes.forEach(cls => {
        if (!cls || typeof cls !== "object") return;
        if (isIsolatedAcademicYear(cls.academicYear)) {
          mirroredIsolated.push(cls);
        } else {
          baseClasses.push(cls);
        }
      });
    }
    cloned.classes = baseClasses;
    if (mirroredIsolated.length > 0 || (cloned.academicYearData && typeof cloned.academicYearData === "object")) {
      const yrData = (cloned.academicYearData && typeof cloned.academicYearData === "object")
        ? deepClone(cloned.academicYearData)
        : {};
      Object.keys(yrData).forEach(k => {
        if (yrData[k] && typeof yrData[k] === "object") {
          yrData[k].classes = normalizeArrayLike(yrData[k].classes);
        }
      });
      const wrap = { academicYearData: yrData };
      mirroredIsolated.forEach(cls => {
        ensureIsolatedClassSlot(wrap, cls);
      });
      cloned.academicYearData = wrap.academicYearData;
    }
    return cloned;
  }

  // State
  const syncState = {
    initialized: false,
    isConnected: false,
    isVerifiedOnline: false,
    isSyncing: false,
    isFlushing: false,
    lastSyncTime: null,
    lastMetaCheckMs: 0,
    lastManualRefreshMs: 0,
    rulesRequired: false,
    saveDebounceTimer: null,
    pendingRenderAfterBlur: false,
    onInitialDataCb: null,
    onRemoteUpdateCb: null,
    getLocalDataCb: null
  };

  let rtdb = null;
  let schoolDbRef = null;
  let cloudBaseline = null;
  const sessionWriteIds = new Set();
  let connectedValueCb = null;
  let metaValueCb = null;
  let queuedCloudMeta = null;
  let processingCloudMeta = false;
  let lastCloudMetaProcessed = false;

  // ==========================================================================
  // 2. HELPERS: SANITIZE, PATH READ/WRITE, NORMALIZE & DIFF
  // ==========================================================================

  function deepClone(obj) {
    if (obj === undefined || obj === null) return null;
    try {
      return JSON.parse(JSON.stringify(obj));
    } catch (e) {
      return null;
    }
  }

  function sanitizeForFirebase(val) {
    if (val === undefined) return null;
    if (val === null) return null;
    if (typeof val === "number") {
      return Number.isFinite(val) ? val : null;
    }
    if (typeof val !== "object") return val;

    if (Array.isArray(val)) {
      return val.map(item => (item === undefined ? null : sanitizeForFirebase(item)));
    }

    const out = {};
    Object.keys(val).forEach(k => {
      if (k === "" || k.indexOf("/") !== -1) return;
      const v = val[k];
      if (v !== undefined) {
        out[k] = sanitizeForFirebase(v);
      }
    });
    return out;
  }

  function normalizeArrayLike(raw) {
    if (!raw) return [];
    if (Array.isArray(raw)) {
      return raw.filter(item => item !== null && item !== undefined);
    }
    if (typeof raw === "object") {
      return Object.keys(raw)
        .sort((a, b) => {
          const na = Number(a);
          const nb = Number(b);
          if (!isNaN(na) && !isNaN(nb)) return na - nb;
          return a.localeCompare(b);
        })
        .map(k => raw[k])
        .filter(item => item !== null && item !== undefined);
    }
    return [];
  }

  function getValueAtPath(rootObj, pathStr) {
    if (!rootObj || !pathStr) return undefined;
    const parts = pathStr.split("/").filter(Boolean);
    let cur = rootObj;
    for (let i = 0; i < parts.length; i++) {
      if (cur === null || cur === undefined || typeof cur !== "object") {
        return undefined;
      }
      cur = cur[parts[i]];
    }
    return cur;
  }

  function setValueAtPath(rootObj, pathStr, val) {
    if (!rootObj || !pathStr) return;
    const parts = pathStr.split("/").filter(Boolean);
    if (parts.length === 0) return;

    let cur = rootObj;
    for (let i = 0; i < parts.length - 1; i++) {
      const seg = parts[i];
      if (cur[seg] === null || cur[seg] === undefined || typeof cur[seg] !== "object") {
        const nextIsIdx = /^\d+$/.test(parts[i + 1]);
        cur[seg] = (seg === "classes" || seg === "students" || nextIsIdx && Array.isArray(cur[seg])) ? [] : {};
      }
      cur = cur[seg];
    }

    const leaf = parts[parts.length - 1];
    if (val === null || val === undefined) {
      if (Array.isArray(cur)) {
        const idx = parseInt(leaf, 10);
        if (!isNaN(idx) && idx >= 0 && idx < cur.length) {
          cur[idx] = null;
        }
      } else {
        delete cur[leaf];
      }
    } else {
      cur[leaf] = deepClone(val);
    }
  }

  function pruneOverlappingPaths(updates) {
    const keys = Object.keys(updates).sort((a, b) => a.length - b.length);
    const result = {};
    keys.forEach(k => {
      const hasAncestor = Object.keys(result).some(parent => k === parent || k.startsWith(parent + "/"));
      if (!hasAncestor) {
        result[k] = updates[k];
      }
    });
    return result;
  }

  function deepEqualJson(a, b) {
    if (a === b) return true;
    try {
      return JSON.stringify(sanitizeForFirebase(a)) === JSON.stringify(sanitizeForFirebase(b));
    } catch (e) {
      return false;
    }
  }

  function sectionKeyToPath(secKey) {
    if (!secKey) return null;
    if (secKey.startsWith("c_")) {
      const idx = secKey.substring(2);
      if (/^\d+$/.test(idx)) return "classes/" + idx;
    }
    if (secKey.startsWith("ay_")) {
      const yKey = secKey.substring(3);
      if (/^\d{4}-\d{4}$/.test(yKey)) return "academicYearData/" + yKey;
    }
    if (TOP_LEVEL_SECTIONS.includes(secKey)) {
      return secKey;
    }
    return null;
  }

  function pathToSectionKey(pathStr) {
    if (!pathStr) return null;
    const clean = pathStr.replace(/^\/+/, "");
    if (clean.startsWith("classes/")) {
      const parts = clean.split("/");
      if (parts.length >= 2 && /^\d+$/.test(parts[1])) {
        return "c_" + parts[1];
      }
    }
    if (clean.startsWith("academicYearData/")) {
      const parts = clean.split("/");
      if (parts.length >= 2 && /^\d{4}-\d{4}$/.test(parts[1])) {
        return "ay_" + parts[1];
      }
    }
    const top = clean.split("/")[0];
    if (TOP_LEVEL_SECTIONS.includes(top)) {
      return top;
    }
    return null;
  }

  function normalizeSingleClassObject(cls) {
    if (!cls || typeof cls !== "object") return cls;
    const copy = deepClone(cls) || {};
    copy.students = normalizeArrayLike(copy.students);

    if (!copy.attendanceRecords || typeof copy.attendanceRecords !== "object") {
      copy.attendanceRecords = {};
    } else if (Array.isArray(copy.attendanceRecords)) {
      const obj = {};
      copy.attendanceRecords.forEach((item, idx) => {
        if (item && item.date) obj[item.date] = item;
        else if (item) obj[String(idx)] = item;
      });
      copy.attendanceRecords = obj;
    }

    Object.keys(copy.attendanceRecords).forEach(dKey => {
      const dObj = copy.attendanceRecords[dKey];
      if (dObj && Array.isArray(dObj.records)) {
        const recObj = {};
        dObj.records.forEach((rec, idx) => {
          if (rec) recObj[String(idx)] = rec;
        });
        dObj.records = recObj;
      }
    });

    if (!copy.monthlyDates || typeof copy.monthlyDates !== "object") {
      copy.monthlyDates = {};
    }

    if (!copy.extraHolidays || typeof copy.extraHolidays !== "object" || Array.isArray(copy.extraHolidays)) {
      copy.extraHolidays = {};
    } else {
      Object.keys(copy.extraHolidays).forEach(dk => {
        const val = copy.extraHolidays[dk];
        if (!val || (typeof val === "object" && val.isHoliday === false)) {
          delete copy.extraHolidays[dk];
        }
      });
    }

    copy.totalStudents = copy.students.length;
    copy.femaleStudents = copy.students.filter(s => s && s.gender === "ស្រី").length;
    copy.maleStudents = copy.totalStudents - copy.femaleStudents;
    return copy;
  }

  function syncCustomPasswordsSideEffects(db) {
    if (!db || !db.customPasswords || typeof db.customPasswords !== "object") return;
    try {
      const existingRaw = localStorage.getItem(CUSTOM_PASSWORDS_STORAGE_KEY);
      const existing = existingRaw ? JSON.parse(existingRaw) : {};
      const mergedPwds = Object.assign({}, existing, db.customPasswords);
      localStorage.setItem(CUSTOM_PASSWORDS_STORAGE_KEY, JSON.stringify(mergedPwds));
    } catch (e) {}
    if (window.authSystem && typeof window.authSystem.syncTeachers === "function") {
      try {
        window.authSystem.syncTeachers();
      } catch (e) {}
    }
  }

  function persistLocalCacheDb(db) {
    if (!db) return;
    try {
      localStorage.setItem(DB_STORAGE_KEY, JSON.stringify(db));
    } catch (e) {
      console.warn("[FirebaseSync] localStorage cache write failed:", e);
    }
  }

  function setCloudBaseline(db) {
    if (!db) return;
    cloudBaseline = deepClone(db);
  }

  // ==========================================================================
  // 3. APPLIED CLOUD META STATE (TRACKS PER-SECTION REVISIONS IN LOCALSTORAGE)
  // ==========================================================================

  function getLastAppliedMeta() {
    try {
      const raw = localStorage.getItem(CLOUD_STATE_STORAGE_KEY);
      if (!raw) return { lastUpdatedAt: null, serverTime: 0, lastWriteId: null, sections: null };
      const parsed = JSON.parse(raw);
      return {
        lastUpdatedAt: parsed.lastUpdatedAt || null,
        serverTime: Number(parsed.serverTime || 0),
        lastWriteId: parsed.lastWriteId || null,
        sections: (parsed.sections && typeof parsed.sections === "object") ? parsed.sections : null
      };
    } catch (e) {
      return { lastUpdatedAt: null, serverTime: 0, lastWriteId: null, sections: null };
    }
  }

  function saveLastAppliedMeta(meta) {
    try {
      localStorage.setItem(CLOUD_STATE_STORAGE_KEY, JSON.stringify({
        lastUpdatedAt: meta.lastUpdatedAt || null,
        serverTime: Number(meta.serverTime || 0),
        lastWriteId: meta.lastWriteId || null,
        sections: meta.sections || null
      }));
    } catch (e) {}
  }

  function buildSectionsSnapshotFromCloudMeta(cloudMeta, db) {
    const sections = {};
    if (cloudMeta && cloudMeta.sections && typeof cloudMeta.sections === "object") {
      Object.keys(cloudMeta.sections).forEach(k => {
        if (cloudMeta.sections[k]) sections[k] = cloudMeta.sections[k];
      });
    }
    const baseToken = (cloudMeta && cloudMeta.lastUpdatedAt) ? ("init_" + cloudMeta.lastUpdatedAt) : "init";
    TOP_LEVEL_SECTIONS.forEach(sec => {
      if (!sections[sec] && db && db[sec] !== undefined) {
        sections[sec] = baseToken;
      }
    });
    if (db && Array.isArray(db.classes)) {
      db.classes.forEach((cls, idx) => {
        if (cls && isIsolatedAcademicYear(cls.academicYear)) return;
        const k = "c_" + idx;
        if (!sections[k]) sections[k] = baseToken;
      });
    }
    if (db && db.academicYearData && typeof db.academicYearData === "object") {
      Object.keys(db.academicYearData).forEach(yKey => {
        const k = "ay_" + yKey;
        if (!sections[k]) sections[k] = baseToken;
      });
    }
    return sections;
  }

  // ==========================================================================
  // 4. COMPACT PATH-BASED PENDING SYNC QUEUE (ELIMINATES QUOTAEXCEEDEDERROR)
  // ==========================================================================

  function createEmptyPendingState() {
    return {
      version: 2,
      seq: 0,
      patches: {},
      sections: {},
      updatedClassId: null,
      updatedClassIndex: null,
      fullSync: false,
      updatedAt: 0
    };
  }

  function loadPendingState() {
    try {
      const saved = localStorage.getItem(QUEUE_STORAGE_KEY);
      if (!saved) return createEmptyPendingState();
      const parsed = JSON.parse(saved);

      // Cleanly discard legacy v1 whole-DB blob entries that previously caused stale overwrites & QuotaExceededError
      if (Array.isArray(parsed)) {
        localStorage.removeItem(QUEUE_STORAGE_KEY);
        return createEmptyPendingState();
      }
      if (parsed && parsed.version === 2 && parsed.patches && typeof parsed.patches === "object") {
        return {
          version: 2,
          seq: Number(parsed.seq || 0),
          patches: parsed.patches || {},
          sections: (parsed.sections && typeof parsed.sections === "object") ? parsed.sections : {},
          updatedClassId: parsed.updatedClassId || null,
          updatedClassIndex: (typeof parsed.updatedClassIndex === "number") ? parsed.updatedClassIndex : null,
          fullSync: !!parsed.fullSync,
          updatedAt: Number(parsed.updatedAt || 0)
        };
      }
      localStorage.removeItem(QUEUE_STORAGE_KEY);
      return createEmptyPendingState();
    } catch (e) {
      console.warn('[FirebaseSync] Error reading pending state:', e);
      return createEmptyPendingState();
    }
  }

  function savePendingState(pendingState) {
    try {
      const hasPaths = Object.keys(pendingState.patches || {}).length > 0;
      if (!pendingState.fullSync && !hasPaths) {
        localStorage.removeItem(QUEUE_STORAGE_KEY);
      } else {
        localStorage.setItem(QUEUE_STORAGE_KEY, JSON.stringify(pendingState));
      }
    } catch (e) {
      console.error('[FirebaseSync] Error saving pending state:', e);
    }
  }

  function getPendingQueue() {
    const st = loadPendingState();
    if (!st.fullSync && Object.keys(st.patches).length === 0) return [];
    return [st];
  }

  function clearPendingQueue() {
    try {
      localStorage.removeItem(QUEUE_STORAGE_KEY);
    } catch (e) {
      console.error('[FirebaseSync] Error clearing pending queue:', e);
    }
  }

  function hasPendingSync() {
    const st = loadPendingState();
    return !!(st.fullSync || Object.keys(st.patches || {}).length > 0);
  }

  function getPendingPatchesMap() {
    const st = loadPendingState();
    const map = {};
    Object.keys(st.patches || {}).forEach(pathStr => {
      map[pathStr] = st.patches[pathStr].val;
    });
    return map;
  }

  function computeFallbackPatches(data, changedScope) {
    const patches = {};
    const sections = {};
    let updatedClassId = null;
    let updatedClassIndex = null;

    if (!data) return { patches, sections, updatedClassId, updatedClassIndex };

    // Determine explicit class index if scope identifies a class
    let targetClassId = null;
    let targetClassIndex = -1;
    let explicitSubPaths = null;

    if (typeof changedScope === "string" && !TOP_LEVEL_SECTIONS.includes(changedScope)) {
      targetClassId = changedScope;
    } else if (changedScope && typeof changedScope === "object") {
      if (changedScope.section && TOP_LEVEL_SECTIONS.includes(changedScope.section)) {
        const sec = changedScope.section;
        if (Array.isArray(changedScope.paths) && changedScope.paths.length > 0 && !ARRAY_TOP_LEVEL_SECTIONS.has(sec)) {
          changedScope.paths.forEach(p => {
            const fullPath = p.startsWith(sec + "/") ? p : (sec + "/" + p);
            const v = getValueAtPath(data, fullPath);
            patches[fullPath] = sanitizeForFirebase(v === undefined ? null : v);
          });
        } else {
          const v = data[sec];
          patches[sec] = sanitizeForFirebase(v === undefined ? null : v);
        }
        sections[sec] = true;
        return { patches, sections, updatedClassId: null, updatedClassIndex: null };
      }
      if (changedScope.classId) targetClassId = changedScope.classId;
      if (typeof changedScope.classIndex === "number") targetClassIndex = changedScope.classIndex;
      if (Array.isArray(changedScope.paths) && changedScope.paths.length > 0) {
        explicitSubPaths = changedScope.paths;
      }
    }

    if (targetClassIndex < 0 && targetClassId && Array.isArray(data.classes)) {
      targetClassIndex = data.classes.findIndex(c => c && (c.id === targetClassId || c.grade === targetClassId));
    }

    if (targetClassIndex >= 0 && Array.isArray(data.classes) && data.classes[targetClassIndex]) {
      const clsObj = data.classes[targetClassIndex];
      const isolatedRoute = ensureIsolatedClassSlot(data, clsObj);
      const basePrefix = isolatedRoute ? isolatedRoute.basePrefix : ("classes/" + targetClassIndex);
      const secKey = isolatedRoute ? isolatedRoute.secKey : ("c_" + targetClassIndex);
      updatedClassId = clsObj.id || targetClassId || null;
      updatedClassIndex = isolatedRoute ? null : targetClassIndex;
      sections[secKey] = true;

      const baseCls = isolatedRoute
        ? ((cloudBaseline && cloudBaseline.academicYearData && cloudBaseline.academicYearData[isolatedRoute.yearKey] && Array.isArray(cloudBaseline.academicYearData[isolatedRoute.yearKey].classes))
          ? cloudBaseline.academicYearData[isolatedRoute.yearKey].classes[isolatedRoute.slotIdx]
          : null)
        : ((cloudBaseline && Array.isArray(cloudBaseline.classes)) ? cloudBaseline.classes[targetClassIndex] : null);

      if (explicitSubPaths && (!isolatedRoute || baseCls)) {
        explicitSubPaths.forEach(sub => {
          const cleanSub = String(sub).replace(/^\/+/, "");
          if (!cleanSub) return;
          const fullPath = basePrefix + "/" + cleanSub;
          const curVal = getValueAtPath(data, fullPath);
          if (curVal === undefined) {
            const baseVal = cloudBaseline ? getValueAtPath(cloudBaseline, fullPath) : undefined;
            if (baseVal !== undefined) {
              patches[fullPath] = null;
            }
          } else {
            patches[fullPath] = sanitizeForFirebase(curVal);
          }
        });
      } else {
        // Diff class keys cleanly against cloudBaseline
        if (!baseCls) {
          patches[basePrefix] = sanitizeForFirebase(clsObj);
        } else {
          const allKeys = new Set([...Object.keys(clsObj), ...Object.keys(baseCls)]);
          allKeys.forEach(k => {
            if (!deepEqualJson(clsObj[k], baseCls[k])) {
              patches[basePrefix + "/" + k] = sanitizeForFirebase(clsObj[k] === undefined ? null : clsObj[k]);
            }
          });
          if (Object.keys(patches).length === 0) {
            patches[basePrefix] = sanitizeForFirebase(clsObj);
          }
        }
      }
      return { patches, sections, updatedClassId, updatedClassIndex };
    }

    // No explicit scope: diff top-level non-class sections + classes against cloudBaseline
    TOP_LEVEL_SECTIONS.forEach(sec => {
      if (!cloudBaseline || !deepEqualJson(data[sec], cloudBaseline[sec])) {
        if (data[sec] !== undefined) {
          patches[sec] = sanitizeForFirebase(data[sec]);
          sections[sec] = true;
        }
      }
    });

    if (Array.isArray(data.classes)) {
      data.classes.forEach((cls, idx) => {
        if (!cls || typeof cls !== "object") return;
        const isolatedRoute = ensureIsolatedClassSlot(data, cls);
        if (isolatedRoute) {
          const baseYrCls = (cloudBaseline && cloudBaseline.academicYearData && cloudBaseline.academicYearData[isolatedRoute.yearKey] && Array.isArray(cloudBaseline.academicYearData[isolatedRoute.yearKey].classes))
            ? cloudBaseline.academicYearData[isolatedRoute.yearKey].classes[isolatedRoute.slotIdx]
            : null;
          if (!baseYrCls) {
            patches[isolatedRoute.basePrefix] = sanitizeForFirebase(cls);
            sections[isolatedRoute.secKey] = true;
            updatedClassId = cls.id || null;
            return;
          }
          const allIsoKeys = new Set([...Object.keys(cls || {}), ...Object.keys(baseYrCls || {})]);
          let isoChanged = false;
          allIsoKeys.forEach(k => {
            if (!deepEqualJson(cls[k], baseYrCls[k])) {
              patches[isolatedRoute.basePrefix + "/" + k] = sanitizeForFirebase(cls[k] === undefined ? null : cls[k]);
              isoChanged = true;
            }
          });
          if (isoChanged) {
            sections[isolatedRoute.secKey] = true;
            updatedClassId = cls.id || null;
          }
          return;
        }

        const baseCls = (cloudBaseline && Array.isArray(cloudBaseline.classes)) ? cloudBaseline.classes[idx] : null;
        if (!baseCls) {
          patches["classes/" + idx] = sanitizeForFirebase(cls);
          sections["c_" + idx] = true;
          updatedClassId = cls.id || null;
          updatedClassIndex = idx;
          return;
        }
        const allKeys = new Set([...Object.keys(cls || {}), ...Object.keys(baseCls || {})]);
        let clsChanged = false;
        allKeys.forEach(k => {
          if (!deepEqualJson(cls[k], baseCls[k])) {
            patches["classes/" + idx + "/" + k] = sanitizeForFirebase(cls[k] === undefined ? null : cls[k]);
            clsChanged = true;
          }
        });
        if (clsChanged) {
          sections["c_" + idx] = true;
          updatedClassId = cls.id || null;
          updatedClassIndex = idx;
        }
      });
    }

    return { patches, sections, updatedClassId, updatedClassIndex };
  }

  function enqueuePendingUpdate(data, changedScope = null) {
    if (!data) return;
    try {
      const pending = loadPendingState();
      const now = Date.now();
      pending.updatedAt = now;

      if (changedScope === "__FULL_RESTORE__" || (changedScope && changedScope.fullSync === true)) {
        pending.seq += 1;
        pending.fullSync = true;
        pending.patches = {};
        TOP_LEVEL_SECTIONS.forEach(sec => {
          if (data[sec] !== undefined) pending.sections[sec] = 1;
        });
        if (Array.isArray(data.classes)) {
          data.classes.forEach((cls, idx) => {
            if (cls && isIsolatedAcademicYear(cls.academicYear)) {
              const yKey = getAcademicYearStorageKey(cls.academicYear);
              if (yKey) pending.sections["ay_" + yKey] = 1;
            } else {
              pending.sections["c_" + idx] = 1;
            }
          });
        }
        if (data.academicYearData && typeof data.academicYearData === "object") {
          Object.keys(data.academicYearData).forEach(yKey => {
            pending.sections["ay_" + yKey] = 1;
          });
        }
        savePendingState(pending);
      } else {
        const computed = computeFallbackPatches(data, changedScope);
        const patchKeys = Object.keys(computed.patches);

        if (patchKeys.length > 0) {
          patchKeys.forEach(p => {
            pending.seq += 1;
            const coveringAncestor = Object.keys(pending.patches).find(
              existingPath => existingPath !== p && p.startsWith(existingPath + "/")
            );
            if (coveringAncestor) {
              const freshAncestorVal = getValueAtPath(data, coveringAncestor);
              pending.patches[coveringAncestor] = {
                seq: pending.seq,
                val: sanitizeForFirebase(freshAncestorVal === undefined ? null : freshAncestorVal)
              };
            } else {
              Object.keys(pending.patches).forEach(existingPath => {
                if (existingPath !== p && existingPath.startsWith(p + "/")) {
                  delete pending.patches[existingPath];
                }
              });
              pending.patches[p] = {
                seq: pending.seq,
                val: computed.patches[p]
              };
            }
          });
          Object.keys(computed.sections).forEach(sk => {
            pending.sections[sk] = 1;
          });
          if (typeof computed.updatedClassIndex === "number" && computed.updatedClassIndex >= 0) {
            pending.updatedClassIndex = computed.updatedClassIndex;
            pending.updatedClassId = computed.updatedClassId;
          }
          savePendingState(pending);
        }
      }

      if (!navigator.onLine || !syncState.isConnected) {
        if (hasPendingSync()) {
          updateSyncStatusUI('pending_sync', 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)');
        }
      }
    } catch (e) {
      console.error('[FirebaseSync] Error enqueuing pending update:', e);
    }
  }

  // ==========================================================================
  // 5. CLOUD-FIRST MERGER (CLOUD ALWAYS WINS EXCEPT UNSYNCED LOCAL PATCHES)
  // ==========================================================================

  function applyPendingPatchesToDb(baseDb, patchesMap) {
    if (!baseDb) return baseDb;
    const out = deepClone(baseDb);
    if (patchesMap && typeof patchesMap === "object") {
      Object.keys(patchesMap).forEach(pathStr => {
        setValueAtPath(out, pathStr, patchesMap[pathStr]);
      });
    }
    return out;
  }

  function mergeSchoolDatabases(localDb, cloudDb, pendingPatchesOverride = null) {
    if (!cloudDb) return localDb || window.INITIAL_SCHOOL_DATA;

    const pendingMap = pendingPatchesOverride || getPendingPatchesMap();
    const merged = applyPendingPatchesToDb(cloudDb, pendingMap);

    return (typeof window.normalizeSchoolDatabase === 'function')
      ? window.normalizeSchoolDatabase(merged)
      : merged;
  }

  // ==========================================================================
  // 6. FLUSH PENDING PATCHES ATOMICALLY TO FIREBASE (NON-DESTRUCTIVE .update)
  // ==========================================================================

  async function flushPendingQueue() {
    if (syncState.isFlushing) return;
    if (!hasPendingSync()) return;

    if (!navigator.onLine) {
      updateSyncStatusUI('pending_sync', 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)');
      return;
    }

    if (!syncState.initialized || !schoolDbRef) {
      const ok = initFirebase();
      if (!ok || !schoolDbRef) return;
    }

    const snapState = loadPendingState();
    const patchEntries = Object.entries(snapState.patches || {});
    if (!snapState.fullSync && patchEntries.length === 0) return;

    syncState.isFlushing = true;
    updateSyncStatusUI('saving', 'កំពុងរក្សាទុក...');

    try {
      const nowIso = new Date().toISOString();
      const writeId = "w_" + Date.now() + "_" + Math.random().toString(36).substring(2, 8);
      sessionWriteIds.add(writeId);
      if (sessionWriteIds.size > 40) {
        const firstId = sessionWriteIds.values().next().value;
        sessionWriteIds.delete(firstId);
      }

      if (snapState.fullSync) {
        const currentDb = (typeof syncState.getLocalDataCb === 'function' ? syncState.getLocalDataCb() : null)
          || (window.state && window.state.db);
        if (!currentDb) {
          clearPendingQueue();
          return;
        }
        const rootDb = buildCloudRootPayloadData(currentDb);
        const sectionsObj = {};
        TOP_LEVEL_SECTIONS.forEach(sec => {
          if (rootDb[sec] !== undefined) sectionsObj[sec] = writeId;
        });
        if (Array.isArray(rootDb.classes)) {
          rootDb.classes.forEach((_, idx) => { sectionsObj["c_" + idx] = writeId; });
        }
        if (rootDb.academicYearData && typeof rootDb.academicYearData === "object") {
          Object.keys(rootDb.academicYearData).forEach(yKey => {
            sectionsObj["ay_" + yKey] = writeId;
          });
        }
        const payload = Object.assign({}, sanitizeForFirebase(rootDb), {
          _syncMeta: {
            lastUpdatedAt: nowIso,
            serverTime: firebase.database.ServerValue.TIMESTAMP,
            lastWriteId: writeId,
            clientApp: "banloung-school-app",
            schoolName: "សាលាបឋមសិក្សា បាន្លួង",
            sections: sectionsObj
          }
        });
        await schoolDbRef.set(payload);

        setCloudBaseline(rootDb);
        saveLastAppliedMeta({
          lastUpdatedAt: nowIso,
          serverTime: Date.now(),
          lastWriteId: writeId,
          sections: sectionsObj
        });
        clearPendingQueue();
      } else {
        const rawUpdates = {};
        const sentSeqs = {};
        patchEntries.forEach(([pathStr, entry]) => {
          rawUpdates[pathStr] = sanitizeForFirebase(entry.val);
          sentSeqs[pathStr] = entry.seq;
        });

        const updates = pruneOverlappingPaths(rawUpdates);

        // Include per-section revision tokens atomically
        const writtenSections = new Set(Object.keys(snapState.sections || {}));
        Object.keys(updates).forEach(p => {
          const sk = pathToSectionKey(p);
          if (sk) writtenSections.add(sk);
        });

        writtenSections.forEach(sk => {
          updates["_syncMeta/sections/" + sk] = writeId;
        });

        updates["_syncMeta/lastUpdatedAt"] = nowIso;
        updates["_syncMeta/serverTime"] = firebase.database.ServerValue.TIMESTAMP;
        updates["_syncMeta/lastWriteId"] = writeId;
        updates["_syncMeta/clientApp"] = "banloung-school-app";
        updates["_syncMeta/schoolName"] = "សាលាបឋមសិក្សា បាន្លួង";

        if (typeof snapState.updatedClassIndex === "number" && snapState.updatedClassIndex >= 0) {
          updates["_syncMeta/updatedClassIndex"] = snapState.updatedClassIndex;
          updates["_syncMeta/updatedClassId"] = snapState.updatedClassId || null;
        } else {
          updates["_syncMeta/updatedClassIndex"] = null;
          updates["_syncMeta/updatedClassId"] = null;
        }

        await schoolDbRef.update(updates);

        // Update cloudBaseline cleanly with committed paths
        if (cloudBaseline) {
          Object.keys(updates).forEach(p => {
            if (!p.startsWith("_syncMeta")) {
              setValueAtPath(cloudBaseline, p, updates[p]);
            }
          });
        } else if (window.state && window.state.db) {
          setCloudBaseline(window.state.db);
        }

        // Update lastAppliedMeta sections for paths we just committed
        const prevMeta = getLastAppliedMeta();
        const nextSections = Object.assign({}, prevMeta.sections || {});
        writtenSections.forEach(sk => { nextSections[sk] = writeId; });
        saveLastAppliedMeta({
          lastUpdatedAt: nowIso,
          serverTime: Date.now(),
          lastWriteId: writeId,
          sections: nextSections
        });

        // Prune ONLY patches whose seq <= sentSeqs (preserve concurrent edits made during flight!)
        const latestPending = loadPendingState();
        Object.keys(sentSeqs).forEach(p => {
          const curEntry = latestPending.patches[p];
          if (curEntry && curEntry.seq <= sentSeqs[p]) {
            delete latestPending.patches[p];
          }
        });
        if (Object.keys(latestPending.patches).length === 0) {
          latestPending.sections = {};
          latestPending.updatedClassId = null;
          latestPending.updatedClassIndex = null;
        }
        savePendingState(latestPending);
      }

      syncState.rulesRequired = false;
      syncState.isVerifiedOnline = true;
      syncState.lastSyncTime = new Date();

      if (hasPendingSync()) {
        // More local edits occurred while flushing -> flush again
        syncState.isFlushing = false;
        setTimeout(() => { flushPendingQueue(); }, 50);
        return;
      }

      updateSyncStatusUI('synced', 'Cloud: បានរក្សាទុក (Synced)');
      setTimeout(() => {
        if (!syncState.isSyncing && !syncState.isFlushing && !hasPendingSync()) {
          updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (Synced)');
        }
      }, 2000);
    } catch (err) {
      console.warn('[FirebaseSync] Error flushing to Cloud, keeping pending queue safely:', err);
      if (err && (err.code === 'PERMISSION_DENIED' || (err.message && err.message.includes('permission_denied')))) {
        syncState.rulesRequired = true;
        updateSyncStatusUI('rules_required', 'Cloud: រង់ចាំបើក Rules');
      } else {
        updateSyncStatusUI('pending_sync', 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)');
      }
    } finally {
      syncState.isFlushing = false;
    }
  }

  // ==========================================================================
  // 7. INITIALIZE FIREBASE APP & REALTIME DATABASE
  // ==========================================================================

  function initFirebase() {
    if (typeof firebase === 'undefined') {
      console.warn('[FirebaseSync] Firebase SDK is not loaded. Working in local offline mode.');
      updateSyncStatusUI(hasPendingSync() ? 'pending_sync' : 'offline',
        hasPendingSync() ? 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)' : 'ប្រើប្រាស់ក្នុងម៉ាស៊ីន (Offline)');
      return false;
    }

    try {
      if (!firebase.apps.length) {
        firebase.initializeApp(firebaseConfig);
      }
      rtdb = firebase.database();
      schoolDbRef = rtdb.ref('banloung_school_db');
      syncState.initialized = true;

      const connectedRef = rtdb.ref('.info/connected');
      if (connectedValueCb) connectedRef.off('value', connectedValueCb);
      connectedValueCb = (snap) => {
        syncState.isConnected = !!snap.val();
        if (syncState.isConnected) {
          syncState.isVerifiedOnline = true;
          if (syncState.rulesRequired) {
            updateSyncStatusUI('rules_required', 'Cloud: រង់ចាំបើក Rules');
          } else if (hasPendingSync()) {
            flushPendingQueue();
          } else if (!syncState.isSyncing && !syncState.isFlushing) {
            updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (Online)');
          }
        } else {
          if (hasPendingSync()) {
            updateSyncStatusUI('pending_sync', 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)');
          } else {
            updateSyncStatusUI('offline', 'ប្រើប្រាស់ក្នុងម៉ាស៊ីន (Offline)');
          }
        }
      };
      connectedRef.on('value', connectedValueCb);

      return true;
    } catch (err) {
      console.error('[FirebaseSync] Error initializing Firebase:', err);
      updateSyncStatusUI(hasPendingSync() ? 'pending_sync' : 'offline',
        hasPendingSync() ? 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)' : 'Offline (Firebase Error)');
      return false;
    }
  }

  window.addEventListener('online', () => {
    if (hasPendingSync()) {
      flushPendingQueue();
    } else if (syncState.initialized) {
      checkForCloudUpdates(true);
    }
  });

  window.addEventListener('offline', () => {
    updateSyncStatusUI(hasPendingSync() ? 'pending_sync' : 'offline',
      hasPendingSync() ? 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)' : 'ប្រើប្រាស់ក្នុងម៉ាស៊ីន (Offline)');
  });

  // Flush any debounced local edits immediately before closing/leaving tab
  function flushImmediatelyOnExit() {
    if (syncState.saveDebounceTimer) {
      clearTimeout(syncState.saveDebounceTimer);
      syncState.saveDebounceTimer = null;
    }
    if (hasPendingSync() && navigator.onLine && schoolDbRef && !syncState.isFlushing) {
      flushPendingQueue();
    }
  }
  window.addEventListener('pagehide', flushImmediatelyOnExit);
  window.addEventListener('beforeunload', flushImmediatelyOnExit);

  // Check lightweight _syncMeta (~400 bytes) when user returns to tab after >= 15s
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      if (syncState.initialized && navigator.onLine) {
        if (hasPendingSync()) {
          flushPendingQueue();
        } else {
          checkForCloudUpdates(false);
        }
      }
    }
  });

  // Render safely when user finishes typing in any input or contenteditable field
  document.addEventListener('focusout', () => {
    if (syncState.pendingRenderAfterBlur) {
      setTimeout(() => {
        const activeEl = document.activeElement;
        const stillTyping = activeEl && (activeEl.tagName === "INPUT" || activeEl.tagName === "TEXTAREA" || activeEl.tagName === "SELECT" || activeEl.isContentEditable);
        if (!stillTyping && syncState.pendingRenderAfterBlur) {
          syncState.pendingRenderAfterBlur = false;
          if (typeof window.renderApp === 'function') {
            window.renderApp();
          }
        }
      }, 60);
    }
  });

  // ==========================================================================
  // 8. STATUS BADGE & TOAST UI
  // ==========================================================================

  function updateSyncStatusUI(status, labelText) {
    const badge = document.getElementById('cloudSyncBadge');
    const label = document.getElementById('cloudSyncText');
    const icon = document.getElementById('cloudSyncIcon');
    if (!badge || !label || !icon) return;

    badge.className = 'cloud-sync-badge ' + status;
    label.textContent = labelText || '';

    if (status === 'synced') {
      icon.className = 'fa-solid fa-cloud-check text-success';
      badge.title = 'បានតភ្ជាប់ទៅកាន់ Firebase Cloud Database (ទិន្នន័យត្រូវបានសមកាលកម្មរួចរាល់)';
    } else if (status === 'saving') {
      icon.className = 'fa-solid fa-cloud-arrow-up fa-fade text-warning';
      badge.title = 'កំពុងរក្សាទុកទិន្នន័យទៅកាន់ Firebase Cloud Database...';
    } else if (status === 'loading') {
      icon.className = 'fa-solid fa-cloud-arrow-down fa-bounce text-primary';
      badge.title = 'កំពុងទាញយកទិន្នន័យពី Firebase Cloud Database...';
    } else if (status === 'rules_required') {
      icon.className = 'fa-solid fa-triangle-exclamation text-warning';
      badge.title = 'Firebase Realtime Database ត្រូវការបើក Security Rules ក្នុង Firebase Console';
    } else if (status === 'pending_sync') {
      icon.className = 'fa-solid fa-cloud-arrow-up text-warning';
      badge.title = 'ទិន្នន័យត្រូវបានរក្សាទុកក្នុង Local Cache រួចរាល់។ កំពុងរង់ចាំ Sync ទៅ Cloud';
    } else {
      icon.className = 'fa-solid fa-cloud-slash text-secondary';
      badge.title = 'ដំណើរការក្នុងម៉ាស៊ីន Local Cache (Offline Mode)';
    }
  }

  function showSyncToast(message, type = 'info') {
    if (typeof Swal !== 'undefined') {
      const Toast = Swal.mixin({
        toast: true,
        position: 'top-end',
        showConfirmButton: false,
        timer: 2500,
        timerProgressBar: true
      });
      Toast.fire({
        icon: type === 'error' ? 'error' : type === 'warning' ? 'warning' : 'success',
        title: message
      });
      return;
    }

    let toastContainer = document.getElementById('schoolSyncToastContainer');
    if (!toastContainer) {
      toastContainer = document.createElement('div');
      toastContainer.id = 'schoolSyncToastContainer';
      toastContainer.style.cssText = 'position:fixed;bottom:20px;right:20px;z-index:999999;display:flex;flex-direction:column;gap:10px;pointer-events:none;';
      document.body.appendChild(toastContainer);
    }

    const toast = document.createElement('div');
    const bgColor = type === 'error' ? '#ef4444' : type === 'warning' ? '#f59e0b' : '#10b981';
    toast.style.cssText = `background:${bgColor};color:#fff;padding:10px 18px;border-radius:8px;font-size:13px;font-family:'Kantumruy Pro',sans-serif;box-shadow:0 4px 15px rgba(0,0,0,0.15);pointer-events:auto;transition:all 0.3s ease;`;
    toast.innerHTML = `<i class="fa-solid fa-cloud"></i> ${message}`;
    toastContainer.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(10px)';
      setTimeout(() => toast.remove(), 300);
    }, 2500);
  }

  function refreshAppUISafely() {
    if (window.state && window.state.db) {
      syncCustomPasswordsSideEffects(window.state.db);
    }
    if (window.authSystem && typeof window.authSystem.syncTeachers === "function") {
      try { window.authSystem.syncTeachers(); } catch (e) {}
    }

    const activeEl = document.activeElement;
    const isTyping = activeEl && (
      activeEl.tagName === "INPUT" ||
      activeEl.tagName === "TEXTAREA" ||
      activeEl.tagName === "SELECT" ||
      activeEl.isContentEditable
    );
    if (isTyping) {
      syncState.pendingRenderAfterBlur = true;
      return;
    }
    if (typeof window.renderApp === 'function') {
      window.renderApp();
    }
  }

  // ==========================================================================
  // 9. CLOUD DOWNLOADERS (INCREMENTAL PER-SECTION + CLOUD-WINS FULL FETCH)
  // ==========================================================================

  async function fetchFullFromCloud(isInitial = false) {
    if (!schoolDbRef || syncState.isSyncing) return;
    syncState.isSyncing = true;
    updateSyncStatusUI('loading', 'កំពុងទាញទិន្នន័យ...');

    try {
      if (hasPendingSync()) {
        await flushPendingQueue();
      }

      const snapshot = await schoolDbRef.once('value');
      syncState.rulesRequired = false;
      syncState.isVerifiedOnline = true;

      const rawCloudData = snapshot.val();
      const cloudData = (typeof window.normalizeSchoolDatabase === 'function')
        ? window.normalizeSchoolDatabase(rawCloudData)
        : rawCloudData;

      const totalCloudStudents = (cloudData && cloudData.classes && Array.isArray(cloudData.classes))
        ? cloudData.classes.reduce((sum, c) => sum + (c.students ? c.students.length : 0), 0)
        : 0;

      // Case 1: Empty Cloud DB -> Safe initial seed
      if (!snapshot.exists() || !cloudData || !cloudData.classes || totalCloudStudents === 0) {
        console.log('[FirebaseSync] Cloud Database is empty. Seeding initial data...');
        const initialToSeed = (typeof syncState.getLocalDataCb === 'function' ? syncState.getLocalDataCb() : null)
          || window.INITIAL_SCHOOL_DATA;

        if (initialToSeed && initialToSeed.classes && initialToSeed.classes.length > 0) {
          await importLocalDatabaseToCloud(true, initialToSeed);
          setCloudBaseline(initialToSeed);
          updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (Synced)');
          showSyncToast('បាននាំចូលទិន្នន័យដើមទៅកាន់ Cloud ដោយជោគជ័យ!', 'success');
          if (typeof syncState.onInitialDataCb === 'function') {
            syncState.onInitialDataCb(initialToSeed);
          }
        } else {
          updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (ទទេ)');
        }
        return;
      }

      // Case 2: Cloud has valid school data -> Cloud ALWAYS wins over stale local cache;
      // only un-flushed local patches (if any remain) are re-applied on top.
      const pendingMap = getPendingPatchesMap();
      const merged = applyPendingPatchesToDb(cloudData, pendingMap);
      const finalDb = (typeof window.normalizeSchoolDatabase === 'function')
        ? window.normalizeSchoolDatabase(merged)
        : merged;

      setCloudBaseline(cloudData);
      const cloudMeta = (rawCloudData && rawCloudData._syncMeta) || {};
      saveLastAppliedMeta({
        lastUpdatedAt: cloudMeta.lastUpdatedAt || new Date().toISOString(),
        serverTime: cloudMeta.serverTime || Date.now(),
        lastWriteId: cloudMeta.lastWriteId || null,
        sections: buildSectionsSnapshotFromCloudMeta(cloudMeta, cloudData)
      });

      if (window.state) {
        window.state.db = finalDb;
      }
      persistLocalCacheDb(finalDb);

      syncState.lastSyncTime = new Date();
      updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (Synced)');

      if (isInitial && typeof syncState.onInitialDataCb === 'function') {
        syncState.onInitialDataCb(finalDb);
      } else {
        refreshAppUISafely();
      }
    } catch (err) {
      console.warn('[FirebaseSync] fetchFullFromCloud error:', err);
      if (err && (err.code === 'PERMISSION_DENIED' || (err.message && err.message.includes('permission_denied')))) {
        syncState.rulesRequired = true;
        updateSyncStatusUI('rules_required', 'Cloud: រង់ចាំបើក Rules');
      } else {
        updateSyncStatusUI(hasPendingSync() ? 'pending_sync' : 'offline',
          hasPendingSync() ? 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)' : 'ប្រើប្រាស់ក្នុងម៉ាស៊ីន (Offline)');
      }
    } finally {
      syncState.isSyncing = false;
    }
  }

  async function fetchChangedSectionsFromCloud(sectionKeys, cloudMeta) {
    if (!schoolDbRef || !Array.isArray(sectionKeys) || sectionKeys.length === 0) return;

    // If many sections changed at once, one full fetch is cheaper and faster than 10+ parallel requests
    if (sectionKeys.length >= 8) {
      await fetchFullFromCloud(false);
      return;
    }

    syncState.isSyncing = true;
    updateSyncStatusUI('loading', 'កំពុងទាញបច្ចុប្បន្នភាព...');

    try {
      const results = await Promise.all(sectionKeys.map(async secKey => {
        const dbPath = sectionKeyToPath(secKey);
        if (!dbPath) return { secKey, exists: false, val: null };
        const snap = await schoolDbRef.child(dbPath).once('value');
        return { secKey, exists: snap.exists(), val: snap.val() };
      }));

      syncState.rulesRequired = false;
      syncState.isVerifiedOnline = true;

      if (!window.state || !window.state.db) {
        await fetchFullFromCloud(false);
        return;
      }

      const pendingMap = getPendingPatchesMap();
      const targetDb = window.state.db;
      if (!cloudBaseline) setCloudBaseline(targetDb);

      results.forEach(({ secKey, exists, val }) => {
        if (secKey.startsWith("c_")) {
          const idx = parseInt(secKey.substring(2), 10);
          if (!isNaN(idx) && exists && val) {
            const normalizedCls = normalizeSingleClassObject(val);
            cloudBaseline.classes = cloudBaseline.classes || [];
            cloudBaseline.classes[idx] = deepClone(normalizedCls);

            targetDb.classes = targetDb.classes || [];
            targetDb.classes[idx] = normalizedCls;
          }
        } else if (secKey.startsWith("ay_")) {
          const yKey = secKey.substring(3);
          if (/^\d{4}-\d{4}$/.test(yKey)) {
            const normYearObj = (exists && val && typeof val === "object")
              ? {
                  classes: normalizeArrayLike(val.classes).map(normalizeSingleClassObject),
                  updatedAt: val.updatedAt || null
                }
              : { classes: [] };
            cloudBaseline.academicYearData = cloudBaseline.academicYearData || {};
            cloudBaseline.academicYearData[yKey] = deepClone(normYearObj);
            targetDb.academicYearData = targetDb.academicYearData || {};
            targetDb.academicYearData[yKey] = normYearObj;
            if (typeof window.normalizeSchoolDatabase !== "function") {
              targetDb.classes = (Array.isArray(targetDb.classes) ? targetDb.classes : []).filter(
                c => !(c && getAcademicYearStorageKey(c.academicYear) === yKey)
              );
              normYearObj.classes.forEach(c => {
                if (c) targetDb.classes.push(c);
              });
            }
          }
        } else if (TOP_LEVEL_SECTIONS.includes(secKey)) {
          let normVal = val;
          if (ARRAY_TOP_LEVEL_SECTIONS.has(secKey)) {
            normVal = normalizeArrayLike(val);
          } else if (!val || typeof val !== "object") {
            normVal = {};
          }
          cloudBaseline[secKey] = deepClone(normVal);
          targetDb[secKey] = normVal;
        }
      });

      // Re-apply ONLY unsynced local patches for those paths (if any) on top of updated targetDb
      Object.keys(pendingMap).forEach(pathStr => {
        setValueAtPath(targetDb, pathStr, pendingMap[pathStr]);
      });

      if (typeof window.normalizeSchoolDatabase === 'function') {
        window.state.db = window.normalizeSchoolDatabase(targetDb);
      }

      window.state.db._syncMeta = deepClone(cloudMeta);
      persistLocalCacheDb(window.state.db);

      const prevMeta = getLastAppliedMeta();
      const mergedSections = Object.assign({}, prevMeta.sections || {});
      sectionKeys.forEach(secKey => {
        mergedSections[secKey] = (cloudMeta.sections && cloudMeta.sections[secKey])
          ? cloudMeta.sections[secKey]
          : (cloudMeta.lastUpdatedAt || ("sync_" + Date.now()));
      });
      if (cloudMeta.sections) {
        Object.keys(cloudMeta.sections).forEach(k => {
          if (cloudMeta.sections[k]) mergedSections[k] = cloudMeta.sections[k];
        });
      }

      saveLastAppliedMeta({
        lastUpdatedAt: cloudMeta.lastUpdatedAt || prevMeta.lastUpdatedAt,
        serverTime: cloudMeta.serverTime || prevMeta.serverTime || Date.now(),
        lastWriteId: cloudMeta.lastWriteId || prevMeta.lastWriteId,
        sections: mergedSections
      });

      syncState.lastSyncTime = new Date();
      updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (Synced)');
      refreshAppUISafely();
      console.log('[FirebaseSync] Incrementally synced sections from Cloud:', sectionKeys.join(', '));
    } catch (err) {
      console.warn('[FirebaseSync] fetchChangedSectionsFromCloud error:', err);
    } finally {
      syncState.isSyncing = false;
    }
  }

  async function _syncFromCloudMetaInternal(cloudMeta) {
    if (!cloudMeta) return false;
    const prevMeta = getLastAppliedMeta();

    // Ignore echoes of our own confirmed writes ONLY when section tokens also match
    const cloudSections = (cloudMeta.sections && typeof cloudMeta.sections === "object") ? cloudMeta.sections : null;
    const prevSections = prevMeta.sections;

    // Compare sections map carefully
    if (cloudSections && prevSections) {
      const changedKeys = [];
      Object.keys(cloudSections).forEach(secKey => {
        if (cloudSections[secKey] && cloudSections[secKey] !== prevSections[secKey]) {
          changedKeys.push(secKey);
        }
      });

      if (changedKeys.length > 0) {
        await fetchChangedSectionsFromCloud(changedKeys, cloudMeta);
        return true;
      }

      // What if Telegram Bot patched _syncMeta/lastUpdatedAt + updatedClassIndex without changing _syncMeta/sections?
      if (
        cloudMeta.lastUpdatedAt &&
        cloudMeta.lastUpdatedAt !== prevMeta.lastUpdatedAt &&
        !(cloudMeta.lastWriteId && sessionWriteIds.has(cloudMeta.lastWriteId))
      ) {
        if (typeof cloudMeta.updatedClassIndex === "number" && cloudMeta.updatedClassIndex >= 0) {
          await fetchChangedSectionsFromCloud(["c_" + cloudMeta.updatedClassIndex], cloudMeta);
          return true;
        }
        await fetchFullFromCloud(false);
        return true;
      }

      return false;
    }

    // First-time baseline migration OR Telegram Bot replaced _syncMeta object without `sections`
    if (
      prevSections &&
      !cloudSections &&
      cloudMeta.clientApp === "banloung-telegram-bot" &&
      typeof cloudMeta.updatedClassIndex === "number" &&
      cloudMeta.updatedClassIndex >= 0
    ) {
      if (cloudMeta.lastUpdatedAt !== prevMeta.lastUpdatedAt) {
        await fetchChangedSectionsFromCloud(["c_" + cloudMeta.updatedClassIndex], cloudMeta);
        return true;
      }
      return false;
    }

    // Unknown state diff (first run after deploy or non-section Cloud edit) -> one full sync cleanly
    if (!prevMeta.lastUpdatedAt || cloudMeta.lastUpdatedAt !== prevMeta.lastUpdatedAt || !prevSections) {
      await fetchFullFromCloud(false);
      return true;
    }

    return false;
  }

  async function syncFromCloudMeta(cloudMeta) {
    if (!cloudMeta) return false;
    queuedCloudMeta = cloudMeta;
    if (processingCloudMeta) {
      while (processingCloudMeta) {
        await new Promise(res => setTimeout(res, 15));
      }
      return lastCloudMetaProcessed;
    }
    processingCloudMeta = true;
    let didSync = false;
    try {
      while (queuedCloudMeta) {
        const nextMeta = queuedCloudMeta;
        queuedCloudMeta = null;
        const res = await _syncFromCloudMetaInternal(nextMeta);
        if (res) didSync = true;
      }
    } finally {
      lastCloudMetaProcessed = didSync;
      processingCloudMeta = false;
    }
    return didSync;
  }

  async function checkForCloudUpdates(forceCheck = false) {
    if (!schoolDbRef || !navigator.onLine) return false;
    const now = Date.now();
    if (!forceCheck && now - syncState.lastMetaCheckMs < 15000) return false;
    syncState.lastMetaCheckMs = now;

    try {
      const metaSnap = await schoolDbRef.child('_syncMeta').once('value');
      syncState.rulesRequired = false;
      syncState.isVerifiedOnline = true;
      const cloudMeta = metaSnap.val();
      if (!cloudMeta) {
        await fetchFullFromCloud(false);
        return true;
      }
      return await syncFromCloudMeta(cloudMeta);
    } catch (err) {
      console.warn('[FirebaseSync] checkForCloudUpdates error:', err);
      return false;
    }
  }

  async function initSync(options) {
    options = options || {};
    syncState.onInitialDataCb = options.onInitialData || null;
    syncState.onRemoteUpdateCb = options.onRemoteUpdate || null;
    syncState.getLocalDataCb = options.getLocalData || null;

    if (hasPendingSync()) {
      updateSyncStatusUI('pending_sync', 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)');
    }

    if (!initFirebase()) return;

    const localData = (typeof syncState.getLocalDataCb === 'function')
      ? syncState.getLocalDataCb()
      : (window.state && window.state.db);

    if (localData && !cloudBaseline) {
      setCloudBaseline(localData);
    }

    const hasLocalStudents = (localData && Array.isArray(localData.classes))
      ? localData.classes.reduce((sum, c) => sum + (c.students ? c.students.length : 0), 0) > 0
      : false;

    if (hasLocalStudents) {
      updateSyncStatusUI('synced', 'Cloud: កំពុងផ្ទៀងផ្ទាត់...');

      // 1. Flush any unsynced local path edits first so they are never lost
      if (hasPendingSync()) {
        await flushPendingQueue();
      }

      // 2. Check lightweight _syncMeta (~400 bytes) against per-section sync state
      try {
        syncState.lastMetaCheckMs = Date.now();
        const metaSnap = await schoolDbRef.child('_syncMeta').once('value');
        syncState.rulesRequired = false;
        syncState.isVerifiedOnline = true;

        const cloudMeta = metaSnap.val();
        if (!cloudMeta) {
          await fetchFullFromCloud(true);
        } else {
          const syncedSomething = await syncFromCloudMeta(cloudMeta);
          if (!syncedSomething) {
            console.log('[FirebaseSync] Local cache matches Cloud sections 100%. Zero extra download required.');
            syncState.lastSyncTime = new Date();
            updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (Synced)');
          }
        }
      } catch (err) {
        console.warn('[FirebaseSync] Startup _syncMeta check warning:', err);
        if (err && (err.code === 'PERMISSION_DENIED' || (err.message && err.message.includes('permission_denied')))) {
          syncState.rulesRequired = true;
          updateSyncStatusUI('rules_required', 'Cloud: រង់ចាំបើក Rules');
        } else {
          updateSyncStatusUI(hasPendingSync() ? 'pending_sync' : 'offline',
            hasPendingSync() ? 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)' : 'ប្រើប្រាស់ក្នុងម៉ាស៊ីន (Offline)');
        }
      }

      attachMetaListener();
    } else {
      console.log('[FirebaseSync] First time launch (no local cache). Fetching Cloud database...');
      updateSyncStatusUI('loading', 'កំពុងទាញទិន្នន័យ...');
      await fetchFullFromCloud(true);
      attachMetaListener();
    }
  }

  // ==========================================================================
  // 10. REALTIME METADATA LISTENER (LISTENS ONLY TO _syncMeta, ~400 BYTES)
  // ==========================================================================

  function attachMetaListener() {
    if (!schoolDbRef) return;
    const metaRef = schoolDbRef.child('_syncMeta');
    if (metaValueCb) {
      metaRef.off('value', metaValueCb);
    }

    metaValueCb = async (snap) => {
      const cloudMeta = snap.val();
      if (!cloudMeta || !cloudMeta.lastUpdatedAt) return;

      syncState.rulesRequired = false;
      syncState.isVerifiedOnline = true;

      if (cloudMeta.lastWriteId && sessionWriteIds.has(cloudMeta.lastWriteId)) {
        // Check if any OTHER section differs beyond our own write before skipping
        const prevMeta = getLastAppliedMeta();
        const cloudSections = cloudMeta.sections || {};
        const prevSections = prevMeta.sections || {};
        const hasOtherChanges = Object.keys(cloudSections).some(
          k => cloudSections[k] && cloudSections[k] !== prevSections[k] && cloudSections[k] !== cloudMeta.lastWriteId
        );
        if (!hasOtherChanges) {
          return;
        }
      }

      await syncFromCloudMeta(cloudMeta);
    };

    metaRef.on('value', metaValueCb, (err) => {
      console.warn('[FirebaseSync] Meta listener error:', err);
      if (err && err.code === 'PERMISSION_DENIED') {
        syncState.rulesRequired = true;
        updateSyncStatusUI('rules_required', 'Cloud: រង់ចាំបើក Rules');
      }
    });
  }

  function attachRealtimeListener() {
    attachMetaListener();
  }

  // ==========================================================================
  // 11. SAVE APPLICATION STATE TO CLOUD (EXACT SECTION / LEAF UPDATES)
  // ==========================================================================

  function saveToCloud(data, immediate = false, changedScope = null) {
    if (!data) return;

    enqueuePendingUpdate(data, changedScope);

    if (!navigator.onLine || !syncState.initialized || !schoolDbRef) {
      updateSyncStatusUI('pending_sync', 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)');
      return;
    }

    if (syncState.saveDebounceTimer) {
      clearTimeout(syncState.saveDebounceTimer);
      syncState.saveDebounceTimer = null;
    }

    updateSyncStatusUI('saving', 'កំពុងរក្សាទុក...');

    if (immediate) {
      flushPendingQueue();
    } else {
      syncState.saveDebounceTimer = setTimeout(() => {
        syncState.saveDebounceTimer = null;
        flushPendingQueue();
      }, 280);
    }
  }

  // ==========================================================================
  // 12. SAFE INITIAL IMPORT & MANUAL REFRESH
  // ==========================================================================

  async function importLocalDatabaseToCloud(force = false, dataToUse = null) {
    if (!syncState.initialized || !schoolDbRef) {
      throw new Error('Firebase Database is not initialized');
    }

    updateSyncStatusUI('loading', 'កំពុងនាំចូលទិន្នន័យ...');

    if (!force) {
      const snap = await schoolDbRef.child('classes/0').once('value');
      if (snap.exists() && snap.val()) {
        updateSyncStatusUI('synced', 'Cloud: មានទិន្នន័យស្រាប់');
        return false;
      }
    }

    const data = dataToUse
      || (typeof syncState.getLocalDataCb === 'function' ? syncState.getLocalDataCb() : null)
      || window.INITIAL_SCHOOL_DATA;
    if (!data) {
      throw new Error('No local data available to import');
    }

    const writeId = "w_" + Date.now() + "_" + Math.random().toString(36).substring(2, 8);
    sessionWriteIds.add(writeId);
    const nowIso = new Date().toISOString();
    const rootData = buildCloudRootPayloadData(data);
    const sectionsObj = {};
    TOP_LEVEL_SECTIONS.forEach(sec => {
      if (rootData[sec] !== undefined) sectionsObj[sec] = writeId;
    });
    if (Array.isArray(rootData.classes)) {
      rootData.classes.forEach((_, idx) => { sectionsObj["c_" + idx] = writeId; });
    }
    if (rootData.academicYearData && typeof rootData.academicYearData === "object") {
      Object.keys(rootData.academicYearData).forEach(yKey => {
        sectionsObj["ay_" + yKey] = writeId;
      });
    }

    const payload = Object.assign({}, sanitizeForFirebase(rootData), {
      _syncMeta: {
        lastUpdatedAt: nowIso,
        importedAt: nowIso,
        serverTime: firebase.database.ServerValue.TIMESTAMP,
        lastWriteId: writeId,
        clientApp: "banloung-school-app",
        schoolName: "សាលាបឋមសិក្សា បាន្លួង",
        sections: sectionsObj
      }
    });

    await schoolDbRef.set(payload);
    clearPendingQueue();
    setCloudBaseline(rootData);
    saveLastAppliedMeta({
      lastUpdatedAt: nowIso,
      serverTime: Date.now(),
      lastWriteId: writeId,
      sections: sectionsObj
    });
    syncState.lastSyncTime = new Date();
    updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (Synced)');
    return true;
  }

  async function refreshFromCloud(manualTrigger = true) {
    const refreshBtn = document.getElementById('btnManualCloudRefresh');
    const refreshIcon = document.getElementById('cloudRefreshIcon');

    if (refreshIcon) refreshIcon.classList.add('fa-spin');
    if (refreshBtn) refreshBtn.classList.add('is-refreshing');

    if (!navigator.onLine) {
      if (refreshIcon) refreshIcon.classList.remove('fa-spin');
      if (refreshBtn) refreshBtn.classList.remove('is-refreshing');
      showSyncToast('មិនអាចទាញទិន្នន័យបានទេ ដោយសារគ្មានអ៊ីនធឺណិត (Offline)', 'warning');
      return;
    }

    if (!syncState.initialized || !schoolDbRef) {
      initFirebase();
    }
    if (!schoolDbRef) {
      if (refreshIcon) refreshIcon.classList.remove('fa-spin');
      if (refreshBtn) refreshBtn.classList.remove('is-refreshing');
      showSyncToast('Firebase មិនទាន់រួចរាល់ទេ សូមសាកល្បងម្ដងទៀត', 'warning');
      return;
    }

    updateSyncStatusUI('loading', 'កំពុងទាញទិន្នន័យ...');

    try {
      if (hasPendingSync()) {
        await flushPendingQueue();
      }

      const now = Date.now();
      const forceFull = manualTrigger && (now - syncState.lastManualRefreshMs < 5000);
      syncState.lastManualRefreshMs = now;

      if (forceFull) {
        await fetchFullFromCloud(false);
        if (manualTrigger) {
          showSyncToast('✓ បានទាញយកទិន្នន័យទាំងអស់ពី Cloud ឡើងវិញរួចរាល់!', 'success');
        }
      } else {
        const metaSnap = await schoolDbRef.child('_syncMeta').once('value');
        const cloudMeta = metaSnap.val();
        if (!cloudMeta) {
          await fetchFullFromCloud(false);
        } else {
          const synced = await syncFromCloudMeta(cloudMeta);
          syncState.lastSyncTime = new Date();
          updateSyncStatusUI('synced', 'Cloud: បានតភ្ជាប់ (Synced)');
          if (manualTrigger) {
            if (synced) {
              showSyncToast('✓ បានទាញយកទិន្នន័យថ្មីពី Cloud រួចរាល់!', 'success');
            } else {
              showSyncToast('✓ ទិន្នន័យរបស់អ្នកទាន់សម័យជាមួយ Cloud រួចរាល់!', 'success');
            }
          }
        }
      }
    } catch (err) {
      console.error('[FirebaseSync] Manual refresh error:', err);
      showSyncToast('បរាជ័យក្នុងការទាញទិន្នន័យពី Cloud: ' + err.message, 'error');
      updateSyncStatusUI('offline', 'ទាញទិន្នន័យបរាជ័យ');
    } finally {
      if (refreshIcon) refreshIcon.classList.remove('fa-spin');
      if (refreshBtn) refreshBtn.classList.remove('is-refreshing');
    }
  }

  // ==========================================================================
  // 13. CLOUD SYNC MANAGEMENT MODAL
  // ==========================================================================

  function openCloudSyncModal() {
    const isOnline = navigator.onLine && syncState.isConnected;
    const rulesReq = syncState.rulesRequired;
    const pendingState = loadPendingState();
    const pendingCount = pendingState.fullSync ? 1 : Object.keys(pendingState.patches || {}).length;
    const hasPending = pendingCount > 0;

    const lastSyncStr = syncState.lastSyncTime
      ? syncState.lastSyncTime.toLocaleTimeString('km-KH')
      : 'មិនទាន់មាន';

    const currentClassesCount = (window.state && window.state.db && window.state.db.classes)
      ? window.state.db.classes.length
      : (window.INITIAL_SCHOOL_DATA && window.INITIAL_SCHOOL_DATA.classes ? window.INITIAL_SCHOOL_DATA.classes.length : 0);

    const totalStudentsCount = (window.state && window.state.db && window.state.db.classes)
      ? window.state.db.classes.reduce((sum, c) => sum + (c.students ? c.students.length : 0), 0)
      : 230;

    let statusHtml = '';
    if (rulesReq) {
      statusHtml = `
        <div class="alert alert-warning text-start" style="font-size:13px;line-height:1.6;border-radius:8px;">
          <i class="fa-solid fa-triangle-exclamation text-warning me-2"></i>
          <strong>Firebase Realtime Database ត្រូវការបើកសិទ្ធិ (Rules)៖</strong><br>
          សូមចូលទៅកាន់ <strong>Firebase Console</strong> &gt; <strong>Realtime Database</strong> &gt; ផ្ទាំង <strong>Rules</strong> ហើយកំណត់៖<br>
          <pre style="background:#1e293b;color:#f8fafc;padding:8px;border-radius:6px;margin:6px 0;font-size:12px;">{
  "rules": {
    ".read": true,
    ".write": true
  }
}</pre>
          រួចចុច <strong>Publish</strong>។ បន្ទាប់មកចុចប៊ូតុង <strong>«ទាញយកទិន្នន័យពី Cloud ឡើងវិញ»</strong> ខាងក្រោម។
        </div>
      `;
    } else if (hasPending) {
      statusHtml = `
        <div class="alert alert-warning text-start" style="font-size:13px;line-height:1.5;border-radius:8px;">
          <i class="fa-solid fa-cloud-arrow-up text-warning me-2"></i>
          <strong>ទិន្នន័យរក្សាទុកបណ្ដោះអាសន្ន (${pendingCount} ការកែប្រែរង់ចាំ Sync)</strong><br>
          រាល់ការកែប្រែត្រូវបានរក្សាទុកក្នុង Local Cache ភ្លាមៗ ហើយនឹងបញ្ជូនទៅ Cloud ដោយស្វ័យប្រវត្តិដោយមិនសរសេរជាន់ថ្នាក់ផ្សេងឡើយ។
        </div>
      `;
    } else if (isOnline) {
      statusHtml = `
        <div class="alert alert-success text-start" style="font-size:13px;line-height:1.5;border-radius:8px;">
          <i class="fa-solid fa-circle-check text-success me-2"></i>
          <strong>បានតភ្ជាប់ទៅកាន់ Firebase Realtime Database ដោយជោគជ័យ!</strong><br>
          ទិន្នន័យកណ្ដាលលើ Cloud និងម៉ាស៊ីននេះត្រូវបានសមកាលកម្ម (Sync) រួចរាល់ ១០០%។
        </div>
      `;
    } else {
      statusHtml = `
        <div class="alert alert-secondary text-start" style="font-size:13px;line-height:1.5;border-radius:8px;">
          <i class="fa-solid fa-cloud-slash text-secondary me-2"></i>
          <strong>ដំណើរការក្នុងម៉ាស៊ីន (Offline Mode)៖</strong><br>
          ទិន្នន័យត្រូវបានរក្សាទុកក្នុង Local Cache។ ការកែប្រែពេលគ្មាន Internet នឹង Sync ទៅ Cloud ស្វ័យប្រវត្តិពេលតភ្ជាប់វិញ។
        </div>
      `;
    }

    if (typeof Swal !== 'undefined') {
      Swal.fire({
        title: '<i class="fa-solid fa-cloud text-primary"></i> ស្ថានភាព Cloud Realtime Database (Shared Sync)',
        html: `
          <div style="font-family:'Kantumruy Pro',sans-serif;font-size:13.5px;color:#334155;">
            ${statusHtml}
            <table class="table table-sm table-bordered text-start mt-2" style="font-size:12.5px;">
              <tr>
                <td style="width:40%;background:#f8fafc;font-weight:600;">Cloud Project ID</td>
                <td><code>${firebaseConfig.projectId}</code></td>
              </tr>
              <tr>
                <td style="background:#f8fafc;font-weight:600;">ស្ថានភាពសមកាលកម្ម</td>
                <td>${hasPending ? '<span class="badge bg-warning text-dark">រង់ចាំ Sync (' + pendingCount + ')</span>' : (isOnline ? '<span class="badge bg-success">Online & Synced</span>' : '<span class="badge bg-secondary">Offline</span>')}</td>
              </tr>
              <tr>
                <td style="background:#f8fafc;font-weight:600;">សមកាលកម្មចុងក្រោយ</td>
                <td>${lastSyncStr}</td>
              </tr>
              <tr>
                <td style="background:#f8fafc;font-weight:600;">ទិន្នន័យសាលា</td>
                <td><strong>${currentClassesCount}</strong> ថ្នាក់រៀន (សិស្សសរុប <strong>${totalStudentsCount}</strong> នាក់)</td>
              </tr>
            </table>
          </div>
        `,
        showCancelButton: true,
        showDenyButton: true,
        confirmButtonText: hasPending ? '<i class="fa-solid fa-rotate"></i> Sync ទិន្នន័យរង់ចាំឥឡូវនេះ' : '<i class="fa-solid fa-rotate"></i> ទាញយកទិន្នន័យថ្មីពី Cloud',
        denyButtonText: '<i class="fa-solid fa-upload"></i> រុញទិន្នន័យបច្ចុប្បន្នទៅ Cloud',
        cancelButtonText: 'បិទ',
        confirmButtonColor: '#2563eb',
        denyButtonColor: '#059669',
        footer: `
          <div class="text-center w-100">
            <div style="display:flex; justify-content:center; gap:8px; margin-bottom:8px; flex-wrap:wrap;">
              <button type="button" class="btn btn-outline-success btn-sm" onclick="window.exportSchoolBackupJson && window.exportSchoolBackupJson()" style="font-size:12px;">
                <i class="fa-solid fa-cloud-arrow-down"></i> ទាញយក Backup (JSON)
              </button>
              <button type="button" class="btn btn-outline-primary btn-sm" onclick="window.triggerImportSchoolBackupJson && window.triggerImportSchoolBackupJson()" style="font-size:12px;">
                <i class="fa-solid fa-cloud-arrow-up"></i> នាំចូល / Restore (JSON)
              </button>
            </div>
            <button type="button" class="btn btn-outline-warning btn-sm" onclick="window.firebaseSync.triggerManualImport()" style="font-size:12px;">
              <i class="fa-solid fa-file-import"></i> នាំចូលទិន្នន័យដើម school_database.json ទៅកាន់ Cloud
            </button>
          </div>
        `
      }).then((result) => {
        if (result.isConfirmed) {
          if (hasPending) {
            flushPendingQueue();
          } else {
            fetchFullFromCloud(false).then(() => {
              showSyncToast('✓ បានទាញយកទិន្នន័យចុងក្រោយពី Cloud រួចរាល់!', 'success');
            });
          }
        } else if (result.isDenied) {
          if (window.state && window.state.db) {
            saveToCloud(window.state.db, true, "__FULL_RESTORE__");
            showSyncToast('បានបញ្ជូនទិន្នន័យបច្ចុប្បន្នទៅកាន់ Cloud រួចរាល់!', 'success');
          }
        }
      });
    } else {
      alert(`Cloud Realtime Database\nស្ថានភាព៖ ${isOnline ? 'Online' : 'Offline'}\nURL: ${firebaseConfig.databaseURL}`);
    }
  }

  function triggerManualImport() {
    if (typeof Swal !== 'undefined') {
      Swal.fire({
        title: 'នាំចូលទិន្នន័យដើមទៅកាន់ Cloud?',
        text: 'តើលោកអ្នកពិតជាចង់នាំចូលទិន្នន័យដើម (school_database.json) ទៅកាន់ Firebase Realtime Database មែនទេ?',
        icon: 'question',
        showCancelButton: true,
        confirmButtonText: 'យល់ព្រមនាំចូល',
        cancelButtonText: 'បោះបង់',
        confirmButtonColor: '#d97706'
      }).then((res) => {
        if (res.isConfirmed) {
          const initialData = window.INITIAL_SCHOOL_DATA || (window.state && window.state.db);
          importLocalDatabaseToCloud(true, initialData).then(() => {
            if (window.state && initialData) {
              window.state.db = initialData;
              persistLocalCacheDb(window.state.db);
              if (typeof window.renderActiveTab === 'function') window.renderActiveTab();
              if (typeof window.renderDashboard === 'function') window.renderDashboard();
            }
            Swal.fire({
              icon: 'success',
              title: 'ជោគជ័យ!',
              text: 'ទិន្នន័យដើមត្រូវបាននាំចូលទៅកាន់ Firebase Realtime Database រួចរាល់។'
            });
          }).catch(err => {
            Swal.fire({
              icon: 'error',
              title: 'មានបញ្ហា',
              text: 'មិនអាចនាំចូលទិន្នន័យបានទេ៖ ' + err.message
            });
          });
        }
      });
    }
  }

  // Expose to window
  window.firebaseSync = {
    config: firebaseConfig,
    state: syncState,
    initSync: initSync,
    saveToCloud: saveToCloud,
    enqueuePendingUpdate: enqueuePendingUpdate,
    getPendingQueue: getPendingQueue,
    clearPendingQueue: clearPendingQueue,
    hasPendingSync: hasPendingSync,
    flushPendingQueue: flushPendingQueue,
    flushImmediatelyOnExit: flushImmediatelyOnExit,
    checkForCloudUpdates: checkForCloudUpdates,
    fetchFullFromCloud: fetchFullFromCloud,
    setCloudBaseline: setCloudBaseline,
    mergeSchoolDatabases: mergeSchoolDatabases,
    importLocalDatabaseToCloud: importLocalDatabaseToCloud,
    refreshFromCloud: refreshFromCloud,
    openCloudSyncModal: openCloudSyncModal,
    triggerManualImport: triggerManualImport,
    updateSyncStatusUI: updateSyncStatusUI
  };

  if (hasPendingSync()) {
    updateSyncStatusUI('pending_sync', 'រក្សាទុកក្នុងម៉ាស៊ីន (រង់ចាំ Sync)');
  }

})();
