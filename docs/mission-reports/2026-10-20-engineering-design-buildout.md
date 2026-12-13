# مأموریت buildout مهندسی — ۲۰ اکتبر ۲۰۲۶

## نتیجهٔ اجرایی

این تغییر یک برش واقعی و پایدار از Mud Engineering را اضافه می‌کند، اما **محصول کامل مهندسی حفاری نیست** و هیچ نتیجه‌ای را برای field use تأیید نمی‌کند. migration افزایشی `0033` مدل‌های Mud Program، نمونهٔ خام rheology و hydraulic case/segment را می‌سازد. سرویس‌های تراکنشی برای ساخت/بازبینی/revision، fit، محاسبهٔ مشروط hydraulics، persistence و reopen/export افزوده شده‌اند. صفحهٔ Qt جدید `Mud Program & Hydraulics` از navigation اصلی قابل دسترسی است.

تمام fitها و hydraulic cases وضعیت‌های روشن `EXECUTED`, `NOT_QUALIFIED`, `NOT_REQUESTED`, `NOT_AUTHORIZED` را حفظ می‌کنند. نام واردشده برای author/reviewer فقط attribution است، نه احراز هویت. citation آزاد `UNVERIFIED_DECLARATION` می‌ماند و مقدار/حد/ضریب یا recommendation از دادهٔ غایب ساخته نمی‌شود.

## آنچه پیاده شد

- Mud Program revisioned با series/revision/supersedes، property target/min/max، واحد، source snapshot/missingness، review-state transition، و پیوند اختیاری به exact Drilling Program revision و `e_mud` section.
- نمونهٔ rheology خام با سرعت‌های متعدد، تاریخ دارای timezone، MD، instrument/geometry، calibration reference و source context. Fitهای Bingham، Newtonian، Power Law و Herschel–Bulkley؛ تبدیل dial فقط برای هندسهٔ صریح `FANN_R1_B1`. Bingham دو-نقطه‌ای قدیمی همچنان به‌عنوان arithmetic مجزا حفظ شد. هیچ‌کدام field-qualified نیستند.
- Solver محدود به steady fully-developed laminar pipe و concentric annulus، Newtonian Reynolds refusal بالای screening limit پیاده‌شده، explicit nozzle loss، surface loss، pump limit status و annular-friction/TVD ECD. عدم وجود surface loss system total را incomplete می‌گذارد. Non-Newtonian transition correlation پیاده نشده و صریحاً unchecked است.
- Hydraulic cases به exact Mud Program revision، rheology calculation/test، و اختیاری به BHA report/Bit record/component متصل می‌شوند؛ revision جدید prior case را supersede می‌کند، اما revision قبلی حذف نمی‌شود.
- UI برای create/revise/review، اجرای fit/case، history reopen و JSON export؛ revise از دادهٔ exact persisted case prefill می‌شود تا به inputهای جدید و بی‌ربط متکی نباشد.
- آزمون‌های مستقل synthetic شامل معادلات Newtonian pipe/annulus/nozzle/ECD، Buckingham–Reiner pipe check، صفر-yield annulus convergence، مرزهای رد، fit پارامترهای synthetic و مسیرهای persistence/reopen/dependency.

## ارزیابی صادقانهٔ قابلیت‌های وسیع‌تر

| حوزه | وضعیت فعلی | کار باقی‌مانده |
|---|---|---|
| Mud Program | Implemented, limited | منبع ثبت‌شده/verify‌شده، Procedure/DDR linkage، change-impact queue، plan-vs-actual و treatment/material balance وجود ندارد. |
| Rheology | Executable, NOT_QUALIFIED | correlation/method review کنترل‌شده، instrument calibration verification، independent field validation، temperature-dependent model و adequacy acceptance لازم است. |
| Hydraulics | Executable, laminar-only, NOT_QUALIFIED | turbulent/transition، eccentricity، rotation، transient/surge-swab، cuttings transport، bit/BHA geometry qualification، segment-to-depth reconciliation و pump/system qualification لازم است. |
| BHA/Bit | Existing records plus optional exact hydraulic links | ابزار assembly design/validation وجود ندارد؛ nozzle sizing/Cd باید explicit و منبع‌دار باشد. |
| Casing/Cementing/Well Control/HSE | سابقه/record و بعضی workflowهای جزئی | هیچ design engine یا field instruction جدیدی در این برش اضافه نشده است. |
| Trajectory | همان وضعیت قبلی؛ geometry-only و NOT_QUALIFIED | ISCWSA، anti-collision و qualification مستقل انجام نشده است. |
| PostgreSQL | NOT_QUALIFIED | migration صریحاً روی SQLite fail-closed است؛ هیچ PostgreSQL test/service run ادعا نمی‌شود. |
| Procedure/DDR/change impact | Integration ناقص | procedure approved/revision بی‌صدا relink نمی‌شود، اما workflow اثر تغییر Mud Program به این مصنوعات هنوز پیاده نشده است. |

## آزمون‌ها و حدود اجرا

- Local `ruff check` روی همهٔ فایل‌های تغییرکرده: PASS.
- `compileall`: PASS.
- Migration upgrade به `0033`، upgrade/downgrade/re-upgrade contract و schema parity برای SQLite: PASS.
- Unit و integration تست‌های مستقل rheology/hydraulics و persisted exact-link workflows: PASS.
- Full repository test suite: **PASS** — 3,165 collected, 3,086 passed, 79 skipped, 0 failed/errors, 0 xfailed/xpassed (runtime reported 2,202.5 s). این skipها به‌خودی‌خود قبولی نیستند؛ UI جدید به‌طور مشخص به‌علت نبود `libGL.so.1` skip شد.
- Qt واقعی روی این میزبان: **SKIPPED, نه PASS**؛ `PySide6.QtWidgets` به‌علت نبود `libGL.so.1` قابل load نیست. تست‌های Qt-enabled در Linux و Windows CI برای SHA پیاده‌سازی `d583f204c0f44b2a25e9af3e23f3991cb1bde611` موفق‌اند؛ physical desktop acceptance جداگانه باقی می‌ماند.
- CI روی commit نخست `2022216682a0d2dad1ffba4dd4468cb1377dff2b` دو regression قطعی یافت: تست UI به فیلد ناموجود `HydraulicCase.total_system_pressure_pa` اشاره می‌کرد (نتیجه در `outputs` ذخیره می‌شود) و Windows run-card هنوز migration head `0032` را hard-code کرده بود. هر دو در commit اصلاحیهٔ `d583f204c0f44b2a25e9af3e23f3991cb1bde611` رفع شدند.
- Linux CI برای SHA نهایی `d583f204c0f44b2a25e9af3e23f3991cb1bde611`: **PASS**، run `47756500941`؛ شامل test matrix CPython 3.11/3.14، Qt offscreen/workbench، compatibility، clean-install، attribution و چهار full-suite shard Qt-enabled. هر چهار shard بدون failure/error تمام شدند و reconciliation موفق بود.
- Windows CI برای همان SHA `d583f204c0f44b2a25e9af3e23f3991cb1bde611`: **PASS**، run `47756500953`؛ Windows test suite CPython 3.11/3.14، UI offscreen، run-card behavioral tests روی PowerShell 5.1 و 7، stability، clean-install و full-suite attribution همگی موفق شدند.
- در نتیجه CI لینوکس و ویندوز برای commit پیاده‌سازی `d583f204c0f44b2a25e9af3e23f3991cb1bde611` هر دو **PASS** هستند. این نتیجه، desktop فیزیکی/field qualification یا پشتیبانی PostgreSQL را تأیید نمی‌کند.

## حفاظت شاخه و workspace

فقط شاخهٔ `arena/5957b76d-prog-proc` استفاده شد؛ مبنای buildout `dff0365af2e606a1dc0d08c75f1d86bb6f0aed96` بود. commitهای پیاده‌سازی و اصلاحیه `2022216682a0d2dad1ffba4dd4468cb1377dff2b` و `d583f204c0f44b2a25e9af3e23f3991cb1bde611` روی همین شاخه push شدند و CI هر دو پلتفرم برای SHA دوم موفق است. `main` تغییر نکرد. حذف `out/performance.json` یک تغییر محافظت‌شدهٔ موجود در worktree است و عمداً restore، stage یا commit نشده؛ آن را برای پاک‌کردن وضعیت Git دست‌کاری نکنید. فایل‌های ignored و داده‌های workspace نیز عمداً حذف نمی‌شوند.
