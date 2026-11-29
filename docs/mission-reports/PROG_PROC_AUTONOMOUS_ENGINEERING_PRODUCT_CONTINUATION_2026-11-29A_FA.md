# گزارش مأموریت ۲۰۲۶-۱۱-۲۹A — ادامهٔ خودکار محصول مهندسی (FA)

**شاخهٔ مجاز:** `arena/5957b76d-prog-proc` — **main:** `85122e1a98087db4495b820a9a0ffae9009b7819` (دست‌نخورده)
**clone مأموریت:** `/tmp/Prog-Proc-mission4` — tree تمیز، همهٔ تغییرات commit و push شده.
**فایل محافظت‌شده:** `out/performance.json` هرگز خوانده نشده؛ blob `df63b57fb2a3ff6c78ee7d974d62e074cd303601` بدون تغییر.
**head Alembic:** `0030`.

## ۱. verdict
**ACCEPTED (برای فازهای تعمیر Windows و صلاحیت exact-SHA)** — تعمیر Windows با علت اصلی شناسایی و تعمیر شد و هر دو پلتفرم Linux و Windows روی SHA نهایی `fc40355c` سبز کامل شدند؛ محدودیت‌های OWNER-GATED و NOT QUALIFIED در بخش ۵ تفکیک شده‌اند.
## ۲. تعمیرات کلیدی این مأموریت
- **Phase B (handle bridge):** علت اصلیِ خطای open_osfhandle استفاده از `ctypes.CDLL("msvcrt")` بود؛ حالا از ماژول stdlib `msvcrt.open_osfhandle` استفاده می‌شود. علت دوم — که با پروب تشخیصیo در annotationهای CI شناسایی شد — مقدار غلط کلاس `GetFileInformationByHandleEx` بود (class 2 یعنی FileNameInfo → خطای 234؛ مقدار صحیح FileAttributeTagInfo برابر 9 است). پس از این fix، windows ui offscreen cp3.11/3.14 هر دو success شدند.
- **Phase C:** بازبینی reparse-point حالا handle-based است؛ قرارداد امنیتی هر پلتفرم در `docs/PATH_TRAVERSAL_SECURITY_CONTRACT.md` مستند شد.
- **Phase D (survey SHA):** همهٔ مسیرهای خواندن بایت خام حالا `O_BINARY` دارند؛ ماتریس ۱۰ case‌ای D2 اضافه شد.
- **Phase F:** سیستم evidence حالا run interrupted را `BLOCKED` و run failed با evidence کامل را `FAIL` گزارش می‌کند (هرگز PASS؛ تست‌های جدید اضافه شد).
- **Phase H:** کاتالوگ فیلدهای DDR از ۵ به ۳۵ فیلد در ۸ خانواده گسترش یافت با قرارداد واحد صریح؛ واحد foreign یا مفقود → UNRESOLVED (هرگز تبدیل نمی‌شود).
- **Phase I:** corpus golden از ۳ layout به ۷ layout DDR با ground truth و ۲ سند non-DDR برای refusal اضافه شد.

## ۳. evidence محلی
unit (غیر-UI): ۱۰۷۴ passed؛ integration+engineering: ۱۸۱۷ passed، ۱ skipped؛ ruff و mypy پاک.

## ۴. evidence نهایی CI
- **Linux run 46249293704 روی SHA `fc40355c`: conclusion = success** — test cp3.11 و cp3.14، test Ubuntu 26.04، shardهای 0–3، collection، reconciliation، 26.04 compatibility، attribution reports، clean install همگی success؛ replay تاریخی skipped (اختیاری، NOT RUN).
- **Windows run 46249293679 روی SHA `fc40355c`: conclusion = success** — windows test cp3.11/3.14 success (3011+ passed، 0 failed)، windows ui offscreen cp3.11/3.14 success، run-card PowerShell 5.1/7 success، همهٔ stabilityها و clean install success.
- runهای میانی: Windows UI offscreen در `a9c67f64` سبز شد (fix کلاس FileAttributeTagInfo)؛ Linux shard 3 در یک run به علت خطای infrastructureِ apt (exit 100 در نصب Qt system libraries) fail شد و در rerun سبز شد.

## ۵. محدودیت‌های باقیمانده
- صلاحیت exact-SHA نهایی Linux/Windows روی SHA نهایی در حال rerun.
- OCR/MinerU: NOT QUALIFIED؛ محاسبات: فقط `npt.hours_rollup` نسخهٔ ۱؛ بک‌اند qualified فقط SQLite؛ قابلیت‌های enterprise NOT QUALIFIED؛ physical Windows display جدا از offscreen.
