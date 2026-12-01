# Telegram Bot សម្រាប់ប្រព័ន្ធគ្រប់គ្រងសាលាបឋមសិក្សា បាន្លួង

Telegram Bot នេះតភ្ជាប់ផ្ទាល់ជាមួយ **Firebase Realtime Database** របស់គម្រោង `banloung-school-app` ដោយរក្សាទុកទិន្នន័យចាស់ ១០០% (ប្រើ Atomic `PATCH` តែលើ Node នៃថ្នាក់/ថ្ងៃ/មុខវិជ្ជា ដែលបានកែប្រែប៉ុណ្ណោះ) និងមិនកែប្រែ Code របស់ Web App ឡើយ។

---

## ១. បញ្ជី File ដែលបានបង្កើត
នៅក្នុង Folder `telegram-bot/`៖
- `bot.py` — កម្មវិធី Bot សំខាន់ (ម៉ឺនុយគ្រូ, ចុះវត្តមាន, បញ្ចូលពិន្ទុ, ផ្ទាំង Admin)
- `firebase_client.py` — ប្រព័ន្ធតភ្ជាប់ Firebase Realtime Database ដោយសន្សំ Quota Downloads និងមិនលុបទិន្នន័យចាស់
- `config.py` — ការកំណត់ `.env`, មុខវិជ្ជាទាំង ១៦ ប្រចាំខែ និង ១២ ប្រចាំឆមាស, បញ្ជីឈ្មោះខែ និងថ្ងៃបុណ្យជាតិ
- `state_store.py` — រក្សាទុកការកំណត់បើក/បិទការជូនដំណឹង Admin ក្នុង `bot_state.json` (ក្រៅ Firebase)
- `test_bot_logic.py` — ស្គ្រីបតេស្តសុវត្ថិភាពទិន្នន័យ និងទម្រង់ពិន្ទុ
- `.env.example` — គម្រូការកំណត់អថេរសម្ងាត់
- `requirements.txt` — បញ្ជីកញ្ចប់ Python ដែលត្រូវការ

---

## ២. របៀបរៀបចំ Bot Token និងកំណត់ `.env`

### ជំហានទី ១៖ បង្កើត Bot លើ Telegram
1. បើក Telegram ស្វែងរក **`@BotFather`**
2. វាយពាក្យ `/newbot` រួចដាក់ឈ្មោះ Bot (ឧ. `Ban Loung School Bot`) និង Username ចុះក្រោយដោយ `bot` (ឧ. `banloung_school_bot`)
3. ចម្លង **HTTP API Token** ដែល `@BotFather` ផ្ដល់ឱ្យ

### ជំហានទី ២៖ បង្កើត File `.env`
ចម្លង `.env.example` ទៅជា `.env` នៅក្នុង Folder `telegram-bot/` ហើយបំពេញ៖
```env
TELEGRAM_BOT_TOKEN=1234567890:AAFxxxxxxxxxxxxxxxxxxxxxxxxxxxx
FIREBASE_DATABASE_URL=https://banloung-school-db-default-rtdb.firebaseio.com
FIREBASE_ROOT_NODE=banloung_school_db
KHMER_ACADEMIC_YEAR=២០២៦-២០២៧
```

### ជំហានទី ៣៖ របៀបរក Telegram User ID និង Map ជាមួយថ្នាក់
1. បើក Telegram របស់នាយកសាលា ឬលោកគ្រូ-អ្នកគ្រូម្នាក់ៗ
2. ចូលទៅក្នុង Chat ផ្ទាល់ជាមួយ Bot ថ្មីរបស់អ្នក រួចវាយពាក្យ **`/myid`**
3. Bot នឹងបង្ហាញលេខ User ID របស់អ្នកនោះ (ឧទាហរណ៍៖ `5123456789`)
4. បំពេញលេខ ID ទាំងនោះចូលក្នុង `.env`៖
   - **សម្រាប់អ្នកគ្រប់គ្រង (Admin)**៖
     ```env
     ADMIN_USER_IDS=5123456789
     ```
   - **សម្រាប់លោកគ្រូ-អ្នកគ្រូតាមថ្នាក់ (`TEACHER_CLASS_MAP`)**៖
     ```env
     TEACHER_CLASS_MAP=611111111:CLS_មត្តេយ្យ១,622222222:CLS_G1,633333333:CLS_G2,644444444:CLS_G3,655555555:CLS_G4,666666666:CLS_G5,677777777:CLS_G6
     ```
     *(ចំណាំ៖ អាចសរសេរលេខថ្នាក់ខ្លីៗក៏បាន ដូចជា `622222222:1` ឬ `611111111:0`)*
   - ពេលគ្រប់គ្រាន់ហើយ សូមកំណត់៖
     ```env
     ALLOW_UNMAPPED_USERS=false
     ```
     *(បើចង់ឱ្យគ្រូជ្រើសថ្នាក់តាមប៊ូតុងសិនមុនពេល Map ID អាចដាក់ `ALLOW_UNMAPPED_USERS=true` បណ្ដោះអាសន្ន)*

---

## ៣. របៀបដំឡើង និងតេស្តមុនដាក់ប្រើពិត

```powershell
cd C:\Users\PC\.gemini\antigravity\scratch\banloung-school-app\telegram-bot
pip install -r requirements.txt

# ១. តេស្ត Offline Logic និងសុវត្ថិភាព PATCH
python test_bot_logic.py

# ២. តេស្តអានទិន្នន័យពី Firebase ផ្ទាល់ (Read-Only មិនប៉ះពាល់ទិន្នន័យ)
python test_bot_logic.py --live-readonly

# ៣. បើកដំណើរការ Bot
python bot.py
```

### របៀបតេស្តដំណើរការលើ Telegram ដោយសុវត្ថិភាព៖
1. ដាក់តែ `ADMIN_USER_IDS` ជា User ID របស់អ្នកមុន ហើយបើក `python bot.py`។
2. ក្នុង Telegram វាយ `/start` -> ជ្រើស **«🛡️ ផ្ទាំងអ្នកគ្រប់គ្រង (Admin)»** ដើម្បីពិនិត្យមើលស្ថានភាពវត្តមាន និងពិន្ទុដែលមានស្រាប់ (Read-Only)។
3. បន្ទាប់មកសាកល្បងចុះវត្តមានសម្រាប់ **ថ្ងៃបច្ចុប្បន្ន** (ឬថ្ងៃតេស្ត) រួចបើកមើលក្នុង Web App (`banloung-school-app`) ដើម្បីបញ្ជាក់ថាទិន្នន័យលោតចូលភ្លាមៗដោយស្វ័យប្រវត្តិ និងទទួលបានសារជូនដំណឹង Admin ត្រឹមត្រូវ។
4. ពេលប្រាកដ ១០០% ហើយ ទើបដាក់ `TEACHER_CLASS_MAP` របស់លោកគ្រូ-អ្នកគ្រូទាំង ៧ ថ្នាក់ និងកំណត់ `ALLOW_UNMAPPED_USERS=false`។

---

## ៤. ពាក្យបញ្ជាសំខាន់ៗក្នុង Telegram Bot
- `/start` ឬ `/menu` — បើកម៉ឺនុយដើម (ចុះវត្តមាន / បញ្ចូលពិន្ទុ / Admin)
- `/attendance` — ចូលទៅចុះវត្តមានប្រចាំថ្ងៃ
- `/scores` — ចូលទៅបញ្ចូលពិន្ទុតាមមុខវិជ្ជា
- `/admin` — បើកផ្ទាំងតាមដានសម្រាប់អ្នកគ្រប់គ្រង
- `/myid` — មើល Telegram User ID របស់ខ្លួនឯង
- `/cancel` — បោះបង់ការវាយបញ្ចូលបច្ចុប្បន្ន
