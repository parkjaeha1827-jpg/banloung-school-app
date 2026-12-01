# Telegram Bot សម្រាប់ប្រព័ន្ធគ្រប់គ្រងសាលាបឋមសិក្សា បាន្លុង (`banloung-school-app`)

Bot នេះអនុញ្ញាតឱ្យលោកគ្រូ-អ្នកគ្រូតាមថ្នាក់ **ចុះវត្តមាន** និង **បញ្ចូលពិន្ទុប្រចាំខែ / ប្រឡងឆមាស** តាមទូរសព្ទក្នុង Telegram Chat ផ្ទាល់ខ្លួន ហើយទិន្នន័យត្រូវបានបញ្ចូលទៅក្នុង **Firebase Realtime Database** របស់វេបសាយ `banloung-school-app` ដោយស្វ័យប្រវត្តិ។

## លក្ខណៈសុវត្ថិភាពសំខាន់ៗ (Zero Data Loss & សន្សំសំចៃ Quota)
- **មិនប៉ះពាល់វេបសាយដើម៖** កូដទាំងអស់នៅដាច់ដោយឡែកក្នុងថត `telegram-bot/` ដោយមិនកែប្រែឯកសារវេបសាយ (`index.html`, `style.css`, `app.js`, `auth.js`, `firebase-sync.js`, `data.js`, `library.js`, `school_reports.js`) ឡើយ។
- **មិនសរសេរជាន់ Node ផ្សេងទៀត៖** ប្រើវិធី Atomic multi-path `PATCH` ទៅលើតែ Node នៃថ្នាក់ កាលបរិច្ឆេទ ឬមុខវិជ្ជាដែលបានបញ្ចូលថ្មី និង update Node `_syncMeta` (`updatedClassIndex`, `updatedClassId`, `lastUpdatedAt`) ដើម្បីឱ្យវេបសាយស្គាល់ការផ្លាស់ប្តូរភ្លាមៗ។
- **សន្សំសំចៃ Quota៖** ទាញយកតែបញ្ជីថ្នាក់ដំបូង (មាន cache), បញ្ជីសិស្សនៃថ្នាក់ដែលកំពុងជ្រើសរើស និងកាលបរិច្ឆេទ/ខែដែលត្រូវការប៉ុណ្ណោះ។
- **ការពារសុវត្ថិភាព Token៖** ឯកសារ `.env` ត្រូវបានដាក់ក្នុង `.gitignore` រួចជាស្រេច ដើម្បីកុំឱ្យ Upload ចូល GitHub។

---

## រចនាសម្ព័ន្ធឯកសារក្នុង `telegram-bot/`
- `bot.py` — កម្មវិធី Bot ធំ (រួមមាន Menu គ្រូ/អ្នកគ្រប់គ្រង និង Interactive Setup Wizard សម្រាប់បង្កើត `.env` ដំបូងដោយស្វ័យប្រវត្តិ)
- `config.py` — ការកំណត់ Configuration, មុខវិជ្ជា, ឈ្មោះខែខ្មែរ, ថ្ងៃឈប់សម្រាក និងការផ្ទៀងផ្ទាត់ពិន្ទុ
- `firebase_client.py` — ការភ្ជាប់ទៅ Firebase Realtime Database (REST API + `$key` range queries + atomic `PATCH`)
- `state_store.py` — រក្សាទុកការកំណត់ផ្ទាល់ខ្លួនរបស់ Bot (ដូចជាបិទ/បើកការជូនដំណឹង Admin និងកំណត់ត្រាថ្មីៗ) ក្នុង `bot_state.json` ក្រៅ Firebase
- `.env.example` — គំរូឯកសារកំណត់ Token និង User IDs
- `requirements.txt` — បញ្ជី Library Python ដែលត្រូវដំឡើង
- `start_bot.bat` — ប៊ូតុងចុចបើក Bot ដោយស្វ័យប្រវត្តិ (1-Click Start) លើ Windows
- `test_bot.bat` — ប៊ូតុងចុចសាកល្បងកូដ និងតេស្តការភ្ជាប់ Firebase Read-Only លើ Windows
- `test_bot_logic.py` — កម្មវិធីតេស្ត Offline និង `--live-readonly`

---

## វិធីដំឡើង និងប្រើប្រាស់ងាយៗ (សម្រាប់អ្នកមិនសូវចេះកូដ)

### ជំហានទី ១៖ បង្កើត Telegram Bot Token ពី @BotFather
1. បើកកម្មវិធី **Telegram** ហើយស្វែងរកគណនីឈ្មោះ **`@BotFather`** (មានសញ្ញា Check ពណ៌ខៀវ)។
2. វាយពាក្យ `/newbot` ហើយផ្ញើ។
3. បំពេញឈ្មោះ Bot (ឧ. `Ban Loung School Bot`) និង Username ដែលបញ្ចប់ដោយ `bot` (ឧ. `banloung_school_bot`)។
4. `@BotFather` នឹងផ្ញើ **HTTP API Token** មកឱ្យអ្នក (ឧ. `123456789:ABCdef...`) — សូម Copy ទុក (កុំបង្ហាញឱ្យអ្នកដទៃឃើញ)។

### ជំហានទី ២៖ បើកប្រើ Bot យ៉ាងងាយតាម `start_bot.bat` ឬ PowerShell

#### វិធីទី ១ (ងាយបំផុត)៖ ចុច ២ ដងលើ `start_bot.bat`
- ចូលទៅកាន់ថត `telegram-bot` ហើយចុច ២ ដងលើ **`start_bot.bat`**។
- លើកដំបូង ប្រសិនបើមិនទាន់មានឯកសារ `.env` ទេ កម្មវិធី `bot.py` នឹងចម្លងពី `.env.example` ដោយស្វ័យប្រវត្តិ ហើយសួរឱ្យអ្នក Paste **`TELEGRAM_BOT_TOKEN`** និង **`ADMIN_USER_IDS`** នៅលើអេក្រង់តែម្ដង។
- សម្រាប់សាកល្បង Bot (មិនកែទិន្នន័យ Firebase ទេ) អ្នកអាចចុច ២ ដងលើ **`test_bot.bat`**។

#### វិធីទី ២៖ ប្រើ Windows PowerShell ដោយផ្ទាល់
បើក PowerShell ហើយវាយ Command តាមលំដាប់ខាងក្រោម៖

```powershell
cd C:\Users\PC\.gemini\antigravity\scratch\banloung-school-app\telegram-bot
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

បន្ទាប់ពីបំពេញ `TELEGRAM_BOT_TOKEN` រួច សាកល្បងតេស្តជាមុន (Offline + Live Read-Only ដោយមិនកែទិន្នន័យ Firebase)៖

```powershell
python test_bot_logic.py
python test_bot_logic.py --live-readonly
```

រួចបើកដំណើរការ Bot៖

```powershell
python bot.py
```

*(ប្រសិនបើអ្នកមិនបាន Copy `.env` មុនទេ គ្រាន់តែវាយ `python bot.py` នោះ `bot.py` នឹងបើក Setup Wizard សួរឱ្យបំពេញ Token ដោយស្វ័យប្រវត្តិ)*

---

## ការកំណត់តម្លៃក្នុងឯកសារ `.env`

| អថេរ (Variable) | ការពន្យល់ | តម្លៃគំរូ / លំនាំដើម |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Token ដែលបានពី `@BotFather` (**ត្រូវបំពេញជាដាច់ខាត**) | `your_telegram_bot_token_here` |
| `FIREBASE_DATABASE_URL` | អាសយដ្ឋាន Firebase Realtime Database របស់សាលា | `https://banloung-school-db-default-rtdb.firebaseio.com` |
| `FIREBASE_ROOT_NODE` | ឈ្មោះ Root Node ក្នុង Firebase | `banloung_school_db` |
| `FIREBASE_DATABASE_SECRET` | ទុកទទេប្រសិនបើ Database Rules បើកធម្មតា ឬដាក់ Secret/Token បើមាន | *(ទទេ)* |
| `KHMER_ACADEMIC_YEAR` | ឆ្នាំសិក្សាបច្ចុប្បន្នក្នុងវេបសាយ | `២០២៦-២០២៧` |
| `ADMIN_USER_IDS` | Telegram User ID របស់នាយក/អ្នកគ្រប់គ្រង (ញែកដោយសញ្ញា `,`) | `123456789,987654321` |
| `TEACHER_CLASS_MAP` | ផ្គូផ្គង `UserID:ClassID` សម្រាប់គ្រូតាមថ្នាក់ (ញែកដោយ `,`) | `111222333:CLS_G1,444555666:CLS_G2` |
| `ALLOW_UNMAPPED_USERS` | `true` = បើកឱ្យសាកល្បងគ្រប់ថ្នាក់ដំបូងសិន; ប្ដូរទៅ `false` ពេលដាក់ប្រើពិត ដើម្បីឱ្យគ្រូចូលបានតែថ្នាក់ខ្លួនឯង | `true` *(លំនាំដើមសម្រាប់តេស្ត)* |
| `RESTRICT_PRIVATE_CHAT_ONLY` | `true` = អនុញ្ញាតឱ្យប្រើតែក្នុង Chat ឯកជន (មិនប្រើក្នុង Group) | `true` |
| `ADMIN_NOTIFY_ON_SAVE` | `true` = ផ្ញើសារជូនដំណឹងទៅ Admin រាល់ពេលគ្រូរក្សាទុកទិន្នន័យ | `true` |
| `MAX_SCORE` | ពិន្ទុអតិបរមាសម្រាប់បញ្ចូល | `10` |

### លេខកូដថ្នាក់ (`ClassID`) ក្នុងប្រព័ន្ធសម្រាប់ដាក់ក្នុង `TEACHER_CLASS_MAP`
- `CLS_មត្តេយ្យ១` — ថ្នាក់មត្តេយ្យ (លី ស្រីនូ)
- `CLS_G1` — ថ្នាក់ទី១ (ផាន ផុស)
- `CLS_G2` — ថ្នាក់ទី២ (លី មករា)
- `CLS_G3` — ថ្នាក់ទី៣
- `CLS_G4` — ថ្នាក់ទី៤ (សុខ ស្រីនាង)
- `CLS_G5` — ថ្នាក់ទី៥ (ញឹម ស៊ីវថា)
- `CLS_G6` — ថ្នាក់ទី៦

*(ដើម្បីដឹង Telegram User ID របស់អ្នក ឬរបស់លោកគ្រូ-អ្នកគ្រូ សូមឱ្យគាត់បើក Bot រួចវាយ `/start` ឬ `/myid` នោះ Bot នឹងប្រាប់លេខ ID ភ្លាម)*

---

## របៀបប្រើប្រាស់ក្នុង Telegram

### សម្រាប់លោកគ្រូ-អ្នកគ្រូ
- `/start` ឬ `/menu` — បើកផ្ទាំងមុខងារសំខាន់ៗ
- **ចុះវត្តមាន** — ជ្រើសរើសថ្នាក់ -> ជ្រើសរើសថ្ងៃ (ថ្ងៃនេះ ឬជ្រើសខែ/ថ្ងៃ) -> ចុចលើឈ្មោះសិស្សដើម្បីប្ដូរ `វត្តមាន (P)` -> `ច្បាប់ (L)` -> `អវត្តមាន (A)` (រក្សាទុកចូល Firebase ភ្លាមៗ) និងអាចបញ្ចូលមូលហេតុឈប់
- **បញ្ចូលពិន្ទុ** — ជ្រើសរើសថ្នាក់ -> ប្រចាំខែ ឬ ប្រឡងឆមាស (ទី១/ទី២) -> មុខវិជ្ជា -> វាយពិន្ទុតាមលេខរៀងសិស្សម្ដងម្នាក់ (គាំទ្រទាំងលេខខ្មែរ `០-៩` និងអារ៉ាប់ `0-9`, ចន្លោះ `0..MAX_SCORE`) មានប៊ូតុងរំលង/ថយក្រោយ/លោតទៅសិស្សផ្សេង/បញ្ចប់
- `/myid` — មើល Telegram User ID របស់ខ្លួន

### សម្រាប់អ្នកគ្រប់គ្រង (Admin)
- `/admin` ឬចុចប៊ូតុង **សម្រាប់អ្នកគ្រប់គ្រង** ក្នុង Menu៖
  - ពិនិត្យស្ថានភាពវត្តមានប្រចាំថ្ងៃតាមថ្នាក់នីមួយៗ (ថ្នាក់ណាបានចុះហើយ/មិនទាន់ចុះ និងចំនួនវត្តមាន/ច្បាប់/អវត្តមាន ព្រមទាំងឈ្មោះសិស្សអវត្តមាន)
  - ពិនិត្យវឌ្ឍនភាពការបញ្ចូលពិន្ទុតាមថ្នាក់ និងមុខវិជ្ជានីមួយៗ
  - បិទ/បើក ការផ្ញើសារជូនដំណឹងពេលគ្រូរក្សាទុកទិន្នន័យ
  - មើលកំណត់ត្រាការបញ្ចូលទិន្នន័យថ្មីៗពី Bot
