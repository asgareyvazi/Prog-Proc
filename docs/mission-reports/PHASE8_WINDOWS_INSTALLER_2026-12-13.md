# Prog-Proc — فاز ۸: خط لولهٔ نصب‌کنندهٔ EXE ویندوز (B-007 / PR #11 — برش محدود)

**تاریخ:** 2026-12-13 (زمان محلی کاربر)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA فاز ۷ تأییدشده:** `a077b72292402243fd31ff5b7f21b0be041c9f83`<br>
**SHA نهایی فاز ۸:** پس از push، در comment همان commit روی GitHub ثبت میشود؛ داخل commit ادعا نمیشود.<br>
**وضعیت این سند:** **PARTIAL / CI-PENDING** — پیادهسازی، کنترلهای محلی و اعتبارسنجی frozen محلی انجام شدهاند؛ «تأیید شده» فقط پس از CI دقیق همان SHA نهایی (سه workflow: CI، CI Windows، CI Windows Installer) اعلام خواهد شد.<br>
**دستور مالک:** «cont.» (ادامهٔ زنجیرهٔ «تمام کن ادامه بده»). تفویض اختیار قبلی پابرجاست؛ درخواست تأیید مجدد نشد، از Google Drive استفاده نشد، و تصمیم مالک تازهای دریافت نشد.

---

## ۱. محدودهٔ مصوب و تصمیم اجرایی

منبع محدوده: ردیف باز **B-007 — Installer pipeline is absent** و **PR #11 — Windows EXE installer** در `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md`، با اجرای بند **B-008** («use Python 3.11 for the v1 Windows installer») داخل همین برش. این یک **برش محدودِ قابل اتمام از قسمت buildable** است:

- **`packaging/prog_proc.spec`** — build تک‌پوشه (one-folder) با PyInstaller: خروجی windowed به نام `Prog-Proc` (در ویندوز `Prog-Proc.exe`)، بدون کنسول، `README.md` و `LICENSE.txt` داخل بسته، و **قراردادِ wheel نصبشده**: هیچ `migrations/` و `alembic.ini`ای بستهبندی نمیشود (schema از ORM metadata ساخته میشود، دقیقاً مثل نسخهٔ pip). برای validation محلیِ لینوکس، یک شاخهٔ صرفاً لینوکسی (پشت `sys.platform` + متغیر محیطی `PROG_PROC_PYEXT_DIR`) ماژولهایی را که دبیان بهصورت static داخل libpython میبندد دوباره تأمین میکند — **شاخهٔ ویندوز CI هرگز وارد آن نمیشود** و هیچ مسیر مطلقی در spec متعهد نشده است (با تست بسته نگه داشته میشود).
- **`packaging/prog_proc_entry.py`** — ورودی نازکِ frozen که همان `drilling_intelligence.ui.app:main` کنسول `prog-proc-ui` را صدا میزند؛ هیچ مسیر کدِ «فقط-frozen» اضافه نمیشود.
- **`packaging/LICENSE.txt`** — بازتکرار عینی بخش «Licensing» از README.md با اشاره به `LicenseRef-Proprietary` در `pyproject.toml`؛ متن حقوقی اختراع نشده است.
- **`packaging/build_windows.ps1`** — نصب پینشدهٔ ابزارهای بستهبندی `pyinstaller==6.22.3` + `pyinstaller-hooks-contrib==2026.11` (مستندِ رسمی PyInstaller هر دو را با هم پین میکند) و اجرای `python -m PyInstaller` روی spec و راستیآزمایی خروجیها. **این پینها فقط ابزار workflow هستند: `pyproject.toml` و `constraints/*.txt` و هیچ بازهٔ وابستگیای تغییر نکرد.**
- **`packaging/make_installer.ps1` + `packaging/installer.nsi`** — نصب‌کنندهٔ NSIS با نسخهٔ خواندهشده از `pyproject.toml`: نصب per-user در `$LOCALAPPDATA\Programs\Prog-Proc` (بدون UAC)، **میانبر Start Menu**، قرار دادن `README.md` و `LICENSE.txt` در دایرکتوری نصب، نوشتن uninstaller، و پشتیبانی سکوت `/S` برای نصب و حذف. NSIS 3.10 روی تصویر windows-2022 از قبل نصب است؛ هیچ ابزاری دانلود نمیشود.
- **`packaging/install_smoke.ps1`** — نصب سکوت → راستیآزمایی `Prog-Proc.exe`، `Uninstall.exe`، `README.md`، `LICENSE.txt` و میانبر Start Menu → اجرای `Prog-Proc.exe --smoke-test` با offscreen از یک دایرکتوری خنثی (قرارداد نسخهٔ نصبشده) → حذف سکوت → راستیآزمایی نبودِ دایرکتوری نصب.
- **`--smoke-test` در `ui/app.py`** — self-check بستهٔ نصبشده: ساختِ همان shell واقعیِ focused، ساخت و باز کردن یک workspace موقت زیر دایرکتوری local app data (با `ensure_schema` — هر دو مسیر metadata و alembic)، و **تبدیل هر شکستی به exit code** با لاگ در فایل موقت — یک bundle windowed نباید هرگز به دیالوگِ بلاککننده exception بدهد (وگرنه smoke بیصدا hang میشود). مسیر عادی launcher بدون تغییر رفتار میماند.
- **`.github/workflows/ci-installer.yml`** — workflow **افزایشی (additive)**: windows-2022، Python **3.11** (بند B-008)، همان SHAهای actionهای موجود (`checkout`/`setup-python`/`upload-artifact`)، نصب با `constraints/ui.txt` + `constraints/build.txt`، مراحل build → installer → install smoke، آپلود آرتیفکت `windows-installer-a1`، و نگهبان `git diff --check` + porcelain مثل بقیهٔ jobها. **هیچ workflow، gate، آستانه یا required check موجودی تغییر نکرد.**
- **تستها:** `tests/unit/test_packaging_assets.py` (۱۵ تست: parser، اجرای واقعی `_smoke_self_check` با پاکسازی، مسیر شکست، لاگ شکست، مفاد spec/entry/LICENSE/اسکریپتها/NSIS/workflow شامل ممنوعیت مسیر مطلق و دست‌نخورده بودن workflowهای موجود) + یک تست UI واقعیِ subprocess برای `--smoke-test`.
- **تلاش ۱ مجموعه کامل (۲۲:۱۲):** `1 failed, 3228 passed, 1 skipped` — تنها شکست `test_launcher_passes_the_focused_mode_to_main_window` (سیاست AST: دقیقاً یک نقطهٔ ساخت `MainWindow` در launcher؛ مسیر smoke نقطهٔ ساخت دوم ساخته بود). رفع **بدون دست زدن به سیاست یا تست**: ساخت پنجره به helper واحد `_build_window` منتقل شد و هر دو مسیر از آن عبور میکنند؛ سبزی تأییدشده روی همان تست + کل `tests/unit/test_focused_navigation_policy.py` + packaging/identity (۲۴ passed) + `tests/ui` (۲ passed) + ruff/format/mypy.
- **تلاش ۲ (۲۲:۱۷):** `2 failed, 3227 passed, 1 skipped` — (الف) `test_the_inventory_on_disk_matches_the_tree` چون refactorِ همان تلاش، شمارهٔ خط handler را عوض کرده بود؛ با ابزار رسمی `tools/exception_review.py --markdown` بازتولید شد (۱۸۴، `--check` سبز، ۹ تست سیاست سبز). (ب) `test_a_gil_holding_callback_is_not_preempted_but_still_fails_closed` (زمان‌سنجی تحت بار `-n 2`) — محلی ۳/۳ سبز و در تلاش ۱ سبز بود؛ بدون هیچ تغییری در تست.
- **تلاش ۳ (نهایی، ۲۲:۰۳):** **`3229 passed, 1 skipped, 0 failed` / exit 0** — مجموعهٔ کامل post-refactor سبز است (جمع ۳۲۳۰ = ۳۲۲۹ pass + ۱ skipِ شرطیِ قدیمی؛ skip بهعنوان pass گزارش نشد).

**انجام نشده / بدون تغییر:** schema/migration، بازه/policy وابستگی، workflowهای موجود، آستانهٔ coverage، هویت بسته؛ هیچ تستی تضعیف/حذف/skip/xfail نشد؛ `out/performance.json` دستنخورده. پذیرش فیزیکی Windows 10/11، پذیرش نصب روی ماشین تمیز، **ساخت خودکار workspace پیشفرض در اولین اجرا** (رفتار محصول، نه بستهبندی)، پذیرش کل B-007، پذیرش نهایی محتوا، قالبهای شرکتی، B-006 کامل، PR #9 (برچسب)، PostgreSQL، MinerU/OCR، پنج تصمیم مالک و استفادهٔ میدانی همچنان **NOT RUN / NOT QUALIFIED / OWNER-GATED** است.

---

## ۲. فایلهای تغییرکرده / اضافهشده

| فایل | تغییر |
|---|---|
| `packaging/prog_proc.spec` | **جدید** — build one-folder windowed + datas + `hiddenimports=["logging.config"]` (env.py در source checkout از دیسک load میشود) + شاخهٔ تزریق extensionهای static لینوکس پشت `PROG_PROC_PYEXT_DIR`. |
| `packaging/prog_proc_entry.py` | **جدید** — ورودی نازک frozen. |
| `packaging/LICENSE.txt` | **جدید** — بازتکرار عینی بخش Licensing از README. |
| `packaging/build_windows.ps1` | **جدید** — پین ابزار + `python -m PyInstaller` + راستیآزمایی خروجی. |
| `packaging/make_installer.ps1` | **جدید** — خواندن نسخه از pyproject + `makensis` + ثبت مسیر setup. |
| `packaging/installer.nsi` | **جدید** — نصب per-user، Start Menu، README/LICENSE، uninstaller، سکوت `/S`. |
| `packaging/install_smoke.ps1` | **جدید** — نصب/اجرای smoke/حذف با راستیآزمایی کامل. |
| `.github/workflows/ci-installer.yml` | **جدید** — workflow افزایشی windows-2022 / cp3.11 با گِردهای تمیزی. |
| `src/drilling_intelligence/ui/app.py` | پرچم `--smoke-test` + `_smoke_self_check` (Qt-free، قابل تست unit) + `_run_smoke` (هر شکست → exit code) + `_write_smoke_failure`؛ مسیر عادی `main()` بدون تغییر. |
| `tests/unit/test_packaging_assets.py` | **جدید** — ۱۵ تست قراردادِ داراییهای بستهبندی. |
| `tests/ui/test_prog_proc_launcher.py` | +۱ تست: اجرای subprocess واقعی `--smoke-test` با offscreen و راستیآزمایی پاکسازی workspace زیر `LOCALAPPDATA`. |
| `docs/exception_inventory.md` | بازتولید رسمی با `tools/exception_review.py --markdown` بعد از اضافه شدن handler جدید (183→184). |
| پنج سند تاریخدار + این گزارش | الحاقیه/گزارش فاز ۸؛ اسناد تاریخی حذف یا بازنویسی نشدند. |

جمع: ۱۸ فایل (۱۰ جدید: ۷ `packaging/` + workflow + تست واحد + همین گزارش؛ ۸ تغییری: پنج سند تاریخدار + `docs/exception_inventory.md` + `ui/app.py` + تست launcher).

---

## ۳. کنترلهای محلی

محیط Linux فاقد کتابخانههای بومی Qt/OpenGL و `libpython3.11.so` است و apt منبع دانلودی ندارد؛ بازسازی محیط با همان دستور قبلی (`/tmp/phase6venv` از `constraints/ui.txt` + pytest-xdist/pyyaml؛ چهار stub نسخهٔ Qt در `/tmp/phase6shims` فقط برای import/اجرای offscreen) انجام شد — هیچ فایل یا policy مخزن تغییر نکرد.

| دستور | نتیجه / exit |
|---|---|
| `ruff check .` | `All checks passed!` / 0 |
| `ruff format --check .` | `573 files already formatted` / 0 |
| `mypy` | `Success: no issues found in 44 source files` / 0 |
| `compileall -q src tests migrations tools packaging` | exit 0 |
| پنج `tools/constraints.py --set <set> --check` | پنج set `is up to date` / 0 |
| `alembic heads` | `0033 (head)` / 0 |
| `tools/exception_review.py --check` | `184 broad handlers, every suppression documented` / 0 (inventory با ابزار رسمی بازتولید شد) |
| تستهای packaging + identity | **20 passed / 0 failed** / 0 |
| `tests/ui` کامل (offscreen) | **70 passed / 0 skipped** / 0 (شامل smoke واقعی launcher) |
| selection coverage لایهٔ Qt/UI (post-refactor) | **215 passed / 0 failed در 147.73s** / 0 |
| `qt_coverage_gate.py` (post-refactor) | **qt/ui 74.45% lines / 53.97% branches → PASS** (70/40 و headroom 71/42) / 0 |
| `pytest -n 2 --dist loadscope --junitxml=...` کل suite | **تلاش ۳: 3229 passed, 1 skipped, 0 failed / 1323.80s / exit 0** (تلاشهای ۱ و ۲ در بخش ۱ افشا شد) |
| `git diff --check` | خالی / 0 |
| `out/performance.json` | SHA-256 بدون تغییر `273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64` |

### اعتبارسنجی محلیِ build frozen (Linux — شواهد محلی، نه شواهد ویندوز)

1. ساخت `libpython3.11.so.1.0` از **tarball منبع CPython v3.11.2 از `codeload.github.com`** با `--enable-shared` و نصب فقط در سیستم محلی (بدون تغییر مخزن) — چون مترجم سیستم Debian پیوستهایش را static میبندد و PyInstaller به فایل libpython نیاز دارد.
2. ماژولهای staticِ دبیان (مثل `_struct`) از build همان منبع + **zlib که از `madler/zlib` (codeload) با `-fPIC` ساخته و بهصورت دستی کامپایل شد**، از طریق `PROG_PROC_PYEXT_DIR` به spec تزریق شدند (شاخهٔ لینوکس-only؛ تست راه نشت مسیر مطلق به spec را میبندد).
3. **build موفق PyInstaller از دقیقاً همان spec** (`Build complete!`، خروجی onedir ۲۳۲MB با چیدمان PyInstaller 6) و اجرای باینری frozen:
   - از دایرکتوری خنثی (قرارداد نسخهٔ نصبشده): **exit 0** با پیام `schema stamped at 0033: no migration scripts available (installed wheel)`;
   - از دایرکتوری مخزن (مسیر alembic با `migrations/env.py`): **exit 0**.
   - دو باگ واقعیِ همین validation قبل از CI پیدا و رفع شدند: نبود `logging.config` در bundle (hiddenimport) و شکستِ تمیزِ exit code بهجای دیالوگ (که خودِ قرارداد smoke است).
- **شفافیت:** اینها شواهد **محلی لینوکس**اند؛ شاهد ویندوز، job جدید CI روی همان SHA است. skipها PASS محسوب نمیشوند؛ هیچ timeout بهعنوان PASS گزارش نشد.

---

## ۴. وضعیت CI دقیق SHA نهایی

این سند پس از push نوشته/تکمیل میشود؛ شناسهٔ runها و شمارش چکها عمداً ادعا نشده. پس از push فقط با `git push origin arena/7d0bc413-prog-proc` (fast-forward، بدون force) و `git merge-base --is-ancestor`، سه workflow (`CI`، `CI Windows`، `CI Windows Installer`) روی همان SHA پیگیری و شواهد (jobهای installer، آرتیفکت `windows-installer-a1`، جمع چکها) بهصورت **comment همان commit در GitHub** ثبت خواهد شد (همان الگوی فازهای ۱ تا ۷). تا آن زمان وضعیت فاز ۸ **PARTIAL / CI-PENDING** است. اگر CI قرمز شود، همان SHA اصلاحی بعدی است؛ قرمز پنهان یا به PASS تبدیل نمیشود.

**افشای قرمزِ SHA اول:** اولین push (`1aa7f1fb435498c78d75de23aa05d449615d0a26`) با شکست `CI Windows Installer` (run `49811944065`، step «Build the one-folder application») مواجه شد: خط ثبت نسخهٔ ابزار در `build_windows.ps1` ماژول سطح بالای `pyinstaller_hooks_contrib` را import میکرد در حالی که آن distribution فایلهایش را زیر `PyInstaller/hooks/contrib` میگذارد (`ModuleNotFoundError`). رفع در SHA اصلاحی بعدی: ثبت نسخه با `importlib.metadata.version` (هر دو pin)، سختگیری بیشترِ smoke روی حذف میانبر بعد از uninstall، و مسیر `OutFile` NSIS با backslash — بدون هیچ تغییری در policy/آستانه/تستِ موجود. قرمز بودن `1aa7f1f` پنهان نمیشود و به PASS تبدیل نمیشود؛ «تأیید شده» فقط روی SHA سبزِ نهایی اعلام خواهد شد.

**افشای قرمزِ SHA دوم:** push دوم (`c1102e62a13363dc4b36350c7308a21386b0f089`) ثبت نسخه را سبز کرد و **build واقعی PyInstaller روی ویندوز کامل شد** (`Build complete!` — اولین اثبات واقعی build شدن همان spec روی runner)، اما assertion خروجیِ `build_windows.ps1` دنبال `README.md` در ریشهٔ bundle میگشت در حالی که چیدمان PyInstaller 6 فایلها را زیر `_internal/` میگذارد (`expected bundle file missing: README.md`). رفع: assertion به مسیر `_internal/` (چیدمان واقعیِ همان پین)، قفل شدن مسیر در تست متنی، و اصلاح عبارت «beside» در DEVELOPMENT_STATUS. runهای `CI`/`CI Windows` روی SHAهای اول و دوم توسط `cancel-in-progress` همین workflowها با push بعدی لغو شدند (نه شکست)؛ نتیجهٔ نهایی از SHA سبزِ نهایی گزارش میشود.

**افشای قرمزِ SHA سوم:** push سوم (`fab796dfccc84ae2b3104b61cedaf0b636baca04`) step build را سبز کرد (`build ok: dist/Prog-Proc/Prog-Proc.exe` — assertion `_internal` درست بود) اما `makensis` در `File /r "dist\Prog-Proc\*.*"` خطای `no files found` داد: makensis بهصورت پیشفرض cwd را به دایرکتوریِ اسکریپت عوض میکند (مستند NSIS: گزینهٔ `/NOCD` این تغییر را غیرفعال میکند) و مسیرهای نسبی به `packaging/` resolve شدند. رفع: `makensis /NOCD` + قفل در تست متنی.

**افشای قرمزِ SHA چهارم (`64d23c27498782a13384a036b16a6b6908835d6e`):** **`CI Windows Installer` برای اولین بار کاملاً سبز شد** (build → NSIS → نصب سکوت → `--smoke-test` exit 0 → حذف → آپلود آرتیفکت `windows-installer-a1` با شناسهٔ `17014820302` و حجم ۷۴٬۴۷۶٬۱۵۳ بایت، همهٔ گِرها سبز) اما `CI` (لینوکس) قرمز شد با دو دلیل افشا شده: (الف) **ریزشِ pinهای upstream** بین آخرین بررسی محلی و اجرای CI: `markdown-it-py 4.3.0→4.4.0` (audit) و در میانهٔ اجرا `mypy 2.4.1→2.5.0` (development/ui) — بازتولید با ابزار رسمی `tools/constraints.py` (سه فایل، هر کدوم ۲ خط؛ بدون تغییر بازه/policy؛ `mypy 2.5.0` محلی روی ۴۴ فایل `Success` و پنج `--check` سبز). (ب) پای `cp3.14` اصلاً PySide6 ندارد (۱۰۱ skipِ موجودِ Qt در همان اجرا) و تست subprocess تازهٔ `--smoke-test` از گِرِ در دسترسِ `qt_app` (که همان skip مشترکِ بقیهٔ تستهای Qt است) بیبهره بود؛ رفع با **استفادهٔ مجدد از همان fixture مشترک** — تست در همهٔ محیطهای دارای Qt اجرا و باید سبز باشد؛ این شرطِ محیطیِ موجودِ suite است، نه تضعیف تست. پای `CI Windows` روی همین SHA هنگام push بعدی لغو شد. رنگ نهایی از SHA بعدی گزارش میشود.

---

## ۵. دروازههای باقیمانده و محدودیت پذیرش

- **باقیماندهٔ B-007:** پذیرش فیزیکی نصب روی Windows 10/11 و ماشین تمیز، ساخت خودکار workspace پیشفرض در اولین اجرا، و پذیرش کل ردیف — **NOT RUN / NOT QUALIFIED / OWNER-GATED**.
- **باقیماندهٔ B-006:** پذیرش نهایی محتوای DOCX/PDF، قالبهای شرکتی — باز.
- **باز (بدون ادعا):** B-008 بهعنوان ردیف مستقل (فقط بند Python 3.11 داخل installer همین برش اجرا شد)، B-009 / PR #2 (پارک)، PR #9 (برچسب)، PostgreSQL، MinerU/OCR، پنج تصمیم مالک، دستورالعمل عملیاتی کنترلشده، محاسبات مهندسی فراتر از `npt.hours_rollup`، استفادهٔ میدانی.
- «تایید شده» فقط برای SHAs/آرتیفکتهایی بهکار میرود که صراحتاً واجد شرایط شدهاند؛ این سند خودش تا ثبت comment CI دقیق همان SHA نهایی **PARTIAL / CI-PENDING** است.
