# گزارش مأموریت تکمیل محصول مهندسی Prog-Proc — ۲۰۲۶-۱۰-۲۰ (UTC)

## حکم نهایی: `PARTIAL`

این مأموریت هنوز **DONE نیست**: دامنهٔ درخواستی فراتر از یک پیاده‌سازی است و شامل UX واقعی، اتصال بین ماژول‌ها، qualification مهندسی، دمو، CI دقیق روی SHA نهایی و گزارش موجودی جامع است. در این برش، NPT lifecycle و workflow محاسبه/ذخیره/بازیابی trajectory به‌طور واقعی گسترش یافته‌اند؛ محدودیت‌های روش، استانداردها، محیط و اعتبارسنجی پایین ثبت شده‌اند. تست سبز یا status «محاسبه شد» به‌تنهایی مجوز طراحی میدانی نیست.

> این گزارش در working tree شاخهٔ مجاز ساخته شده و تا زمان ثبت SHA نهایی/CI باید به‌روز شود. هیچ نتیجهٔ CI برای SHA تغییرات فعلی هنوز در این نسخه ادعا نشده است.

## ۱. محدودهٔ انجام‌شده در این برش

### NPT lifecycle مستقل و ممیزی‌پذیر

- migration افزایشی `0032` پس از `0031` ساخته شد؛ migration منتشرشدهٔ `0031` تغییر نکرده است. ستون اشاره‌گر به آخرین رویداد و جدول append-only با actor، reason، مبدأ/مقصد و زمان اضافه شد.
- vocabulary lifecycle فقط `UNKNOWN`, `OPEN`, `CLOSED` است و از confirmation/review (`CANDIDATE`, `CONFIRMED`, `REJECTED`) جدا باقی می‌ماند. مقدار قبلی/خالی، مدت، یا وضعیت تأیید برای استنتاج lifecycle به‌کار نمی‌رود.
- API/service، CLI و رابط موجود برای تغییر lifecycle و خواندن history توسعه یافتند؛ transition optimistic guard دارد، actor و reason الزامی‌اند، و DB در SQLite تغییر مستقیم status، vocabulary ناشناخته، transition نامعتبر و دست‌کاری/حذف تاریخچه را رد می‌کند.
- CLI snapshot، inventory استثناها، metadata migration و تست‌های قرارداد head به‌روز شد. آزمون‌ها direct DB assignment قبلی را با مسیر رسمی transition جایگزین می‌کنند.
- مرز: triggerهای ممیزی migration و `create_all` برای SQLite هستند؛ PostgreSQL و DBهای دیگر در این مأموریت qualify نشده‌اند. Actor string احراز هویت نیست.

### Trajectory / minimum-curvature

- قرارداد ورودی/خروجی محاسبه بازبینی شد: validation مقادیر finite و حدود station، MD غیرمنفی/افزایشی و unitهای پشتیبانی‌شده؛ dogleg پایدارتر در نزدیکی صفر؛ refuse برای جهت‌های تقریباً antiparallel؛ ضرایب DLS با 0.3048 m/ft و 30.48 m/100 ft.
- خروجی `RELATIVE` یا `ABSOLUTE` است. Absolute نیازمند tie-in کامل (TVD/Northing/Easting)، unit، datum، north reference و coordinate reference/CRS اعلام‌شده است. Tie-in از m/ft تبدیل می‌شود؛ خروجی و ورودی ذخیره می‌شوند.
- نتیجهٔ نسخه‌دار `survey.minimum_curvature` در `calculation` ذخیره می‌شود: input snapshot بازپخش‌پذیر، خروجی per-station، فرض‌ها/هشدارها، qualification و provenance. از `SurveyRun` station IDs و original source row values/status/document/version/locator حفظ می‌شوند و run/station membership بررسی می‌شود. CSVها SHA-256 و شمارهٔ سطر ثبت می‌کنند.
- صفحهٔ Qt trajectory دارای مسیر ورود/ویرایش/import، validation، تأیید صریح اجرای actorدار، tie-in و metadata coordinate، run از SurveyRun، persist، history، بازکردن نتیجهٔ ذخیره‌شده و export JSON شده است. تست Qt مربوطه اضافه شده، اما در این محیط **SKIPPED** است چون PySide6 نصب نیست.
- همهٔ خروجی‌ها `NOT_QUALIFIED` هستند. روش صرفاً درون‌یابی هندسی minimum-curvature است. این پیاده‌سازی ادعای تبعیت از یک استاندارد کنترل‌شده/نسخه‌دار، verification مستقل مورد تأیید مالک، عدم‌قطعیت/ISCWSA، anti-collision/separation factor، toolface، تحلیل قابلیت حفاری یا fitness for field design ندارد. Tie-in دستی source-verified محسوب نمی‌شود و با warning/provenance جداگانه علامت می‌خورد.

## ۲. شواهد آزمون و بررسی

### محلی

- `ruff check .`: موفق؛ `ruff format --check .`: موفق، ۵۲۸ فایل فرمت‌شده/بدون نیاز به تغییر.
- `python -m mypy`: موفق، ۴۴ فایل source، بدون issue.
- `compileall` روی `src tests migrations tools`: موفق.
- `alembic heads`: دقیقاً `0032 (head)`؛ `METADATA_REVISION=0032`.
- `tools/constraints.py --set runtime|development|ui|build|audit --check`: هر پنج set up-to-date.
- CLI surface و exception inventory check پس از regeneration موفق؛ `git diff --check` موفق.
- آزمون تمام فایل‌های `test_migration*.py`: `87 passed` (پس از اضافه‌شدن trigger ممیزی `0032`). آزمون متمرکز شامل migration `0031/0032`، NPT CLI/roll-up، trajectory service/unit، exception inventory و CLI snapshot: `52 passed`. این دو فرمان overlap دارند و جمع‌شان تعداد یکتای کل تست‌ها نیست.
- Full suite اولِ serial پس از ۳۰ دقیقه در حدود ۵۵٪ timeout شد (نه pass کامل بود نه failure). اجرای موازی اولیه به ۱۰۰٪ رسید اما سه snapshot failure داشت: inventory شماره‌خط استثنا کهنه و CLI snapshot قدیمی پس از اضافه‌شدن دو command. هر دو snapshot با ابزار رسمی repo بازتولید شدند؛ تست‌های مرتبط سبز شدند.
- اجرای نهایی محلی پس از آخرین تغییرات: `/tmp/progproc-check-venv/bin/pytest -n 4 -q` با exit code 0 و progress تا 100%. جمع‌آوری جداگانه `--collect-only` تعداد `3,130` تست در `203` فایل نشان داد. خروجی quiet شمار دقیق skipها را ثبت نکرد؛ دست‌کم `tests/ui/test_trajectory_page.py` به‌طور مستقل 1 skipped است چون `PySide6` در host نیست. این شاهد محلی روی working tree، نه exact-SHA CI است.
- UI test محلی: `tests/ui/test_trajectory_page.py` به علت نبود `PySide6` skip شد. PySide6 rendering/Qt interaction در این host آزمایش نشده است.

### GitHub CI (baseline پیش از این working tree)

- شاخهٔ مجاز: `arena/5957b76d-prog-proc`; baseline commit: `5543a2635bdb8f45146bb71431467354de21b829`.
- remote شاخه همان baseline بود؛ `main` روی `85122e1a98087db4495b820a9a0ffae9009b7819` باقی ماند.
- `out/performance.json` با SHA-1 blob `df63b57fb2a3ff6c78ee7d974d62e074cd303601` ثابت بود.
- CI قبلی برای SHA baseline `5543a2635bdb8f45146bb71431467354de21b829`: Linux run `46647106924` شکست داشت؛ Linux CPython 3.11 pin-resolution check شکست خورد و pytest اجرا نشد، Linux CPython 3.14 full suite و Ubuntu 26.04 Qt shard 0 نیز failure داشتند؛ Qt workbench shard و clean-install smoke موفق بودند. Windows run `46647107027` اکنون completed/failure است: Windows PowerShell 5.1/7 run-card tests، Windows CPython 3.11/3.14 full suite و attribution report failed؛ Windows Qt/offscreen و clean-install smoke jobs موفق بودند. در baseline run-card انتظار `0030` با metadata `0031` ناسازگار بود؛ این worktree مقدار جاری را به `0032` رسانده است. Log ZIPها از `gh run view --log-failed` به‌علت redirect به `results-receiver.actions.githubusercontent.com` و EOF قابل بازیابی نبودند؛ بنابراین علت شکست‌های دیگر را بدون log قطعی نمی‌دانم. این نتایج SHA baseline هستند، نه شواهد SHA نهایی.
- constraints regenerate شدند؛ هر پنج `--check` محلی موفق شدند. باید CI جدید پس از commit/push روی SHA نهایی بررسی شود. Windows PowerShell 5.1/7، Ubuntu 24.04/26.04، CPython 3.11/3.14، Qt shards و reconciliation جداگانه گزارش می‌شوند؛ تا آن زمان هیچ‌کدام برای SHA جاری pass شمرده نمی‌شوند.

## ۳. فایل‌های اصلی تغییرکرده

- NPT lifecycle: migration `migrations/versions/20261020_0032_npt_lifecycle_audit.py`; مدل/trigger `src/drilling_intelligence/database/models.py`; operations service/repository؛ CLI و UI controller/main window؛ تست migration و CLI.
- Trajectory: `src/drilling_intelligence/engineering/trajectory.py`, `engineering/service.py`, `ui/trajectory_page.py`; unit، source-lineage integration و UI acceptance test.
- Snapshot/source inventory: `tests/snapshots/cli_surface.txt`, `docs/exception_inventory.md`.
- Canonical capability docs: `docs/PRODUCT_CAPABILITY.md`, `docs/ENGINEERING_PROGRAM_PROCEDURE_MASTER_PLAN.md`؛ گزارش حاضر.
- dependency constraints: پنج فایل `constraints/*.txt` مطابق resolver محلی بازتولید شدند. Run-card ویندوز `docs/WINDOWS_ACCEPTANCE_RUN_CARD.ps1` نیز از revision قدیمی `0030` به `0032` همگام شد؛ PowerShell 5.1/7 در host لینوکس نصب نبود و محلی اجرا نشد.

## ۴. موارد حل‌نشدهٔ مأموریت وسیع‌تر

1. پایان/تأیید full-suite و CI exact-SHA نهایی؛ اجرای Windows PowerShell 5.1/7 و UI در runner واقعی و رسیدگی به تمام شکست‌های مربوطه.
2. دمو end-to-end قابل اجرا و مشخص (well → survey → trajectory → program/procedure linkage → DDR/NPT → lineage/export) و پذیرش بصری روی Qt/Windows؛ این برش دمو تولید نکرد.
3. کامل‌کردن Save/reopen عمومی trajectory با user acceptance واقعی، صرفاً تست service و صفحهٔ Qt؛ تأیید اجرای UI هنوز لازم است.
4. qualification مهندسی مالک‌دار برای trajectory، controlled reference/version، independent verification و policy مختص coordinate/north/datum. عدم‌قطعیت و anti-collision هنوز پیاده نشده‌اند.
5. اتصال cross-module قابل‌استفاده از نتیجهٔ trajectory به Program/Procedure و بررسی اثر تغییر survey بر محاسبات قبلی؛ stale-dependency/impact workflow این برش کامل نشده است.
6. توسعه/qualification مهندسی Mud Program، hydraulics، BHA/Bit design، casing design، cementing calculations، well control/HSE decision support، cost/AFE، offsets، exchange و grounded AI انجام نشده است. دادهٔ source/extracted برابر design/approval نیست.
7. `STEP_PLACEHOLDER` در Procedure generator قبلی همچنان مانع تلقی آن به‌عنوان رویهٔ مهندسی قابل‌اجراست؛ مالک/مرجع/authority نباید جعل شود.
8. PostgreSQL parity، multi-user/authentication، approvals واقعی و safety/security authority در این مأموریت certify نشده‌اند.
9. اسناد capability قدیمی حاوی snapshotهای تاریخی‌اند؛ update فعلی فقط وضعیت NPT و trajectory را supersede می‌کند. ممیزی source-level جامع برای تمام ماژول‌ها و inventory مو به مو باقی است.

## ۵. وضعیت تحویل

- Branch restriction رعایت شده؛ هیچ تغییر روی `main` انجام نشده و هیچ force-push/reset مخرب انجام نشده است.
- وضعیت remote، blob محافظت‌شده و `main` در preflight این دور بازبینی شد؛ پس از push باید بار دیگر بررسی شود.
- این گزارش تا ثبت نتیجهٔ full suite، commit SHA، push، و CI exact-SHA نهایی موقت است.
- طبقه‌بندی کنونی `PARTIAL` است، نه `DONE`. اگر full suite یا CI شکست/ناقص بماند، همان‌طور صریح گزارش می‌شود؛ هیچ test skip به‌عنوان pass ثبت نمی‌شود.
