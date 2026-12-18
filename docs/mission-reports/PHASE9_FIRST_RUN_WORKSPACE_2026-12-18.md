# Prog-Proc — فاز ۹: workspace پیشفرض اولین اجرا و بستن B-008 (برش محدود)

**تاریخ:** 2026-12-18 (زمان محلی کاربر؛ runtime و سرور GitHub هر دو ۱۸ دسامبر را نشان میدهند)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA فاز ۸ تأییدشده:** `c4ea3cb7c34c045c7c3e0b04de75f9e9ab599bda`<br>
**SHA نهایی فاز ۹:** پس از push، در comment همان commit روی GitHub ثبت میشود؛ داخل commit ادعا نمیشود.<br>
**وضعیت این سند:** **PARTIAL / CI-PENDING** — پیادهسازی، گیتهای محلی، پوشش selection و suite کامل محلی انجام شدهاند؛ «تأیید شده» فقط پس از CI دقیق همان SHA نهایی (سه workflow: CI، CI Windows، CI Windows Installer) اعلام خواهد شد.<br>
**دستور مالک:** «ادامه». تفویض اختیار قبلی پابرجاست؛ درخواست تأیید مجدد نشد، از Google Drive استفاده نشد، و تصمیم مالک تازهای دریافت نشد.

---

## ۱. محدودهٔ مصوب و تصمیم اجرایی

منبع محدوده: دو ردیف باقیماندهٔ **buildable** از `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` که در session قبل قفل شدند:

**(A) B-007 — بند «local app data workspace defaults» / «اولین اجرا» (بدون بخش فیزیکی):**

- **`_default_workspace_root()` در `ui/app.py`** — ریشهٔ workspace پیشفرض: اولویت با override محیطی `PROG_PROC_DEFAULT_WORKSPACE` (تست و نسخهٔ portable)، سپس `%LOCALAPPDATA%` در ویندوز، سپس `$XDG_DATA_HOME` و در نهایت `~/.local/share`؛ پسوند همیشه `Prog-Proc/workspace` است. **هرگز از tempdir استفاده نمیشود** (برخلاف مسیر موقت `--smoke-test`).
- **`_ensure_default_workspace()`** — اگر مسیر نبود `Workspace.open(create=True)` میسازد (marker + layout) و با لمس `.database` schema را دقیقاً مثل wheel نصبشده stamp میزند؛ اگر مسیر موجود بود `create=False` فقط validate میکند؛ اگر دایرکتوریِ بدون markerِ بیگانه بود **دست نمیزند** و `""` برمیگرداند؛ هر شکستی با `# noqa: BLE001` روی stderr گزارش و `""` برمیگرداند — launch هرگز بلاک نمیشود و shell خالیِ قبلی رفتارش عوض میکند.
- **سیمکشی در `main()`** — فقط وقتی `--workspace` غایب است، بعد از identity setterها و قبل از `_build_window`؛ متن help مسیر `--workspace` حالا default را توضیح میدهد. مسیر `--smoke-test` (early return) دستنخورده است.
- **تستها:** `tests/unit/test_first_run_workspace.py` (**۱۱ تست**: چهار شاخهٔ resolve، ساخت marker+schema، idempotence، امتناع از دایرکتوری بیگانه، degrade با stderr، و سه قرارداد `main()` با Qtِ mock — default در bare، بردِ explicit، degrade با `startup_workspace==""` و rc 0) + تست UI واقعیِ subprocess جدید در `tests/ui/test_prog_proc_launcher.py` (quit در ۵ ثانیه تا مسیر openِ زمانبندیشده واقعاً اجرا شود؛ ادعا: دایرکتوری default ساخته شده **و** برچسب workspace پنجره ریشهٔ default را نشان میدهد) + **ایزولهسازی env تست launcher موجود** (`PROG_PROC_DEFAULT_WORKSPACE` داخل sandbox تا هیچ تستی بیرون از sandbox بنویسد — assertionهایش دستنخورده).

**(B) B-008 — بستن ناسازگاری مستندات/تصمیم (بدون تغییر dependency/policy):**

- **ADR-64 در `docs/DECISIONS.md`** — release runtime نسخهٔ v1 برابر **CPython 3.11** (پین `ci-installer.yml` و بندهای audit B-008)؛ لایههای cp3.14 شواهد سازگاری هستند نه صلاحیت انتشار؛ `requires-python` همچنان `>=3.11`؛ تغییر release runtime بعدی نیازمند ADR جدید؛ ADR-0002 دستنخورده.
- **کامنت `pyproject.toml`** بازنویسی شد (بند `requires-python = ">=3.11"` عیناً همان است؛ فقط کامنت که ۳.۱۴ را «product target» میخواند اصلاح شد) و **تست هویت جدید** (`test_release_runtime_and_python_floor_are_locked_to_the_installer_pin`) سهگانهٔ floor، ارجاع ADR-64 و `python-version: "3.11"` داخل `ci-installer.yml` را قفل میکند.

**بدون تغییر:** schema/migration، بازه/policy وابستگی، آستانهٔ coverage، هویت بسته، CI policy؛ هیچ تستی تضعیف/حذف/skip/xfail نشد؛ `out/performance.json` دستنخورده (hash `273e5038…48f64`).

---

## ۲. شواهد و گیتهای محلی (تاریخ 2026-12-18)

| گیت / اجرا | نتیجه |
|---|---|
| `ruff check .` (با پین تجدیدشدهٔ 0.17.8) | **All checks passed** |
| `ruff format --check .` | **574 files already formatted** |
| `mypy` (مرز پیکربندی‌شدهٔ pyproject) | **Success: no issues found in 44 source files**؛ `app.py` جداگانه با `--strict` هم صفر خطا |
| `compileall src tests migrations` | **OK** |
| `tools/constraints.py --set … --check` (پنج set) | **audit/build/development/runtime/ui همه OK** — پیش از آن ریزش upstream رسماً بازتولید شد: audit `filelock 4.6.1→4.6.2` + `platformdirs 4.15.1→4.16.0`، development+ui `ruff 0.17.7→0.17.8` (فقط ابزار رسمی `tools/constraints.py`؛ بدون تغییر بازه/policy) |
| alembic heads | **تک head `0033`** |
| `docs/exception_inventory.md` (بازتولید رسمی) | **185 handler** (از ۱۸۴؛ +۱ handler جدید `_ensure_default_workspace`) + ۹ تست policy سبز |
| hash `out/performance.json` | **`273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64`** برابر مقدار محافظتشده |
| تستهای هدفمند (first_run + identity + launcher + workspace_config + main_window_mocked + exception + packaging + qt_termination) | **64 passed, 0 failed** |
| selection پوشش Qt (دستور عین CI: `tests/ui` + ۵×`test_qt_*` + ۷ boost) | **216 tests, 0 failed, 0 skipped** |
| `qt_coverage_gate.py` | **PASS — qt/ui 74.25% lines / 53.77% branches** ( gate 70/40 و headroom 71/42 هر دو ) |
| تلاش ۱ suite کامل (بدون xdist، تک‌پردازش) | **timeout در ۱۷۵۰ ثانیه** — صرفاً کندیِ محیط (venv بعد از پاکسازی `/tmp` بدون pytest-xdist ساخته شده بود)؛ افشا میشود، نتیجه محسوب نشد |
| **تلاش ۲ (نهایی) `pytest -n 2 --dist loadscope --junitxml=…`** | **3243 tests, 0 failures, 0 errors, 1 skipped / 1168.24s / exit 0** (جمع ۳۲۴۳ = ۳۲۴۲ pass + ۱ skipِ شرطیِ قدیمی؛ skip بهعنوان pass گزارش نشد؛ +۱۳ تست نسبت به فاز ۸ = ۱۱ first-run + ۱ identity + ۱ launcher) |

**بازسازی محیط (بدون تغییر مخزن):** venv جدید `/tmp/phase6venv` از cache پیپ + `constraints/ui.txt` + `pytest-xdist`/`pyyaml`؛ shims جدید `/tmp/phase6shims` با همان روش قبلی (stubهای نسخه‌دارِ `libGL`/`libEGL`/`libxkbcommon`/`libdbus-1` که نمادهای undefined را از خود کتابخانههای Qt استخراج میکنند — فقط برای import/اجرای offscreen).

---

## ۳. فایلهای تغییرکرده / اضافهشده

| فایل | تغییر |
|---|---|
| `src/drilling_intelligence/ui/app.py` | `_default_workspace_root` + `_ensure_default_workspace` + سیمکشی در `main()` + متن help `--workspace`؛ `from pathlib import Path` در سطح ماژول. |
| `pyproject.toml` | بازنویسی کامنت runtime (بند `requires-python` عیناً `">=3.11"`). |
| `docs/DECISIONS.md` | **ADR-64** — release runtime برابر CPython 3.11. |
| `tests/unit/test_first_run_workspace.py` | **جدید** — ۱۱ تست. |
| `tests/unit/test_prog_proc_product_identity.py` | +۱ تست قفل runtime/floor/ADR/pin. |
| `tests/ui/test_prog_proc_launcher.py` | ایزولهسازی env تست موجود + تست UI واقعیِ first-run (جدید). |
| `docs/exception_inventory.md` | بازتولید رسمی: **185**. |
| `constraints/audit.txt`, `constraints/development.txt`, `constraints/ui.txt` | بازتولید رسمی پس از ریزش upstream (فقط pin renewal). |
| `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` | note سربرگ 2026-12-18 + یادداشتهای تاریخدارِ اجرای B-007 و بستن B-008. |
| `docs/ENGINEERING_PROGRAM_PROCEDURE_MASTER_PLAN.md`, `docs/PRODUCT_CAPABILITY.md`, `DEVELOPMENT_STATUS.md`, `README.md` | addendumهای تاریخدار 2026-12-18. |
| `docs/mission-reports/PHASE9_FIRST_RUN_WORKSPACE_2026-12-18.md` | همین سند. |

---

## ۴. انجام نشده / صریحاً خارج از محدوده

پذیرش فیزیکی Windows 10/11، پذیرش نصب روی ماشین تمیز، **پذیرش کل B-007** (شامل پذیرش محتوا و قالبهای شرکتی که OWNER-GATED است)، UX هدایتشدهٔ اولین اجرا فراتر از ساخت (guided setup)، B-009 / PR #2 (parked)، باقیماندهٔ B-006 (owner-gated)، PR #10 (بستهشده در فازهای ۶/۷)، پذیرش نهایی DOCX/PDF، PostgreSQL، MinerU/OCR، پنج تصمیم مالک و استفادهٔ میدانی همچنان **NOT RUN / NOT QUALIFIED / OWNER-GATED** است. ادعای «تأیید شده» فقط پس از سبز شدن هر سه workflow روی یک SHA دقیق داده خواهد شد و شواهد نهایی در comment همان commit روی GitHub ثبت میشود.
