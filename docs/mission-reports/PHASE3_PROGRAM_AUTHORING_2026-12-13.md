# Prog-Proc — فاز ۳: سختگیری گردشکار Program/Procedure در پوستهٔ متمرکز

**تاریخ:** 2026-12-13 (UTC)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA فاز ۲ تأییدشده:** `7d8738faedd89cbb21c77415fe6271a3d538852a`<br>
**SHA آغاز فاز ۳:** `5989fa639289aa2b9a7f3d46aab6e915e1d828ad` (commit فقط-مستندات تحویل گزارش نهایی CI فاز ۲ به GitHub)<br>
**SHA نهایی فاز ۳:** پس از push، در comment همان commit روی GitHub ثبت میشود؛ داخل commit ادعا نمیشود.<br>
**وضعیت این سند:** **PARTIAL / CI-PENDING** — پیادهسازی و کنترلهای محلی انجام شدهاند؛ «تأیید شده» فقط پس از CI دقیق همان SHA نهایی Linux + Windows اعلام خواهد شد.<br>
**دستور مالک:** «نیازی ب گوگل درایو نیست همه کارها رو در گیت هابم انجام بده / ادامه بده». تفویض اختیار قبلی («من تایید رو بخودت سپردم») پابرجاست؛ درخواست تأیید مجدد نشد.

---

## ۱. محدودهٔ مصوب و تصمیم اجرایی

منبع محدوده: `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` مورد **B-004** / PR #7 و ردیف ۴ زنجیرهٔ تحویل فعال در `DEVELOPMENT_STATUS.md`. فاز ۳ یک **برش محدود و قابل اتمام** از سختگیری نویسندگی Program/Procedure است، نه ادعای تکمیل کل محصول:

- پیامهای خطای ساختاریافتهٔ سرویس نویسندگی (چکلیست نقصها، توکن کهنه، ویرایش خارج از DRAFT) بهجای `repr` یک دیکشنری بلند، بهصورت جملهای کوتاه، کرانمند و قابل اقدام در برچسب وضعیت Qt نمایش داده میشوند؛
- فیلد **Purpose & scope** برای Procedure، که پیشتر فقط از طریق سرویس/CLI قابل تنظیم بود، اکنون در همان صفحهٔ Qt ساخته، بازخوانی و فقط روی نسخهٔ DRAFT جاری ویرایش میشود؛
- دو تست واقعی offscreen Qt، چرخهٔ کامل Program و Procedure را **از داخل پوستهٔ متمرکز** (`MainWindow(navigation_mode="focused")`) و با دکمهها و کنترلهای واقعی طی میکنند، نه فقط تست ویجت یا فراخوانی سرویس.

**انجام نشده / بدون تغییر:** حذف یا تغییر نام صفحات قدیمی، تغییر قواعد سرویس نویسندگی، schema/migration، قالبهای مهندسی، workflow CI، آستانهٔ coverage، پنج تصمیم مالک، policy وابستگیها، PR #6، ساخت PR جدید، push به `main`، force-push، تعویض شاخه، و تبدیل skip به PASS. `out/performance.json` دستنخورده باقی ماند. هیچ محتوای مهندسی، دستورالعمل عملیاتی یا مقدار عددی جعل نشد.

بر اساس دستور صریح مالک، **همهٔ تحویلها در مخزن GitHub انجام شد**: گزارش نهایی CI فاز ۲ که پیشتر untracked بود در یک commit فقط-مستندات (`5989fa6...`) به شاخه اضافه شد؛ هیچ سرویس ذخیرهسازی خارجی (از جمله Google Drive) استفاده نشد. شواهد نهایی CI فاز ۳ نیز پس از push بهصورت comment همان commit در GitHub ثبت خواهد شد، نه بهصورت فایل محلی رهاشده.

---

## ۲. فایلهای تغییرکرده / اضافهشده

| فایل | تغییر |
|---|---|
| `src/drilling_intelligence/ui/authoring_errors.py` | ماژول جدید، بدون وابستگی به Qt: تبدیل `ValidationError` دارای `context`/`checklist` به متن کرانمند «Error: …» شامل فیلدهای ناقص، بخشهای حلنشده، گامهای ناقص، ورودیهای موردنیاز نویسنده، توکن کهنه و hint. هیچ قاعدهای تغییر نمیکند و خطا پنهان نمیشود. |
| `src/drilling_intelligence/ui/authoring_pages.py` | `_error` و دو خطای درونصفحهای `SourceExtractionPage` از فرمت خام به فرمت readable وصل شدند؛ سه برچسب وضعیت `setWordWrap(True)` گرفتند؛ `ProcedureBuilderPage` دارای `purpose_input`، دکمهٔ «Save purpose & scope»، ارسال `description` هنگام ایجاد (هر دو مسیر blank/template)، بازخوانی مقدار هنگام بازکردن رکورد و متد `_save_purpose` با همان توکن تازگی و قانون DRAFT-only شد. |
| `tests/unit/test_authoring_error_messages.py` | ۵ تست بدون Qt برای خوانایی چکلیست Program/Procedure، توکن کهنه، hint/خطای عمومی، کرانمندی پیام، و تست ایستای AST که هیچ برچسب «Error: {exc}» خامی باقی نمانده باشد. |
| `tests/ui/test_focused_authoring_lifecycle.py` | ۲ تست واقعی offscreen Qt روی پوستهٔ متمرکز: چرخهٔ کامل Program (ایجاد، رد ارسال ناقص، تکمیل بخش/هدف، رد توکن کهنه، ارسال، رد بازبینی توسط نویسنده، بازبینی مستقل، تصویب، رد ویرایش بعد از تصویب، تجدیدنظر بدون ارثبری تصویب، مقایسه، export JSON) و چرخهٔ Procedure (ایجاد، رد ارسال ناقص، ویرایشگر Purpose & scope، گام ساختاریافته، اتصال به یک نسخهٔ دقیق Program، ارسال/بازبینی/تصویب، رد ویرایش بعد از تصویب). |
| `docs/exception_inventory.md` | فقط با ابزار رسمی `tools/exception_review.py --markdown ...` بازتولید شد؛ تغییر معنایی در هندلرها نیست، شمارهخطها و یک هندلر جدید `_save_purpose` بهروز شد. |
| `DEVELOPMENT_STATUS.md`, `README.md`, `docs/PRODUCT_CAPABILITY.md` | الحاقیهٔ تاریخدار فاز ۳ و بهروزرسانی ردیف فاز ۲ به «QUALIFIED» با ارجاع به گزارش نهایی CI که اکنون tracked است؛ اسناد تاریخی حذف نشدند. |
| `docs/mission-reports/PHASE3_PROGRAM_AUTHORING_2026-12-13.md` | همین گزارش (پیش از push، PARTIAL / CI-PENDING). |

---

## ۳. کنترلهای محلی

محیط محلی Linux فاقد کتابخانههای بومی Qt/OpenGL است. فقط در `/tmp/phase3venv` (نصب از `constraints/ui.txt` بهعلاوهٔ editable install) و `/tmp/phase3shims` (stubهای بومی تشخیصی) و `/tmp/phase3auditvenv` (`pip-audit==2.10.1`) ابزار ساخته شد؛ هیچ فایل، pin، policy یا وابستگی مخزن تغییر نکرد. متغیرهای `QT_QPA_PLATFORM=offscreen`, `QT_OPENGL=software`, `LD_LIBRARY_PATH` فقط برای همان اجراها تنظیم شدند. اینها شواهد CI یا پذیرش Windows نیستند.

| دستور | نتیجه / exit |
|---|---|
| `ruff check .` | `All checks passed!` / 0 |
| `ruff format --check .` | `561 files already formatted` / 0 |
| `mypy --no-incremental` | `Success: no issues found in 44 source files` / 0 |
| `compileall -q src tests migrations tools` | exit 0 |
| `tools/constraints.py --set <set> --check` برای پنج set | پنج بار `is up to date` / 0 |
| `alembic heads` | `0033 (head)` / 0 |
| `tools/dependency_audit.py` با `pip-audit==2.10.1` | `outcome: clean`, `findings: 0` برای `runtime`/`ui` / 0 |
| تست واحد فرمت خطا + سیاست ناوبری | `9 passed` / 0 |
| `tests/unit/test_exception_policy.py` + `test_report_integrity.py` + دو فایل بالا | `23 passed` / 0 |
| `tests/ui` کامل (offscreen Qt، شامل ۲ تست جدید) | `68 passed, 52 warnings` در 98.60s / 0 |
| اجرای هدفمند `tests/ui/test_authoring_pages.py` + تستهای پوسته/لانچر | `26 passed` / 0 |
| `pytest -c pyproject.toml -ra -n 2 --dist loadscope` کل suite | **3185 passed / 1 skipped / 0 failed / 53 warnings در 1385.59s** / exit 0 |
| `git diff --check` | خالی / 0 |
| `out/performance.json` | SHA-256 بدون تغییر `273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64` |

شفافیت: تستهای Qt محلی در این محیط فقط با stubهای بومی `/tmp` اجرا شدند؛ شواهد نهایی Qt/Windows و Linux از CI دقیق SHA گرفته خواهد شد. هیچ تستی تضعیف، حذف، skip یا retry-suppress نشد.

---

## ۴. وضعیت CI دقیق SHA نهایی

این سند پیش از push نهایی نوشته شد؛ بنابراین شناسهٔ runها، شمارش چکها و SHA نهایی عمداً در اینجا ادعا نشده است. پس از push، نتیجهٔ exact-SHA Linux + Windows بهصورت **comment همان commit در GitHub** ثبت میشود (همان روش فاز ۲، شناسهٔ `215094825`) تا همهٔ تحویلها داخل GitHub بمانند و SHA آزمودهشده تغییر نکند. تا آن زمان وضعیت فاز ۳ **PARTIAL / CI-PENDING** است.

---

## ۵. دروازههای باقیمانده و محدودیت پذیرش

| دروازه | وضعیت |
|---|---|
| پیامهای خوانای رد درخواست، ویرایشگر Purpose & scope، تست چرخهٔ کامل در پوستهٔ متمرکز | **DONE — محلی**؛ CI نهایی در انتظار |
| CI دقیق SHA نهایی Linux + Windows | **CI-PENDING** |
| Windows 10/11 فیزیکی، نصب/اجرا/ارتقا/حذف installer، clean-machine RC | **NOT RUN / فاز ۵ / OWNER-GATED** |
| PostgreSQL | **NOT QUALIFIED**؛ تنها SQLite واجد شرایط است |
| MinerU/OCR با استنتاج واقعی و ground truth معتبر | **NOT RUN / NOT QUALIFIED** |
| تصمیمهای پنجگانهٔ مالک، محتوای کنترلشدهٔ دستورالعملها، محاسبات مهندسی فراتر از `npt.hours_rollup`، export نهایی DOCX/PDF، مجوز استفادهٔ میدانی | **OWNER-GATED / بدون تغییر** |
| خطای تاریخی `0xC0000005` | محدود و مستند باقی ماند؛ شواهد CI جای پذیرش فیزیکی را نمیگیرد |

فاز ۳ فقط **بهبود مسیر نویسندگی و شواهد آزمون** است: تأیید فنی Program/Procedure، کاملبودن مهندسی سند، تولید دستورالعمل عملیاتی ایمن، installer و پذیرش میدانی همچنان خارج از این برشاند. «تأیید شده» در صورت سبزشدن CI فقط به artifact همین برش روی همان SHA نهایی اطلاق میشود، نه به کل محصول.
