# Prog-Proc — فاز ۴: سختگیری قالبهای عمومی نسخهدار (B-005 / برش محدود PR #9)

**تاریخ:** 2026-12-13 (زمان محلی کاربر)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA فاز ۳ تأییدشده:** `9706554d36c43eafb08bd3d4d98d68ee997c012a`<br>
**SHA فاز ۲ تأییدشده:** `7d8738faedd89cbb21c77415fe6271a3d538852a`<br>
**SHA نهایی فاز ۴:** پس از push، در comment همان commit روی GitHub ثبت میشود؛ داخل commit ادعا نمیشود.<br>
**وضعیت این سند:** **PARTIAL / CI-PENDING** — پیادهسازی و کنترلهای محلی انجام شدهاند؛ «تأیید شده» فقط پس از CI دقیق همان SHA نهایی Linux + Windows اعلام خواهد شد.<br>
**دستور مالک:** «ادامه بده با قدرت». تفویض اختیار قبلی («من تایید رو بخودت سپردم») و دستور «همه کارها رو در گیت هابم انجام بده» پابرجاست؛ درخواست تأیید مجدد نشد و از Google Drive یا هر ذخیرهساز خارجی استفاده نشد.

---

## ۱. محدودهٔ مصوب و تصمیم اجرایی

منبع محدوده: `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` مورد **B-005** و ردیف ۵ زنجیرهٔ تحویل فعال در `DEVELOPMENT_STATUS.md` / PR #9. فاز ۴ یک **برش محدود و قابل اتمام** از قالبهای عمومی است، نه ادعای تکمیل کل PR #9:

- نسخهٔ ۲ قالب حرفهای Program با ۱۷ بخش A-Q و نسخهٔ ۲ قالب عملیاتی Procedure با ۸ گام، **فقط ساختار و الزامات** اضافه میکنند: جایگاههای صریح `AUTHOR INPUT REQUIRED`، الزامات `CONTROLLED SOURCE REQUIRED`، بلوکهای آماده/بررسی/تصویب، و metadata چیدمان خروجی DOCX/PDF؛
- نسخهٔ ۱ هر دو قالب **SUPERSEDED اما immutable و قابل خواندن/ایجاد** باقی میماند؛ نسخهٔ ۲ `CURRENT` است و `resolve_template_version` / `list_template_families` / `resolve_template_for_create` آن را برمیگردانند؛
- `create_from_template` الزامات v2 را در provenance بخش/گام کپی میکند، ولی محتوای بخش همچنان خالی، مرحلهٔ تکمیل `OWNER_DECISION_REQUIRED`، دستور گام همچنان placeholder، و اعتبارسنجی ساختاری «آماده بازبینی = False» است؛
- صفحهٔ Qt **Template Library** اکنون خلاصهای فقطخواندنی و وابسته به نسخه از خطمشی جایگاهها، الزامات منبع، بلوکهای تصویب، چیدمان export و هش تعریف نمایش میدهد؛ نسخهٔ قدیمی صادقانه «not recorded for this version» میگوید؛
- تستهای جدید، پوشش کلیدهای ۱۷گانهٔ disposition، بیارزشبودن محتوای قالب، کرانمندی/عمقکپی `describe_template_version`، خوانایی خلاصه، ایجاد واقعی Program/Procedure از v2، و **عدم تغییر رکورد قدیمی هنگام اضافهشدن نسخهٔ سوم به کاتالوگ** را میسنجند.

**انجام نشده / بدون تغییر:** guided source import برای Excel/CSV/PDF/Word، قالب شرکتی، محتوای کنترلشدهٔ دستورالعملها، محاسبات مهندسی، تولید خودکار مقادیر، schema/migration، policy وابستگیها، workflow CI، آستانهٔ coverage، پنج تصمیم مالک، PR #6، ساخت PR جدید، push به `main`، force-push، تعویض شاخه، و تبدیل skip به PASS. `out/performance.json` دستنخورده باقی ماند. هیچ مقدار عمق، واحد، وزن گل، فشار، حجم، مدت، هزینه، دستور عملیاتی یا حد ایمنی جعل نشد.

همهٔ تحویلها در مخزن GitHub انجام شد؛ شواهد نهایی CI فاز ۴ نیز پس از push بهصورت comment همان commit در GitHub ثبت خواهد شد، نه بهصورت فایل محلی رهاشده.

---

## ۲. فایلهای تغییرکرده / اضافهشده

| فایل | تغییر |
|---|---|
| `src/drilling_intelligence/engineering/templates.py` | افزودن ثابتهای B-005، دو تعریف نسخهٔ ۲، بهروزرسانی `TEMPLATE_FAMILIES` به v1 SUPERSEDED / v2 CURRENT، توابع `describe_template_version` و `format_template_version_summary`، و کپی الزامات در provenance هنگام ایجاد؛ هیچ مقدار مهندسی وارد محتوا نشد. |
| `src/drilling_intelligence/ui/authoring_pages.py` | `TemplateLibraryPage` دارای `version_detail` فقطخواندنی، اتصال تغییر نسخه، و خلاصهٔ نسخه با هش تعریف و خطمشیها شد. |
| `tests/unit/test_template_metadata.py` | فایل جدید؛ ۷ تست بدون Qt/DB برای ساختار، الزامات، نسخهها، deep-copy، خوانایی خلاصه و نمایش metadata در `list_templates`. |
| `tests/integration/test_authoring_export_templates.py` | تستهای جدید ایجاد Program/Procedure از v2، تست عدم جهش رکورد قدیمی هنگام افزودن نسخهٔ سوم شبیهسازیشده، و بهروزرسانی تستهای governance/list. |
| `tests/ui/test_authoring_pages.py` | تست کتابخانهٔ قالبها برای `current v2` هر دو خانواده و نمایش واقعی metadata نسخهٔ ۲ / صداقت نسخهٔ ۱ بهروز شد؛ هیچ تستی تضعیف نشد. |
| `docs/exception_inventory.md` | فقط با ابزار رسمی `tools/exception_review.py --markdown ...` بازتولید شد (یک هندلر نمایش خطا در UI اضافه شد). |
| `DEVELOPMENT_STATUS.md`, `README.md`, `docs/PRODUCT_CAPABILITY.md`, `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md`, `docs/ENGINEERING_PROGRAM_PROCEDURE_MASTER_PLAN.md` | الحاقیهٔ تاریخدار فاز ۴ و بهروزرسانی ردیف فاز ۳ به QUALIFIED؛ اسناد تاریخی حذف نشدند. |
| `docs/mission-reports/PHASE4_TEMPLATE_HARDENING_2026-12-13.md` | همین گزارش (پیش از push، PARTIAL / CI-PENDING). |

---

## ۳. کنترلهای محلی

محیط محلی Linux فاقد کتابخانههای بومی Qt/OpenGL است. فقط در `/tmp/phase3venv` (نصب از `constraints/ui.txt` بهعلاوهٔ editable install)، `/tmp/phase3shims` (stubهای بومی تشخیصی) و `/tmp/phase3auditvenv` (`pip-audit==2.10.1`) ابزار ساخته شد؛ هیچ فایل، pin، policy یا وابستگی مخزن تغییر نکرد. متغیرهای `QT_QPA_PLATFORM=offscreen`, `QT_OPENGL=software`, `LD_LIBRARY_PATH` فقط برای همان اجراها تنظیم شدند. اینها شواهد CI یا پذیرش Windows نیستند.

| دستور | نتیجه / exit |
|---|---|
| `ruff check .` | `All checks passed!` / 0 |
| `ruff format --check .` | `564 files already formatted` / 0 |
| `mypy --no-incremental` | `Success: no issues found in 44 source files` / 0 |
| `compileall -q src tests migrations tools` | exit 0 |
| `tools/constraints.py --set <set> --check` برای پنج set | پنج بار `is up to date` / 0 |
| `alembic heads` | `0033 (head)` / 0 |
| `tools/dependency_audit.py` با `pip-audit==2.10.1` | `outcome: clean`, `findings: 0` برای `runtime`/`ui` / 0 |
| تستهای واحد/یکپارچه هدفمند قالب، CLI و نویسندگی | `51 passed` / 0 |
| تستهای خطمشی exception + integrity + metadata واحد | `21 passed` / 0 |
| تستهای Qt هدفمند کتابخانه/چرخه/پوسته | `8 passed` / 0 |
| `tests/ui` کامل (offscreen Qt) | `68 passed, 52 warnings` در 97.78s / 0 |
| `pytest -c pyproject.toml -ra -n 2 --dist loadscope` کل suite | **3195 passed / 1 skipped / 0 failed / 53 warnings در 1383.13s** / exit 0 |
| `git diff --check` | خالی / 0 |
| `out/performance.json` | SHA-256 بدون تغییر `273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64` |

شفافیت: تستهای Qt محلی فقط با stubهای بومی `/tmp` اجرا شدند؛ شواهد نهایی Qt/Windows و Linux از CI دقیق SHA گرفته خواهد شد. هیچ تستی تضعیف، حذف، skip یا retry-suppress نشد.

---

## ۴. وضعیت CI دقیق SHA نهایی

این سند پیش از push نهایی نوشته شد؛ بنابراین شناسهٔ runها، شمارش چکها و SHA نهایی عمداً در اینجا ادعا نشده است. پس از push، نتیجهٔ exact-SHA Linux + Windows بهصورت **comment همان commit در GitHub** ثبت میشود (همان الگوی فاز ۲ و ۳) تا همهٔ تحویلها داخل GitHub بمانند و SHA آزمودهشده تغییر نکند. تا آن زمان وضعیت فاز ۴ **PARTIAL / CI-PENDING** است.

---

## ۵. دروازههای باقیمانده و محدودیت پذیرش

| دروازه | وضعیت |
|---|---|
| قالبهای نسخهدار حرفهای، metadata، مرورگر Qt، الزامات provenance و تست عدم جهش نسخهٔ قدیم | **DONE — محلی**؛ CI نهایی در انتظار |
| CI دقیق SHA نهایی Linux + Windows | **CI-PENDING** |
| Guided source import Excel/CSV/PDF/Word، قالب شرکتی، محتوای کنترلشدهٔ دستورالعملها | **PARTIAL / بدون تغییر در این برش** |
| Windows 10/11 فیزیکی، نصب/اجرا/ارتقا/حذف installer، clean-machine RC | **NOT RUN / فاز ۵ / OWNER-GATED** |
| PostgreSQL | **NOT QUALIFIED**؛ تنها SQLite واجد شرایط است |
| MinerU/OCR با استنتاج واقعی و ground truth معتبر | **NOT RUN / NOT QUALIFIED** |
| تصمیمهای پنجگانهٔ مالک، محاسبات مهندسی فراتر از `npt.hours_rollup`، export نهایی DOCX/PDF، مجوز استفادهٔ میدانی | **OWNER-GATED / بدون تغییر** |
| خطای تاریخی `0xC0000005` | محدود و مستند باقی ماند؛ شواهد CI جای پذیرش فیزیکی را نمیگیرد |

فاز ۴ فقط **بهبود کتابخانهٔ قالبها و شواهد آزمون** است: تأیید فنی Program/Procedure، کاملبودن مهندسی سند، تولید دستورالعمل عملیاتی ایمن، installer و پذیرش میدانی همچنان خارج از این برشاند. «تأیید شده» در صورت سبزشدن CI فقط به artifact همین برش روی همان SHA نهایی اطلاق میشود، نه به کل محصول یا کل PR #9.
