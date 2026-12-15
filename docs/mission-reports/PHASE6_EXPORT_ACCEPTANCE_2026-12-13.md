# Prog-Proc — فاز ۶: پذیرش خروجی سند تأییدشده (برش محدود B-006 / PR #10 «Export hardening»)

**تاریخ:** 2026-12-13 (زمان محلی کاربر)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA فاز ۵ تأییدشده:** `939db3ce23d002c05a8f1c452fbca041f9ef14f6`<br>
**SHA فاز ۴ تأییدشده:** `cff6ee81f9043900ccf7b675db6a9303b76e4ce1`<br>
**SHA نهایی فاز ۶:** پس از push، در comment همان commit روی GitHub ثبت میشود؛ داخل commit ادعا نمیشود.<br>
**وضعیت این سند:** **PARTIAL / CI-PENDING** — پیادهسازی و کنترلهای محلی انجام شدهاند؛ «تأیید شده» فقط پس از CI دقیق همان SHA نهایی Linux + Windows اعلام خواهد شد.<br>
**دستور مالک:** «اوکی ادامه بده». تفویض اختیار قبلی («من تایید رو بخودت سپردم») و دستور «همه کارها رو در گیت هابم انجام بده» پابرجاست؛ درخواست تأیید مجدد نشد، از Google Drive یا ذخیرهساز خارجی استفاده نشد، و تصمیم مالک تازهای دریافت نشد.

---

## ۱. محدودهٔ مصوب و تصمیم اجرایی

منبع محدوده: `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` — Fix ردیف **B-006** (مسیر خروجی سند تأییدشده) بههمراه ردیف **PR #10 «Export hardening»** همان سند (cover page، جدول revision/approval، source register، واترمارک draft، خروجی artifact در CI). فاز ۶ یک **برش محدود و قابل اتمام** است، نه پذیرش کل B-006 یا کل محصول. توجه: «PR #9» فقط یک برچسب محدوده در سند audit است و object واقعی روی GitHub ندارد؛ هیچ PR جدیدی باز/بسته/push نشد و شواهد در comment همان commit ثبت میشود.

**شامل این برش:**

- **تست پذیرش مسیر APPROVED** — فایل جدید `tests/integration/test_export_approved_acceptance.py` (۶ تست): Program نمونهٔ تأییدشده و Procedure لینکشدهٔ تأییدشده (`program_link.link_status == "LINKED"`) هرکدام در **چهار فرمت JSON/HTML/DOCX/PDF** در workspace موقت؛ حضور انتساب `approver`/`reviewer` با برچسب «declared attribution, not authentication»؛ نبودِ واترمارک `DRAFT - NOT APPROVED` روی خروجی تأییدشده و `watermarked_draft is False`؛ حفظ قانون no-clobber برای خروجی تأییدشده؛ و staging بازرسی از طریق `PROG_PROC_EXPORT_SMOKE_DIR` (۸ فایل، جادوی `PK` برای DOCX و `%PDF-` برای PDF) — بدون آن متغیر، همهچیز داخل `tmp_path` میماند و اجرای محلی side-effect ندارد.
- **`export.py`** — فیلدهای انتساب مسیر تأییدشده در payload: Program با `approver/approved_at/reviewer/provenance`، Procedure با `author` (از `created_by`)، `approver` (از `approved_by`)، `approved_at/reviewer/provenance`؛ **source register** (`source_register`) از provenance ثبتشدهٔ رکورد/بخش/گام/هدف — فقط فیلدهای ذخیرهشده، بدون استناد جعلی — **پیش از** `_redact_paths` ساخته میشود تا خروجی redacted مسیرهای محلی را مثل بقیهٔ بخشها ماسک کند؛ رندر در هر چهار فرمت (HTML با `<ol>` یا «No external sources recorded.»، DOCX با جدول، PDF با سطرهای register)؛ **صفحهٔ cover در DOCX** با `doc.add_page_break()` و **جدول کنترل ۱۲ سطری** (شامل Revision label، Prepared by، Checked by، Approved by، Approved at، Decision note)؛ **صفحهٔ cover در PDF** با تابع `_pdf_cover_lines` و شروع بدنه از صفحهٔ تازه از طریق `place()` + `_pdf_flow_lines(include_header=False)`. واترمارک draft برای رکوردهای DRAFT بدون تغییر حفظ شد.
- **CI افزایشی** — فقط یک job تازهٔ `export-smoke` در `.github/workflows/ci-windows.yml` (windows-2022، timeout 45 دقیقه): نصب `.[dev]` با همان constraintهای موجود، اجرای همان فایل پذیرش با `PROG_PROC_EXPORT_SMOKE_DIR` که خروجیها را به `out/windows-acceptance/export-smoke` هدایت میکند، ادعاى `≥ 8` فایل staged، انتشار listing در step summary، آپلود artifact با SHA پین‌شدهٔ `upload-artifact` که بقیهٔ فایلها هم استفاده میکنند، و بررسی `git diff --check` + `git status --porcelain` برای تمیزبودن working tree. **هیچ job، gate، آستانه یا policy موجودی دست نخورد**؛ contract/reporting testهای CI روی همین ویرایش سبز شدند.

**خارج/باز (صادقانه، بدون ادعا):**

- کلیدهای `table_of_contents` و `section_page_breaks` (صفحهگذاری حروفی A–Q) در `PROFESSIONAL_*_EXPORT_LAYOUT` (فاز ۴) هنوز پیادهسازی نشدهاند — **عمداً خارج از این برش** و باقیمانده اعلام میشوند؛
- پذیرش کل B-006 (کامل بودن محصول)، پذیرش نهایی محتوای DOCX/PDF، قالبهای شرکتی، دستورالعمل عملیاتی کنترلشده، محاسبات مهندسی فراتر از `npt.hours_rollup`، B-007 نصب‌کننده، B-008، پذیرش فیزیکی Windows 10/11، PostgreSQL، MinerU/OCR، پنج تصمیم مالک، و استفادهٔ میدانی؛
- **بدون تغییر:** schema/migration، بازه/policy وابستگیها، آستانهٔ coverage، هویت بسته، هیچ gate/job موجود در CI (جز job افزایشی بالا)، و `out/performance.json` (هش محافظتشده).

همهٔ تحویلها در مخزن GitHub انجام شد؛ شواهد نهایی CI فاز ۶ نیز پس از push بهصورت comment همان commit در GitHub ثبت میشود.

---

## ۲. فایلهای تغییرکرده / اضافهشده

| فایل | تغییر |
|---|---|
| `src/drilling_intelligence/engineering/export.py` | فیلدهای انتساب مسیر تأییدشده، `source_register` (پیش از redaction)، رندر register در HTML/DOCX/PDF، جدول کنترل ۱۲ سطری + page break در DOCX، `_pdf_cover_lines` + شروع بدنه از صفحهٔ تازه در PDF. |
| `.github/workflows/ci-windows.yml` | فقط job افزایشی `export-smoke` (+۶۷ خط): staging، ادعاى ≥۸ فایل، آپلود artifact پین‌شده، بررسی تمیزبودن working tree. |
| `tests/integration/test_export_approved_acceptance.py` | فایل جدید؛ ۶ تست پذیرش مسیر APPROVED برای Program و Procedure لینکشده در۴ فرمت + no-clobber + staging. |
| `DEVELOPMENT_STATUS.md`, `README.md`, `docs/PRODUCT_CAPABILITY.md`, `docs/ENGINEERING_PROGRAM_PROCEDURE_MASTER_PLAN.md`, `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` | الحاقیهٔ تاریخدار فاز ۶؛ اسناد تاریخی حذف یا بازنویسی نشدند. |
| `docs/exception_inventory.md` | فقط با ابزار رسمی `tools/exception_review.py --markdown ...` بازتولید شد چون جابهجایی خطوطِ `export.py` شمارهٔ یک هندلر را عوض کرد (675→862)؛ تعداد هندلرها بدون تغییر (۱۸۳) و `--check` سبز ماند. |
| `docs/mission-reports/PHASE6_EXPORT_ACCEPTANCE_2026-12-13.md` | همین گزارش (پیش از push، PARTIAL / CI-PENDING). |

---

## ۳. کنترلهای محلی

محیط محلی Linux فاقد کتابخانههای بومی Qt/OpenGL است. فقط در `/tmp/phase6venv` (نصب editable از `constraints/ui.txt` بهعلاوهٔ `pytest-xdist` و `pyyaml`) و `/tmp/phase6shims` (چهار stub نسخه‌دار تشخیصی `libGL.so.1` / `libEGL.so.1` / `libdbus-1.so.3` با نسخهٔ `LIBDBUS_1_3` / `libxkbcommon.so.0` با نسخهٔ `V_0.5.0` — فقط برای import کردن PySide6 در این ماشین) ابزار ساخته شد؛ هیچ فایل، pin، policy یا وابستگی مخزن تغییر نکرد و این stubها شواهد CI یا پذیرش Windows نیستند. متغیرهای `QT_QPA_PLATFORM=offscreen`, `QT_OPENGL=software`, `LD_LIBRARY_PATH` فقط برای همان اجراها تنظیم شدند.

| دستور | نتیجه / exit |
|---|---|
| `ruff check .` | `All checks passed!` / 0 |
| `ruff format --check .` | `568 files already formatted` / 0 |
| `mypy` | `Success: no issues found in 44 source files` / 0 |
| `compileall -q src tests migrations tools` | exit 0 |
| `tools/constraints.py --set <set> --check` برای پنج set (`development`, `build`, `ui`, `audit`, `runtime`) | هر پنج تا `is up to date`؛ این فاز هیچ بازتولیدی لازم نداشت / 0 |
| `alembic heads` | `0033 (head)` / 0 |
| `tools/dependency_audit.py` با `pip-audit` نصبشده در venv جداگانه از `constraints/audit.txt` | `outcome: clean`, `findings: 0` برای `runtime`/`ui` / 0 |
| `tools/exception_review.py --check` | `183 broad handlers, every suppression documented` / 0 |
| تستهای هدفمند: contract + reporting + pilot + پذیرش + قالبهای export | **60 passed / 0 failed / 0 skipped** / 0 |
| تستهای export گسترده: قالبها + e2e matrix + پذیرش | **49 passed / 0 failed / 0 skipped** / 0 |
| فایل پذیرش بهتنهایی (پس از افزودن ۲ تست register/cover) | **6 passed / 0 failed / 0 skipped** / 0 |
| contract + reporting پس از ویرایش نهایی job (`--junitxml` نقل‌قولشده) و `yaml.safe_load` | **26 passed / 0 failed** و `YAML_OK` / 0 |
| `tests/ui` کامل (offscreen Qt) | **69 passed / 0 skipped** / 0 |
| `pytest -q tests/unit/test_exception_policy.py` پس از بازتولید inventory | **9 passed / 0 failed** / 0 |
| `pytest -c pyproject.toml -ra -n 2 --dist loadscope` کل suite — **تلاش اول** | یک شکست: `test_the_inventory_on_disk_matches_the_tree` بهدلیل خطای drift شمارهخط inventory پس از +۱۸۷ خط `export.py` (exit 1)؛ پنهان نشد و با بازتولید رسمی اصلاح شد |
| `pytest -c pyproject.toml -ra -n 2 --dist loadscope` کل suite — **تلاش دوم (پس از اصلاح)** | exit **0** و بدون هیچ FAILED؛ اما `-q` اضافیِ من روی `-q` داخل `addopts` برابر `-qq` شد و خط جمعِ «N passed» را خاموش کرد — گزارش دقیق از تلاش سوم گرفته شد |
| `pytest -n 2 --dist loadscope --junitxml=...` کل suite — **تلاش سوم (نهایی)** | **3211 passed / 1 skipped / 0 failed / 0 error / 53 warnings در 1468.95s** / exit 0؛ صلیب-بررسی JUnit: `tests=3212, failures=0, errors=0, skipped=1`؛ اختلاف +۶ نسبت به فاز ۵ = همان ۶ تست پذیرش جدید؛ تنها skip شناختهشده PostgreSQL است و PASS محسوب نمیشود |
| gate coverage لایهٔ Qt/UI (selection + `qt_coverage_gate.py`) | selection: **214 passed / 0 failed در 142.78s**؛ `qt/ui` **74.94% lines / 54.31% branches**؛ gate 70/40 و headroom 71/42 **PASS** (`qt_coverage_gate: PASS`, exit 0) |
| `git diff --check` | خالی / 0 |
| `out/performance.json` | SHA-256 بدون تغییر `273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64` |

شفافیت: تنها skip شناختهشدهٔ suite مربوط به PostgreSQL است (`SQLite is the only currently qualified backend`) و **PASS محسوب نمیشود**. شواهد نهایی Qt/Windows و Linux از CI دقیق SHA گرفته خواهد شد. هیچ تستی تضعیف، حذف، skip، xfail یا retry-suppress نشد؛ هیچ timeout بهعنوان PASS گزارش نشد.

---

## ۴. وضعیت CI دقیق SHA نهایی

این سند پیش از push نهایی نوشته شد؛ بنابراین شناسهٔ runها، شمارش چکها و SHA نهایی عمداً در اینجا ادعا نشده است. پس از push فقط با `git push origin arena/7d0bc413-prog-proc` (fast-forward، بدون force-push) و پس از بررسی `git merge-base --isancestor`، CI دقیق Linux و Windows همان SHA پیگیری میشود و نتیجه — از جمله job تازهٔ `export-smoke` و artifactهای آپلودشده — بهصورت **comment همان commit در GitHub** ثبت خواهد شد (همان الگوی فازهای ۱ تا ۵). تا آن زمان وضعیت فاز ۶ **PARTIAL / CI-PENDING** است. اگر CI دقیق همان SHA قرمز شود، همان SHA اصلاحی بعدی است؛ SHA قرمز پنهان یا به PASS تبدیل نمیشود.

---

## ۵. دروازههای باقیمانده و محدودیت پذیرش

- **باقیماندهٔ PR #10:** جدول محتوا (TOC) و صفحهگذاری حروفی A–Q در خروجی DOCX/PDF — پیادهسازی نشده، در این برش ادعا نمیشود.
- **باقیماندهٔ B-006:** پذیرش محتوای نهایی سند توسط مالک/مهندس، قالبهای شرکتی، و پذیرش فیزیکی Windows 10/11 (اجرای واقعی روی ایستگاه کاری) — همگی **NOT RUN / NOT QUALIFIED / OWNER-GATED**.
- **باز (بدون ادعا):** B-007 نصب‌کننده، B-008 pin کردن runtime، B-009، PR #2، PostgreSQL، MinerU/OCR، پنج تصمیم مالک، دستورالعمل عملیاتی کنترلشده، محاسبات مهندسی فراتر از `npt.hours_rollup`، و استفادهٔ میدانی.
- «تایید شده» فقط برای SHAs/آرتیفکتهایی بهکار میرود که صراحتاً واجد شرایط شدهاند؛ این سند خودش تا ثبت comment CI دقیق همان SHA نهایی **PARTIAL / CI-PENDING** است.
