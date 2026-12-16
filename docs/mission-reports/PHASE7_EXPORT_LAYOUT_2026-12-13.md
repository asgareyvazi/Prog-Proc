# Prog-Proc — فاز ۷: تکمیل layout خروجی (TOC، صفحهگذاری A/D/J/Q، appendices — تکمیل PR #10)

**تاریخ:** 2026-12-13 (زمان محلی کاربر)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA فاز ۶ تأییدشده:** `b2db60a78360305f62011825da0d62e9ef2a8c63`<br>
**SHA فاز ۵ تأییدشده:** `939db3ce23d002c05a8f1c452fbca041f9ef14f6`<br>
**SHA نهایی فاز ۷:** پس از push، در comment همان commit روی GitHub ثبت میشود؛ داخل commit ادعا نمیشود.<br>
**وضعیت این سند:** **PARTIAL / CI-PENDING** — پیادهسازی و کنترلهای محلی انجام شدهاند؛ «تأیید شده» فقط پس از CI دقیق همان SHA نهایی Linux + Windows اعلام خواهد شد.<br>
**دستور مالک:** «تمام کن ادامه بده». تفویض اختیار قبلی («من تایید رو بخودت سپردم») و دستور «همه کارها رو در گیت هابم انجام بده» پابرجاست؛ درخواست تأیید مجدد نشد، از Google Drive یا ذخیرهساز خارجی استفاده نشد، و تصمیم مالک تازهای دریافت نشد.

---

## ۱. محدودهٔ مصوب و تصمیم اجرایی

منبع محدوده: تکمیل مواردِ صریحاً defer شدهٔ فاز ۶ در ردیف **PR #10 «Export hardening»** و کلیدهای `PROFESSIONAL_PROGRAM_EXPORT_LAYOUT` در `templates.py` — یعنی `table_of_contents`، `section_page_breaks` و `appendices`. فاز ۷ یک **برش محدود و قابل اتمام** است:

- **جدول محتوا (TOC) برای خروجی Program** — «lettered sections A-Q with explicit placeholder state»: هر ورودی = حرف/ترتیب + عنوان ذخیرهشده + **وضعیت `completion_state` عیناً** (مثلاً `OWNER_DECISION_REQUIRED`) — هیچ وضعیتی صاف یا استخراج نمیشود. DOCX و PDF یک صفحهٔ TOC اختصاصی دارند (بلافاصله بعد از cover)؛ HTML فهرست پیونددار با `href="#section-…"` به آنکرهای لیست بخشها میدهد.
- **صفحهگذاری بخشها** — «A, D, J and Q start a new page in DOCX/PDF when available»: شکستن صفحه فقط وقتی حرف از ساختار ذخیرهشده (نخستین بخش `section_key` یا عنوانِ lettered) قابل استخراج باشد؛ بخشهای دستساز بدون حرف شکست صفحه نمیگیرند (contract میگوید «when available»). در PDF با sentinel جریان خطوط و در DOCX با `add_page_break()` پیاده شد.
- **Appendices (فقط Program)** — «Source register, revision history, approval blocks and outstanding owner decisions»:
  - source register (همان فاز ۶، حالا زیرِ «Appendices»)؛
  - **revision history واقعی**: فیلد تازهٔ `revision_history` در payload از متد فقط-خواندنی جدید `EngineeringRepository.list_program_revisions(code)` (هر revisionهای ذخیرهشدهٔ همان code، newest first) — هیچ timeline جعلی ساخته نمیشود؛
  - **approval blocks**: Prepared by / Checked by / Approved by فقط با انتساب declared و برچسب «declared attribution, not authentication»؛ برای غیر از APPROVED صراحتاً «not recorded» نوشته میشود؛
  - **outstanding owner decisions**: فقط از فیلدهای ذخیرهشده — status غیر از APPROVED و بخشهایی با `completion_state == "OWNER_DECISION_REQUIRED"`؛ اگر هیچکدام نبود، جملهٔ صریح «No outstanding owner decision recorded in this export.». هیچ مالک، تصمیم یا مهلتی اختراع نمیشود.
- ** Procedure** بدون TOC/شکستن حروفی/appendices میماند — کلیدهای این قرارداد فقط در layout مربوط به Program هستند.

**انجام نشده / بدون تغییر:** schema/migration، بازه/policy وابستگی (بهجز بازتولید رسمی pinِ `constraints/audit.txt` بعد از drift بالادستی `pyparsing` 3.3.3→3.3.4 با ابزار `tools/constraints.py --set audit` — بدون تغییر بازه یا سیاست)، workflow CI، آستانهٔ coverage، هویت بسته، هیچ تستی تضعیف/حذف/skip نشد، و `out/performance.json` دستنخورده ماند. پذیرش کل B-006، پذیرش نهایی محتوا، قالبهای شرکتی، B-007 نصب‌کننده، B-008، PR #9 (فقط برچسب محدوده، object ندارد)، پذیرش فیزیکی Windows، PostgreSQL، MinerU/OCR، پنج تصمیم مالک و استفادهٔ میدانی همچنان **NOT RUN / NOT QUALIFIED / OWNER-GATED** است.

---

## ۲. فایلهای تغییرکرده / اضافهشده

| فایل | تغییر |
|---|---|
| `src/drilling_intelligence/engineering/export.py` | کمکهای `_section_letter` / `_toc_entries` / `_section_anchor` / `_outstanding_owner_decisions` و `_PAGE_BREAK_LETTERS`/sentinel؛ TOC در HTML (با آنکر)/DOCX/PDF؛ شکستن صفحه در A/D/J/Q برای DOCX و PDF؛ بلوک Appendices در DOCX و PDF (source register + revision history + approval blocks + outstanding owner decisions)؛ فیلد `revision_history` در payload برنامه. |
| `src/drilling_intelligence/engineering/repository.py` | متد فقط-خواندنی `list_program_revisions(code)` — query سادهٔ همان code با ترتیب revision نزولی؛ بدون تغییر schema یا رفتار موجود. |
| `tests/integration/test_authoring_export_templates.py` | تست جدید `test_program_export_layout_toc_section_breaks_and_appendices`: ساخت Program از قالب حرفهای v2 (۱۷ بخش A–Q) و اثبات TOC/آنکرها/`w:type="page"` ≥ ۶/صفحههای متمایز PDF برای A,D,J,Q/appendices/واترمارک draft در هر ۴ فرمت + `revision_history` در JSON. |
| `tests/integration/test_export_approved_acceptance.py` | تست جدید `test_approved_export_appendices_render_revision_and_approval`: appendices رکورد APPROVED (ردیف واقعی تاریخچه با `is_current` و status APPROVED، بلوک approval با `qa.lead`، خط «No outstanding owner decision…»، نبود واترمارک). |
| `constraints/audit.txt` | فقط با ابزار رسمی `tools/constraints.py --set audit` بعد از drift بالادستی (`pyparsing` 3.3.3→3.3.4) بازتولید شد؛ تاریخ header به 2026-12-13 نرمال شد؛ چهار set دیگر `--check` سبز بدون تغییر. |
| `DEVELOPMENT_STATUS.md`, `README.md`, `docs/PRODUCT_CAPABILITY.md`, `docs/ENGINEERING_PROGRAM_PROCEDURE_MASTER_PLAN.md`, `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` | الحاقیهٔ تاریخدار فاز ۷؛ اسناد تاریخی حذف یا بازنویسی نشدند. |
| `docs/mission-reports/PHASE7_EXPORT_LAYOUT_2026-12-13.md` | همین گزارش (پیش از push، PARTIAL / CI-PENDING). |

---

## ۳. کنترلهای محلی

محیط محلی Linux فاقد کتابخانههای بومی Qt/OpenGL است. در `/tmp/phase6venv` (نصب editable از `constraints/ui.txt` بهعلاوهٔ `pytest-xdist` و `pyyaml`) و `/tmp/phase6shims` (چهار stub نسخه‌دار تشخیصی `libGL.so.1`/`libEGL.so.1`/`libdbus-1.so.3`/`libxkbcommon.so.0` — فقط برای import کردن PySide6؛ `QT_QPA_PLATFORM=offscreen` و `LD_LIBRARY_PATH` فقط برای همان اجراها) ابزار ساخته شد؛ هیچ فایل، pin یا policy مخزن تغییر نکرد و این stubها شواهد CI یا پذیرش Windows نیستند.

| دستور | نتیجه / exit |
|---|---|
| `ruff check .` | `All checks passed!` / 0 |
| `ruff format --check .` | `569 files already formatted` / 0 |
| `mypy` | `Success: no issues found in 44 source files` / 0 |
| `compileall -q src tests migrations tools` | exit 0 |
| `tools/constraints.py --set <set> --check` برای پنج set | `audit` ابتدا drift (`pyparsing`) داشت؛ با ابزار رسمی بازتولید و تاریخ نرمال شد؛ **پنج set `--check` نهایی `is up to date`** / 0 |
| `alembic heads` | `0033 (head)` / 0 |
| `tools/dependency_audit.py` با `pip-audit` در venv جداگانه از `constraints/audit.txt` | `outcome: clean`, `findings: 0` / 0 |
| `tools/exception_review.py --check` | `183 broad handlers, every suppression documented` / 0 |
| تستهای export هدفمند (پذیرش + قالبها، شامل ۲ تست جدید) | **36 passed / 0 failed / 0 skipped** (7 + 29) / 0 |
| `tests/ui` کامل (offscreen Qt) | **69 passed / 0 skipped** / 0 |
| selection coverage لایهٔ Qt/UI | **214 passed / 0 failed در 119.77s** / 0 |
| `qt_coverage_gate.py` | **qt/ui 74.94% lines / 54.31% branches → PASS** (70/40 و headroom 71/42) / 0 |
| `pytest -n 2 --dist loadscope --junitxml=...` کل suite — **attempt 1** | **2 failed, 3209 passed, 3 skipped** / 1 — شکستها **نحوی/محیطی** نه کدی: (۱) `test_the_inventory_on_disk_matches_the_tree` — تغییر خطوط `export.py` بعد از پیادهسازی فاز ۷، با بازتولید رسمی `docs/exception_inventory.md` از ابزار `tools/exception_review.py --markdown docs/exception_inventory.md` رفع شد (دستی ویرایش نشد)؛ (۲) `test_an_absent_sha_that_is_not_pre_boundary_fails_even_in_a_shallow_clone` — رفرش زمینهٔ session مخزن را به **clone کمعمق (9 commit)** تبدیل کرده بود (`git rev-parse --is-shallow-repository` = true) و SHAهای تاریخی گزارشها نایاب شده بودند؛ CI با `fetch-depth: 0` کار میکند، پس `git fetch --unshallow origin` (588 commit، فقط بازیابی محیط محلی، بدون تغییر فایل/policy) انجام شد. هر دو تست **بدون هیچ تغییری در خود تستها** بازسازی/بازیابی شدند. |
| `pytest -n 2 --dist loadscope --junitxml=...` کل suite — **attempt 2 (authoritative)** | **3213 passed / 1 skipped (PostgreSQL) / 0 failed** در 1141.87s / exit 0 — JUnit: `tests=3214, skipped=1` (3212 فاز ۶ + ۲ تست جدید) |
| `git diff --check` | خالی / 0 |
| `out/performance.json` | SHA-256 بدون تغییر `273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64` |

شفافیت: تنها skip شناختهشدهٔ suite مربوط به PostgreSQL است و **PASS محسوب نمیشود.** شواهد نهایی Qt/Windows و Linux از CI دقیق SHA گرفته خواهد شد. هیچ تستی تضعیف، حذف، skip، xfail یا retry-suppress نشد؛ هیچ timeout بهعنوان PASS گزارش نشد.

---

## ۴. وضعیت CI دقیق SHA نهایی

این سند پیش از push نهایی نوشته شد؛ شناسهٔ runها، شمارش چکها و SHA نهایی عمداً ادعا نشده است. پس از push فقط با `git push origin arena/7d0bc413-prog-proc` (fast-forward، بدون force-push) و پس از `git merge-base --is-ancestor`، CI دقیق Linux و Windows همان SHA پیگیری و نتیجه بهصورت **comment همان commit در GitHub** ثبت خواهد شد (همان الگوی فازهای ۱ تا ۶). تا آن زمان وضعیت فاز ۷ **PARTIAL / CI-PENDING** است. اگر CI قرمز شود، همان SHA اصلاحی بعدی است؛ قرمز پنهان یا به PASS تبدیل نمیشود.

---

## ۵. دروازههای باقیمانده و محدودیت پذیرش

- **باقیماندهٔ B-006:** پذیرش نهایی محتوای DOCX/PDF توسط مالک/مهندس، قالبهای شرکتی، مسیر UI/نصب‌کنندهٔ Windows و پذیرش فیزیکی Windows 10/11 — **NOT RUN / NOT QUALIFIED / OWNER-GATED**.
- **باز (بدون ادعا):** B-007 نصب‌کننده، B-008، B-009، PR #2، PR #9 (object ندارد)، PostgreSQL، MinerU/OCR، پنج تصمیم مالک، دستورالعمل عملیاتی کنترلشده، محاسبات مهندسی فراتر از `npt.hours_rollup`، و استفادهٔ میدانی.
- «تایید شده» فقط برای SHAs/آرتیفکتهایی بهکار میرود که صراحتاً واجد شرایط شدهاند؛ این سند خودش تا ثبت comment CI دقیق همان SHA نهایی **PARTIAL / CI-PENDING** است.
