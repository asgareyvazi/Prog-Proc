# گزارش مأموریت ۲۰۲۶-۱۱-۲۹A — ادامهٔ خودکار محصول مهندسی (FA)

**شاخهٔ مجاز:** `arena/5957b76d-prog-proc` — **main:** `85122e1a98087db4495b820a9a0ffae9009b7819` (دست‌نخورده)
**clone مأموریت:** `/tmp/Prog-Proc-mission4` — tree تمیز، همهٔ تغییرات commit و push شده.
**فایل محافظت‌شده:** `out/performance.json` هرگز خوانده نشده؛ blob `df63b57fb2a3ff6c78ee7d974d62e074cd303601` بدون تغییر.
**head Alembic:** `0030`.

## ۱. verdict
**PARTIALLY ACCEPTED** — تعمیر Windows با causa اصلی identificato و repair شد (Windows UI offscreen روی هر دو نسخهٔ Python سبز شد؛ Linux کل suite ۳۰۱۲ passed)، nhung صلاحیت نهایی exact-SHA هنوز در حال اجرا است؛ جزئیات در بخش ۴.

## ۲. تعمیرات کلیدی این مأموریت
- **Phase B (handle bridge):** causa اصلیِ خطای open_osfhandle استفاده از `ctypes.CDLL("msvcrt")` بود؛ حالا از ماژول stdlib `msvcrt.open_osfhandle` استفاده می‌شود. causa دوم — که با probe تشخیصیo در annotationهای CI identified شد — مقدار غلط کلاس `GetFileInformationByHandleEx` بود (class 2 یعنی FileNameInfo → خطای 234؛ مقدار صحیح FileAttributeTagInfo برابر 9 است). پس از این fix، windows ui offscreen cp3.11/3.14 هر دو success شدند.
- **Phase C:** بازبینی reparse-point حالا handle-based است؛ contrat امنیتی هر پلتفرم در `docs/PATH_TRAVERSAL_SECURITY_CONTRACT.md` مستند شد.
- **Phase D (survey SHA):** همهٔ مسیرهای خواندن بایت خام حالا `O_BINARY` دارند؛ ماتریس ۱۰ case‌ای D2 اضافه شد.
- **Phase F:** سیستم evidence حالا run interrupted را `BLOCKED` و run failed با evidence کامل را `FAIL` گزارش می‌کند (هرگز PASS؛ تست‌های جدید اضافه شد).
- **Phase H:** کاتالوگ فیلدهای DDR از ۵ به ۳۵ فیلد در ۸ خانواده گسترش یافت با contrat واحد صریح؛ واحد foreign یا مفقود → UNRESOLVED (هرگز تبدیل نمی‌شود).
- **Phase I:** corpus golden از ۳ layout به ۷ layout DDR با ground truth و ۲ سند non-DDR برای refusal اضافه شد.

## ۳. evidence محلی
unit (غیر-UI): ۱۰۷۴ passed؛ integration+engineering: ۱۸۱۷ passed، ۱ skipped؛ ruff و mypy پاک.

## ۴. evidence CI
- Linux run 46236907072 (SHA `afc6b89d`): test cp3.11 = 3012 passed، 0 failed، 94 skipped — اما job به causa skipهای جدید windows-only fail شد که در `16bf23c4` در allowlist ثبت شد.
- Windows run 46234649645 (SHA `a9c67f64`): windows ui offscreen cp3.11/3.14 success، run-card و stability و smoke success؛ windows test به causa ruff format fail شد که در `a8003a7c` repair شد.
- run نهایی exact-SHA روی `16bf23c4` در لحظهٔنگارش در حال اجرا است؛ نتیجهٔ نهایی در پاسخٔ Arena.

## ۵. محدودیت‌های باقیمانده
- صلاحیت exact-SHA نهایی Linux/Windows روی SHA نهایی در حال rerun.
- OCR/MinerU: NOT QUALIFIED؛ محاسبات: فقط `npt.hours_rollup` نسخهٔ ۱؛ بک‌اند qualified فقط SQLite؛ قابلیت‌های enterprise NOT QUALIFIED؛ physical Windows display جدا از offscreen.
