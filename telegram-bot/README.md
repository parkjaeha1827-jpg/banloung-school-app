# Telegram Bot សម្រាប់ប្រព័ន្ធគ្រប់គ្រងសាលាបឋមសិក្សា បាន្លុង (`banloung-school-app`)

Bot នេះអនុញ្ញាតឱ្យលោកគ្រូ-អ្នកគ្រូតាមថ្នាក់ **ចុះវត្តមាន** និង **បញ្ចូលពិន្ទុប្រចាំខែ / ប្រឡងឆមាស** តាមទូរសព្ទក្នុង Telegram Chat ផ្ទាល់ខ្លួន ដោយអនុវត្តគោលការណ៍ **«ថ្នាក់ណាមើល និងធ្វើបានតែថ្នាក់ហ្នឹង»** ហើយទិន្នន័យត្រូវបានបញ្ចូលទៅក្នុង **Firebase Realtime Database** របស់វេបសាយ `banloung-school-app` ដោយស្វ័យប្រវត្តិ។

## គោលការណ៍សិទ្ធិ និងសុវត្ថិភាពទិន្នន័យ
- **ថ្នាក់ណាមើល និងធ្វើបានតែថ្នាក់ហ្នឹង៖**
  - ពេលគ្រូប្រចាំថ្នាក់ដែលបាន Map រួចចុច `/start` ឬ `/menu` Bot នឹងកំណត់ថ្នាក់បន្ទុករបស់គាត់ដោយស្វ័យប្រវត្តិ (មិនបង្ហាញប៊ូតុងជ្រើសថ្នាក់ផ្សេងៗទេ) ហើយចាក់សោមិនឱ្យមើល ឬកែទិន្នន័យថ្នាក់ផ្សេងឡើយ។
  - ប្រសិនបើ User ID ណាមិនទាន់បាន Map ជាមួយថ្នាក់ ឬមិនមែនជា Admin Bot នឹងបង្ហាញ **Telegram User ID** របស់គាត់ ហើយជូនដំណឹងថា **កំពុងរង់ចាំការកំណត់សិទ្ធិ**។
  - **អ្នកគ្រប់គ្រង (`ADMIN_IDS`)** អាចមើល និងតាមដានវត្តមាន/ពិន្ទុគ្រប់ថ្នាក់ទាំងអស់បានដូចដើម។
- **មិនប៉ះពាល់វេបសាយដើម (Zero Data Loss)៖** កូដទាំងអស់នៅដាច់ដោយឡែកក្នុងថត `telegram-bot/` ដោយមិនកែប្រែឯកសារវេបសាយ (`index.html`, `app.js`, `auth.js`, `firebase-sync.js`, ...) និងមិនសរសេរជាន់ Node ផ្សេងទៀតក្នុង Firebase ឡើយ (ប្រើ Atomic multi-path `PATCH` + `_syncMeta`)។
- **សន្សំសំចៃ Quota៖** ទាញយកតែទិន្នន័យថ្នាក់ដែលបានកំណត់ និងកាលបរិច្ឆេទ/ខែដែលត្រូវការប៉ុណ្ណោះ។

---

## រចនាសម្ព័ន្ធឯកសារក្នុង `telegram-bot/`
- `bot.py` — កម្មវិធី Bot ធំ (Menu ចាក់សោតាមថ្នាក់, ការការពារសិទ្ធិគ្រូ/Admin, និង Setup Wizard សម្រាប់ `.env`)
- `config.py` — អានការកំណត់ `ADMIN_IDS`, `TEACHER_KINDERGARTEN_IDS`, `TEACHER_G1_IDS`..`TEACHER_G6_IDS`, `TEACHER_CLASS_MAP`, មុខវិជ្ជា និងផ្ទៀងផ្ទាត់ពិន្ទុ
- `firebase_client.py` — ភ្ជាប់ទៅ Firebase Realtime Database (REST API + `$key` range queries + atomic `PATCH`)
- `state_store.py` — រក្សាទុកការបិទ/បើកការជូនដំណឹង Admin និងកំណត់ត្រាថ្មីៗក្នុង `bot_state.json`
- `.env.example` — គំរូឯកសារកំណត់ Token និង User IDs
- `requirements.txt` — បញ្ជី Library Python ដែលត្រូវដំឡើង
- `start_bot.bat` / `test_bot.bat` — ប៊ូតុងចុចបើក Bot និងតេស្តលើ Windows
- `test_bot_logic.py` — កម្មវិធីតេស្ត Offline និង `--live-readonly`

---

## ការកំណត់ User ID ក្នុងឯកសារ `.env`

បើកឯកសារ `.env` (ក្នុងថត `telegram-bot/`) ដោយ Notepad ហើយបំពេញលេខ Telegram User ID របស់អ្នកគ្រប់គ្រង និងលោកគ្រូ-អ្នកគ្រូតាមថ្នាក់នីមួយៗ៖

| អថេរ (Variable) | តួនាទី / ថ្នាក់រៀន | ឧទាហរណ៍ការបំពេញ |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Token ពី `@BotFather` (**ត្រូវបំពេញជាដាច់ខាត**) | `123456:ABC...` |
| `ADMIN_IDS` | User ID នាយក/អ្នកគ្រប់គ្រង (មើលគ្រប់ថ្នាក់, ញែកដោយ `,` បើមានច្រើន) | `5123456789` |
| `TEACHER_KINDERGARTEN_IDS` | User ID គ្រូថ្នាក់មត្តេយ្យ (`CLS_មត្តេយ្យ១`) | `611111111` |
| `TEACHER_G1_IDS` | User ID គ្រូថ្នាក់ទី ១ (`CLS_G1`) | `622222222` |
| `TEACHER_G2_IDS` | User ID គ្រូថ្នាក់ទី ២ (`CLS_G2`) | `633333333` |
| `TEACHER_G3_IDS` | User ID គ្រូថ្នាក់ទី ៣ (`CLS_G3`) | `644444444` |
| `TEACHER_G4_IDS` | User ID គ្រូថ្នាក់ទី ៤ (`CLS_G4`) | `655555555` |
| `TEACHER_G5_IDS` | User ID គ្រូថ្នាក់ទី ៥ (`CLS_G5`) | `666666666` |
| `TEACHER_G6_IDS` | User ID គ្រូថ្នាក់ទី ៦ (`CLS_G6`) | `677777777` |
| `TEACHER_CLASS_MAP` | *(ជម្រើសបន្ថែម)* ទម្រង់ `USER_ID:CLASS_ID` សម្រាប់ថ្នាក់ផ្សេងទៀត | *(ទទេ)* |
| `ALLOW_UNMAPPED_USERS` | ត្រូវទុកជា `false` ដើម្បីចាក់សោអ្នកមិនទាន់ Map | `false` |

### វិធីរក Telegram User ID របស់គ្រូម្នាក់ៗ៖
1. បើកដំណើរការ Bot ជាមុន (`start_bot.bat` ឬ `python bot.py`)។
2. ឱ្យលោកគ្រូ-អ្នកគ្រូម្នាក់ៗ បើក Bot លើ Telegram ហើយចុច **`/start`** ឬ **`/myid`**។
3. Bot នឹងបង្ហាញសារ **"⏳ គណនីរបស់អ្នកកំពុងរង់ចាំការកំណត់សិទ្ធិ"** ព្រមជាមួយលេខ **Telegram User ID** របស់គាត់។
4. ឱ្យគាត់ Copy លេខ ID នោះផ្ញើមក Admin ដើម្បីយកទៅបំពេញក្នុង `.env` (ឧ. `TEACHER_G1_IDS=622222222`) រួច **បិទហើយបើក Bot ម្ដងទៀត** (`Ctrl + C` រួចវាយ `python bot.py` ឬចុច `start_bot.bat`)។

*(ចំណាំ៖ ឈ្មោះចាស់ `ADMIN_USER_IDS` និង `TEACHER_CLASS_MAP` ក៏នៅតែដំណើរការដូចគ្នា ដើម្បីកុំឱ្យដាច់ការកំណត់ចាស់)*

---

## វិធីតេស្ត និងបើកប្រើតាម Windows PowerShell

```powershell
cd C:\Users\PC\.gemini\antigravity\scratch\banloung-school-app\telegram-bot
python test_bot_logic.py --live-readonly
python bot.py
```

ឬចុច ២ ដងលើ **`start_bot.bat`** ដើម្បីបើក Bot និង **`test_bot.bat`** ដើម្បីសាកល្បង Read-Only។

---

## មុខងារក្នុង Telegram Chat ឯកជន
- **`/start`** ឬ **`/menu`** — បើកផ្ទាំងមុខងារ (គ្រូចូលថ្នាក់ខ្លួនឯងដោយស្វ័យប្រវត្តិ; Admin មើលបានគ្រប់ថ្នាក់)
- **`/attendance`** — ចុះវត្តមានសិស្សតាមថ្ងៃនៃខែ (ចុចប្ដូរ `✓ វត្តមាន` / `ច្បាប់ (L)` / `អវត្តមាន (A)` និងដាក់មូលហេតុ)
- **`/scores`** — បញ្ចូលពិន្ទុប្រចាំខែ ឬ ប្រឡងឆមាសទី១/ទី២ តាមមុខវិជ្ជា និងសិស្សម្នាក់ៗ
- **`/admin`** — ផ្ទាំង Admin តាមដានស្ថានភាពវត្តមាន/ពិន្ទុគ្រប់ថ្នាក់, បើក/បិទការជូនដំណឹង និងមើលប្រវត្តិសកម្មភាព
- **`/myid`** — មើល Telegram User ID និងស្ថានភាពសិទ្ធិរបស់ខ្លួន
- **`/help`** / **`/cancel`** — មើលការណែនាំ ឬបោះបង់ការបញ្ចូលបច្ចុប្បន្ន
