# Prog-Proc — فاز ۵: import هدایتشدهٔ فایل محلی (برش محدود بعدی B-005 / PR #9)

**تاریخ:** 2026-12-13 (زمان محلی کاربر)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA فاز ۴ تأییدشده:** `cff6ee81f9043900ccf7b675db6a9303b76e4ce1`<br>
**SHA فاز ۳ تأییدشده:** `9706554d36c43eafb08bd3d4d98d68ee997c012a`<br>
**SHA فاز ۲ تأییدشده:** `7d8738faedd89cbb21c77415fe6271a3d538852a`<br>
**SHA فاز ۱ تأییدشده:** `2784beb88c131fb400f6ca28b864337a60591211`<br>
**SHA نهایی فاز ۵:** پس از push، در comment همان commit روی GitHub ثبت میشود؛ داخل commit ادعا نمیشود.<br>
**وضعیت این سند:** **PARTIAL / CI-PENDING** — پیادهسازی و کنترلهای محلی انجام شدهاند؛ «تأیید شده» فقط پس از CI دقیق همان SHA نهایی Linux + Windows اعلام خواهد شد.<br>
**دستور مالک:** «ادامه بده تکمیل کن». تفویض اختیار قبلی («من تایید رو بخودت سپردم») و دستور «همه کارها رو در گیت هابم انجام بده» پابرجاست؛ درخواست تأیید مجدد نشد، از Google Drive یا ذخیرهساز خارجی استفاده نشد، و تصمیم مالک تازهای دریافت نشد.

---

## ۱. محدودهٔ مصوب و تصمیم اجرایی

منبع محدوده: `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` ردیف «Import/provenance» / مورد **B-005** و ادامهٔ زنجیرهٔ تحویل فعال در `DEVELOPMENT_STATUS.md` / PR #9. فاز ۵ یک **برش محدود و قابل اتمام** برای import فایل محلی است، نه ادعای تکمیل کل PR #9، کل محصول یا پذیرش نهایی:

- استخراج بومی و غیرMinerU/غیرOCR برای `.txt`, `.md`, `.markdown`, `.log`, `.csv`, `.tsv`, لایهٔ متنی `.pdf`, `.docx`, و `.xlsx/.xlsm/.xltx/.xltm` با همان extractorهای موجود مخزن؛
- شناسهٔ صریح `source_type="local_file"` بههمراه SHA-256 بایتهای فیزیکی، نام parser، مسیر، `source_locator`، و `registered_document_version=False`؛ `document_version_id` عمداً خالی است تا مسیر قدیمی ثبت نسخهٔ سند نتواند نسخهای جعلی بسازد؛
- ایجاد Program/Procedure **DRAFT** با بخش/گامهای `EXTRACTED_UNVERIFIED`؛ متن استخراجشده بهعنوان واقعیت مهندسی یا دستورالعمل کنترلشده تلقی نمیشود و اعتبارسنجی ساختاری «آماده بازبینی = False» باقی میماند؛
- صفحهٔ Qt **Source Extraction** دارای Browse، فهرست قالبهای نسخهدار، دکمهٔ import، نمایش locator محلی، pane منبع با بازخوانی و بازبینی هش فایل، و توزیع تصمیم accept/edit/reject به مسیر مخصوص فایل محلی شد؛
- تصمیمها همان قرارداد disposition مشترک را دارند ولی `source_reference` را به `file:...` محدود نگه میدارند؛ فایل تغییرکرده/نا موجود/غیرقابلخواندن در pane منبع **BLOCKED** میشود؛
- مسیر قدیمی `source_to_draft` برای اسناد ثبتشده بدون تغییر ماند و UI براساس نوع locator تصمیم را به همان مسیر قدیمی یا مسیر محلی هدایت میکند.

**انجام نشده / بدون تغییر:** MinerU/OCR واقعی، سرویس شبکهای، نسخهٔ سند ثبتشده، مقادیر/محاسبات مهندسی، دستورالعمل عملیاتی کنترلشده، قالب شرکتی، پنج تصمیم مالک، schema/migration، بازهها و policy وابستگیها، workflow CI، آستانهٔ coverage، هویت بسته، PR #6، ساخت PR جدید، push به `main`، force-push، تعویض شاخه، و تبدیل skip به PASS. `out/performance.json` دستنخورده باقی ماند. فرمتهای قدیمی `.doc`، تصاویر و PDF بدون لایهٔ متنی صریحاً رد میشوند.

**استثنای ضروری pin:** بررسی معادل CI برای پنج constraint set ابتدا drift فقط در `constraints/audit.txt` نشان داد (`filelock` 4.5.3→4.6.1 و `platformdirs` 4.14.10→4.15.1). نخستین push فاز ۵ روی `23ed3b2a5c58c06cc1b8703188f65bb6fcbabab1` سپس در CI دقیق همان SHA بهدلیل انتشار نسخهٔ تازهٔ بالادستی `urllib3` 2.8.1 در مرحلهٔ pin check job `152333698942` رد شد؛ این شکست پنهان نشد و skip/timeout بهعنوان PASS گزارش نشد. با ابزار رسمی `tools/constraints.py --set audit` همان فایل دوباره بازتولید شد (`urllib3` 2.8.0→2.8.1)؛ هیچ بازه، وابستگی تازه، سیاست یا `pyproject.toml` تغییر نکرد. چهار set دیگر در هر دو مرحله `--check` سبز بودند. SHA نهایی اصلاحشده و CI دقیق آن پس از push در comment همان commit روی GitHub ثبت میشود.

همهٔ تحویلها در مخزن GitHub انجام شد؛ شواهد نهایی CI فاز ۵ نیز پس از push بهصورت comment همان commit در GitHub ثبت خواهد شد، نه بهصورت فایل محلی رهاشده.

---

## ۲. فایلهای تغییرکرده / اضافهشده

| فایل | تغییر |
|---|---|
| `src/drilling_intelligence/engineering/guided_source_import.py` | فایل جدید؛ فهرست فرمتها، استخراج بومی با `mineru_available=False`، بازبینی هش هنگام import و هنگام نمایش منبع، locator محلی، ایجاد DRAFT، و `decide_local_file_item` برای accept/edit/reject. |
| `src/drilling_intelligence/ui/authoring_pages.py` | `SourceExtractionPage` دارای Browse، انتخاب قالب، import فایل محلی، pane منبع تأییدشده با هش، و dispatch تصمیم براساس `is_local_file_locator` شد؛ مسیر قدیمی سند ثبتشده حفظ شد. |
| `tests/integration/test_guided_source_import.py` | فایل جدید؛ تست فرمتهای بومی، رد فرمتهای ناواجد، PDF بدون لایهٔ متنی، ساختار DRAFT، جلوگیری از تصمیم قدیمی روی locator محلی، تصمیمهای Program/Procedure، و رد فایل تغییرکرده/مسیر نسبی بدون root. |
| `tests/ui/test_authoring_pages.py` | تست end-to-end Qt برای import فایل محلی، نمایش locator/source pane، accept، و رد `.doc` اضافه شد؛ تست قدیمی registered-document نیز دوباره اجرا شد. |
| `constraints/audit.txt` | فقط با ابزار رسمی `tools/constraints.py --set audit` بهدلیل drift بالادستی `filelock`, `platformdirs` و سپس `urllib3` بازتولید شد؛ چهار set دیگر بدون تغییر و `--check` نهایی هر پنج set سبز شد. |
| `docs/exception_inventory.md` | فقط با ابزار رسمی `tools/exception_review.py --markdown ...` بازتولید شد (جابهجایی شمارهخطها و یک هندلر نمایش خطای جدید). |
| `DEVELOPMENT_STATUS.md`, `README.md`, `docs/PRODUCT_CAPABILITY.md`, `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md`, `docs/ENGINEERING_PROGRAM_PROCEDURE_MASTER_PLAN.md` | الحاقیهٔ تاریخدار فاز ۵ و بهروزرسانی ردیف فاز ۴ به QUALIFIED؛ اسناد تاریخی حذف نشدند. |
| `docs/mission-reports/PHASE5_GUIDED_SOURCE_IMPORT_2026-12-13.md` | همین گزارش (پیش از push، PARTIAL / CI-PENDING). |

---

## ۳. کنترلهای محلی

محیط محلی Linux فاقد کتابخانههای بومی Qt/OpenGL است. فقط در `/tmp/phase5venv` (نصب editable از `constraints/ui.txt` بهعلاوهٔ `pytest-xdist`) و `/tmp/phase5shims` (stubهای بومی تشخیصی) ابزار ساخته شد؛ هیچ فایل، pin، policy یا وابستگی مخزن تغییر نکرد. متغیرهای `QT_QPA_PLATFORM=offscreen`, `QT_OPENGL=software`, `LD_LIBRARY_PATH` فقط برای همان اجراها تنظیم شدند. اینها شواهد CI یا پذیرش Windows نیستند.

| دستور | نتیجه / exit |
|---|---|
| `ruff check .` | `All checks passed!` / 0 |
| `ruff format --check .` | `567 files already formatted` / 0 |
| `mypy --no-incremental` | `Success: no issues found in 44 source files` / 0 |
| `compileall -q src tests migrations tools` | exit 0 |
| `tools/constraints.py --set <set> --check` برای پنج set | چهار set در هر دو مرحله `is up to date`؛ `audit` دوبار بهدلیل drift بالادستی بازتولید و **پنج set `--check` نهایی سبز** / 0 |
| `alembic heads` | `0033 (head)` / 0 |
| `tools/dependency_audit.py` با `pip-audit==2.10.1` | `outcome: clean`, `findings: 0` برای `runtime`/`ui` / 0 |
| `tools/exception_review.py --check` | `183 broad handlers, every suppression documented` / 0 |
| تستهای هدفمند import/Qt/legacy/template | **12 passed / 0 failed / 0 skipped** / 0 |
| `tests/ui` کامل (offscreen Qt) + gate coverage | `tests/ui`: **69 passed / 0 skipped / 52 warnings**؛ selection coverage شامل تستهای Qt-policy: **214 passed / 0 skipped**؛ `qt/ui` **74.94% lines / 54.31% branches**؛ gate 70/40 و headroom 71/42 **PASS** / 0 |
| `pytest -c pyproject.toml -ra -n 2 --dist loadscope` کل suite | **3205 passed / 1 skipped / 0 failed / 53 warnings در 1283.77s** / exit 0 |
| `git diff --check` | خالی / 0 |
| `out/performance.json` | SHA-256 بدون تغییر `273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64` |

شفافیت: تنها skip کل suite مربوط به PostgreSQL است (`SQLite is the only currently qualified backend`) و **PASS محسوب نمیشود**. تستهای Qt محلی فقط با stubهای بومی `/tmp` اجرا شدند؛ شواهد نهایی Qt/Windows و Linux از CI دقیق SHA گرفته خواهد شد. هیچ تستی تضعیف، حذف، skip یا retry-suppress نشد.

---

## ۴. وضعیت CI دقیق SHA نهایی

این سند پیش از push نهایی نوشته شد؛ بنابراین شناسهٔ runها، شمارش چکها و SHA نهایی عمداً در اینجا ادعا نشده است. نخستین push آزمایشی روی `23ed3b2a5c58c06cc1b8703188f65bb6fcbabab1` با Linux run `49483851817` و Windows run `49483851773` آغاز شد؛ job `152333698942` (`test (cp3.11)`) بهدلیل pin drift بالادستی `urllib3` در مرحلهٔ `The pins still resolve to what the files say` **failure** شد و pytest همان job اجرا نشد. این نتیجه حذف یا به PASS تبدیل نشد. اصلاح فقط یک pin تولیدشده در commit بعدی است؛ CI دقیق SHA نهایی پس از push بهصورت **comment همان commit در GitHub** ثبت میشود (همان الگوی فاز ۲، ۳ و ۴) تا همهٔ تحویلها داخل GitHub بمانند و SHA آزمودهشده تغییر نکند. تا آن زمان وضعیت فاز ۵ **PARTIAL / CI-PENDING** است.

---

## ۵. دروازههای باقیمانده و محدودیت پذیرش

| دروازه | وضعیت |
|---|---|
| import بومی فایل محلی، provenance تأییدشده با هش، DRAFT، مرور Qt و تصمیمهای accept/edit/reject | **DONE — محلی**؛ CI نهایی در انتظار |
| مسیر قدیمی سند ثبتشده، نسخهٔ غیرواقعی، MinerU/OCR و مقادیر مهندسی | **بدون تغییر / رد صریح / NOT QUALIFIED** |
| CI دقیق SHA نهایی Linux + Windows | **CI-PENDING** |
| بقیهٔ PR #9، قالب شرکتی، محتوای کنترلشدهٔ دستورالعملها، محاسبات مهندسی | **PARTIAL / OWNER-GATED** |
| Windows 10/11 فیزیکی، نصب/اجرا/ارتقا/حذف installer، clean-machine RC | **NOT RUN / OWNER-GATED** |
| PostgreSQL | **NOT QUALIFIED**؛ تنها SQLite واجد شرایط است |
| MinerU/OCR با استنتاج واقعی و ground truth معتبر | **NOT RUN / NOT QUALIFIED** |
| پنج تصمیم مالک، export نهایی DOCX/PDF، مجوز استفادهٔ میدانی | **OWNER-GATED / بدون تغییر** |
| خطای تاریخی `0xC0000005` | محدود و مستند باقی ماند؛ شواهد CI جای پذیرش فیزیکی را نمیگیرد |

فاز ۵ فقط **یک برش محدود import و مرور منبع** است: تأیید فنی Program/Procedure، کاملبودن مهندسی سند، تولید دستورالعمل عملیاتی ایمن، installer و پذیرش میدانی همچنان خارج از این برشاند. «تأیید شده» در صورت سبزشدن CI فقط به artifact همین برش روی همان SHA نهایی اطلاق میشود، نه به کل محصول یا کل PR #9.
