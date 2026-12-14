# Prog-Proc — فاز ۲: پوستهٔ متمرکز Program/Procedure (پیادهسازی و کنترل محلی)

**تاریخ:** 2026-12-13 (UTC)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA مبنای شاخه / والد:** `d601b016...` (نوک شاخهٔ مادر `arena/5957b76d-prog-proc`)<br>
**SHA آغاز فاز ۲ / فاز ۱ تأییدشده:** `2784beb88c131fb400f6ca28b864337a60591211`<br>
**SHA پایانی فاز ۲:** پس از push نهایی در `PHASE2_FINAL_CI_2026-12-13.md` ثبت می‌شود.<br>
**وضعیت این سند:** **PARTIAL / CI-PENDING** — پیادهسازی و کنترل‌های محلی انجام شده‌اند؛ «تأیید شده» فقط پس از CI دقیق همان SHA نهایی Linux + Windows اعلام خواهد شد.<br>
**تفویض اختیار:** مالک صریحاً گفت «فاز دو رو شروع کن / من تایید رو بخودت سپردم / باید تایید شده بهم بدی». بنابراین برای اجرای فاز ۲ در محدودهٔ مصوب، درخواست تأیید مجدد نشد.

---

## ۱. محدودهٔ مصوب و تصمیم اجرایی

منبع محدوده: `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` مورد `B-003` / PR #6 و ردیف ۳ زنجیرهٔ تحویل فعال در `DEVELOPMENT_STATUS.md`. فاز ۲ فقط **مرز ناوبری پوستهٔ پیش‌فرض v1** را تغییر می‌دهد:

- لانچر `prog-proc-ui` اکنون `MainWindow(navigation_mode="focused")` می‌سازد.
- حالت `focused` فقط برچسب‌های مصوب Program/Procedure را نشان می‌دهد: `Well Workspace`، `Intake`، `Document Center`، `Source Extraction`، `Program Builder`، `Procedure Builder`، `Template Library`، `Import & Export`، `Evidence`، `History`.
- برچسب‌های خارج از محدوده شامل DDR / Batch DDR / Survey / Trajectory / Mud / Daily DDR / NPT / Engineering Modules / Analytics / Search / AI Copilot / Decision / Comparison / Report / Sections / Records / Conflicts / Relations / Calculations / Overview از ناوبری پیش‌فرض پنهان‌اند.
- **هیچ صفحه‌ای حذف نشد:** همهٔ صفحات همچنان ساخته و قابل import و آزمون‌اند؛ `pages.count()` برابر طول ناوبری کامل باقی می‌ماند. ردیف‌های حالت متمرکز اندیس واقعی صفحهٔ خود را در `Qt.ItemDataRole.UserRole` نگه می‌دارند تا هوک‌های قدیمی refresh به‌درستی کار کنند.
- ساخت مستقیم `MainWindow()` همچنان حالت تاریخی `full` دارد؛ تست‌های workbench و صفحات قدیمی بدون تغییر به همان ناوبری کامل دسترسی دارند.
- حالت ناشناخته پیش از ساخت پنجره با `ValueError` رد می‌شود.

اقدامات **انجام نشده**: حذف/تغییر نام کد یا بستهٔ Python، تغییر policy وابستگی‌ها، تغییر schema/migration، تغییر workflow یا آستانهٔ CI، تغییر PR #6، ساخت PR جدید، push به `main`، force-push، تعویض شاخه، و تضعیف skip/coverage. `out/performance.json` دست‌نخورده باقی ماند (پیشوند SHA-256 محافظت‌شده: `273e5038...`).

---

## ۲. فایل‌های تغییر‌کرده

| فایل | تغییر |
|---|---|
| `src/drilling_intelligence/ui/main_window.py` | حالتهای `focused` / `full`، ثابت `FOCUSED_NAVIGATION`، تابع `_navigation_labels_for_mode`، نگهداری اندیس واقعی صفحه در هر ردیف، ویژگی `navigation_mode`، متد `visible_navigation_labels()` و بهروزرسانی `_navigation_changed` بر اساس برچسب/اندیس ذخیرهشده. |
| `src/drilling_intelligence/ui/app.py` | واردکردن `FOCUSED_NAVIGATION_MODE` و ارسال `navigation_mode=FOCUSED_NAVIGATION_MODE` به `MainWindow`؛ واردسازی Qt همچنان تنها در مسیر اجرای واقعی دسکتاپ انجام می‌شود. |
| `tests/ui/test_focused_prog_proc_shell.py` | تست واقعی offscreen Qt: برچسبها، نگاشت ردیف به صفحهٔ واقعی، پیش‌فرض کامل در ساخت مستقیم، و رد حالت ناشناخته. |
| `tests/unit/test_focused_navigation_policy.py` | تست سیاست ایستا با AST، بدون import کردن Qt: زیرمجموعه بودن برچسبها، حذف برچسب‌های منجمدشده، ارسال حالت متمرکز توسط لانچر، و پایداری ثابتها. |
| `tests/ui/test_prog_proc_launcher.py` | شواهد subprocess لانچر شامل حالت ناوبری و فهرست برچسبها؛ assert حالت `focused`، فهرست دقیق، پنهانبودن DDR/Mud/Trajectory/AI Copilot، و خاتمهٔ تولیدی `exit=0`. |
| `tests/unit/test_prog_proc_product_identity.py` | ماژول mock شدهٔ `main_window` ثابت `FOCUSED_NAVIGATION_MODE` را فراهم می‌کند و فراخوانی `MainWindow(..., navigation_mode="focused")` بررسی می‌شود. |
| `docs/exception_inventory.md` | فقط شمارهٔ خط‌های `main_window.py` با ابزار رسمی `tools/exception_review.py --markdown ...` بهروز شد؛ ۱۸۰ هندلر بدون تغییر معنا. |
| `DEVELOPMENT_STATUS.md`, `README.md`, `docs/PRODUCT_OVERVIEW.md`, `docs/PRODUCT_CAPABILITY.md`, `docs/PRODUCT_DECISIONS_REQUIRED.md` | الحاقیهٔ جاری فاز ۲؛ اسناد/وضعیت‌های تاریخی فاز ۱ پاک نشدند، بلکه بهعنوان شواهد dated حفظ و با نتیجهٔ نهایی فاز ۱ تکمیل شدند. |
| `docs/mission-reports/PHASE1_FINAL_CI_2026-12-13.md` | گزارش نهایی CI فاز ۱ که پیشتر عمداً untracked مانده بود، اکنون بدون force-push و در commit فاز ۲ بهعنوان سند تاریخی ثبت شد. SHA فاز ۱ همچنان همان `2784beb...` باقی ماند. |

---

## ۳. کنترل‌های محلی

محیط محلی Linux فاقد کتابخانه‌های بومی Qt/OpenGL بود. برای اجرای تست‌های UI، فقط در `/tmp/phase2venv` و `/tmp/phase2shims` یک venv و stubهای تشخیصی ساخته شد؛ هیچ فایل، pin، policy یا وابستگی مخزن تغییر نکرد. متغیر‌های `QT_QPA_PLATFORM=offscreen`, `LD_LIBRARY_PATH`, `QT_OPENGL=software` فقط برای همان اجراها تنظیم شدند. شواهد CI روی Windows/Linux جداگانه و دقیقِ SHA نهایی خواهد بود.

| دستور | نتیجه / exit |
|---|---|
| `python -m ruff check .` | `All checks passed!` / 0 |
| `python -m ruff format --check .` | `556 files already formatted` / 0 |
| `python -m mypy --no-incremental` | `Success: no issues found in 44 source files` / 0 |
| `python -m compileall -q src tests migrations tools` | exit 0 |
| `python tools/constraints.py --set <set> --check` برای `runtime, development, ui, build, audit` | پنج set «up to date» / 0 |
| `python -m alembic heads` | `0033 (head)` / 0 |
| `python tools/dependency_audit.py ...` | `outcome: clean`, `findings: []` / 0 |
| `pytest ...` هدفمند (فایل‌های جدید/تغییر‌کرده + `test_authoring_pages.py`) | `35 passed` / 0 |
| `pytest -q tests/ui` | `66 passed, 52 warnings` / 0 |
| `pytest -q tests/unit/test_exception_policy.py tests/unit/test_report_integrity.py` پس از رفع محیط | `14 passed` / 0 |
| `git fetch --unshallow --no-tags origin` | خروج از حالت shallow / 0 |
| `git diff --check` | خالی / 0 |
| `pytest -c pyproject.toml -ra -n 2 --dist loadscope` (کل suite، پس از رفع محیط) | **3178 passed / 1 skipped / 0 failed / 53 warnings در 1346.15s** / exit 0 |

اولین اجرای کامل xdist پیش از `git fetch --unshallow` و بازتولید inventory، دو شکست محیطی/تولیدی داشت: `test_the_inventory_on_disk_matches_the_tree` به‌دلیل شماره‌خط‌های قدیمی `main_window.py` و `test_an_absent_sha_that_is_not_pre_boundary_fails_even_in_a_shallow_clone` به‌دلیل clone کمعمق. اینها با ابزار رسمی مخزن و unshallow رفع شدند؛ تست‌ها تضعیف نشدند. سپس یک اجرای تشخیصی با `-n 4` چهار شکست وابسته به بار/زمانبندی نشان داد (دو deadline کمی بالاتر از ۳ ثانیه، یک timeout subprocess، و crash یک worker)؛ همان چهار تست به‌همراه تست‌های integrity در اجرای جداگانه **18 passed** شدند و اجرای کامل با `-n 2` بالا کاملاً سبز شد. تنها skip اجرای کامل، PostgreSQL `NOT QUALIFIED` است و به PASS تبدیل نشد.

---

## ۴. وضعیت CI دقیق SHA نهایی

این سند پیش از push نهایی نوشته شد؛ بنابراین شناسهٔ run‌ها و شمارش چک‌ها عمداً اینجا ادعا نشده است. گزارش جداگانهٔ [`PHASE2_FINAL_CI_2026-12-13.md`](PHASE2_FINAL_CI_2026-12-13.md) پس از push، SHA نهایی، SHA از راه دور، run‌های Linux/Windows، شمارش تست‌ها و skip‌ها، و نتیجهٔ «تأیید شده / PARTIAL» را فقط بر اساس `head_sha` همان commit ثبت خواهد کرد. تا آن زمان وضعیت فاز ۲ **PARTIAL / CI-PENDING** است.

---

## ۵. دروازه‌های باقی‌مانده و محدودیت پذیرش

| دروازه | وضعیت |
|---|---|
| پیادهسازی ناوبری متمرکز، تست UI، importپذیری کد قدیمی | **DONE — محلی**؛ CI نهایی در انتظار |
| CI دقیق SHA نهایی Linux + Windows | **CI-PENDING** |
| Windows 10/11 فیزیکی، نصب/اجرا/ارتقا/حذف installer، clean-machine RC | **NOT RUN / فاز ۵ / OWNER-GATED** |
| PostgreSQL | **NOT QUALIFIED**؛ تنها SQLite واجد شرایط است |
| MinerU/OCR با استنتاج واقعی و ground truth معتبر | **NOT RUN / NOT QUALIFIED** |
| تصمیم‌های پنج‌گانهٔ مالک، محاسبات مهندسی فراتر از `npt.hours_rollup`، مجوز استفادهٔ میدانی | **OWNER-GATED / بدون تغییر** |
| خطای تاریخی `0xC0000005` | محدود و مستند باقی ماند؛ شواهد فاز ۱ روی `2784beb...` سبز بود، ولی جای پذیرش فیزیکی را نمیگیرد |

حالت متمرکز فقط **پنهانسازی ناوبری پیش‌فرض** است، نه حذف قابلیت، نه تأیید فنی گردشکار Program/Procedure، نه export کنترلشده، و نه مجوز استفادهٔ میدانی.
