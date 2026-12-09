# گزارش مأموریت ۲۰۲۶-۱۱-۳۰ — ساخت feature-first محصول حفاری (FA)

**شاخهٔ مجاز:** `arena/5957b76d-prog-proc` — **main:** `85122e1a98087db4495b820a9a0ffae9009b7819` (دست‌نخورده)
**clone مأموریت:** `/tmp/Prog-Proc-mission5` — درخت تمیز، همهٔ تغییرات commit و push شده‌اند.
**فایل محافظت‌شده:** `out/performance.json` هرگز خوانده، ویرایش یا commit نشده؛ blob `df63b57fb2a3ff6c78ee7d974d62e074cd303601` بدون تغییر (فقط `git ls-tree`).
**head Alembic:** `0030` (بدون تغییر — این مأموریت schema اضافه نکرد).

## A. Verdict
**USABLE (اپلیکیشن دسکتاپ با صفحات واقعاً قابل استفاده)** — ۱۵ فاز با commitهای جداگانه push شدند؛ هر فاز در اپ قابل باز شدن و استفاده است. دادهٔ demo با برچسب SYNTHETIC؛ فقط `npt.hours_rollup` نسخهٔ ۱ قابل اجراست؛ سایر محاسبات OWNER-GATED هستند.

## B. ساخته‌شده در ۱۵ فاز
1. **Dashboard + Well Workspace:** متد `dashboard_summary` با KPIهای خوانده‌شده از registry (آخرین DDR، تعداد NPT باز، برنامه‌ها، رویه‌ها با وضعیت LINKED/STALE، survey runs، sectionها) + صفحهٔ Well Workspace با جدول sectionها و پنل اتصالات ماژول‌ها.
2. **Program Builder:** قالب حرفه‌ای ۱۷بخشی A–Q (family جدید `professional_drilling_program` نسخهٔ ۱)، پنل کاملیت با حالت هر section، validation، revision، export.
3. **Procedure Builder:** generate-from-Program (پیوند exact-revision با وضعیت LINKED/STALE/NONE و بدون relink خودکار) + execution record mode (append-only در provenance، بدون overwrite).
4. **Operations & NPT:** صفحهٔ اختصاصی با operationها، NPT، problemها و npt.hours_rollup نسخهٔ ۱ خوانده‌شده از رکورد محاسبه.
5. **Engineering Modules:** ۱۱ تب (BHA، اجزای BHA، Bit، Mud، Casing، Cement، Survey، Survey stations، Well Control، HSE، Equipment/rigs) — listerهای جدید برای casing/cement/well-control/HSE.
6. **Planning & Offsets:** plan-vs-actual خوانده‌شده از `plan_actual_summary` + offset wells همان field.
7. **Calculation gate:** بنر و جدول gate؛ فقط `npt.hours_rollup` نسخهٔ ۱ EXECUTABLE است.
8. **Analytics:** فقط دادهٔ verify‌شدهٔ ذخیره‌شده (رکورد محاسبه، NPT با durationهای stored، plan-vs-actual) — هرگز re-sum در UI.
9. **Document Center + Search:** اسناد ثبت‌شده + cross-module search با citation.
10. **AI Copilot:** grounded (ابتدا probe provider؛ بدون provider → status نه حدس؛ prompt فقط از hitهای با citation؛ non-authoritative).
11. **Import & Export:** صفحهٔ export JSON از viewهای read-only (not-an-engineering-record) + اشاره به workflowهای import موجود.
12. **Demo workspace:** دکمهٔ «New SYNTHETIC demo workspace…» — همهٔ رکوردها با برچسب SYNTHETIC.
13. **Module connections:** جدول اتصالات cross-module در Well Workspace.

## C. Inventory صفحات (status vocabulary)
Overview (USABLE)، Well Workspace (USABLE)، Operations & NPT (USABLE)، Engineering Modules (USABLE)، Planning & Offsets (USABLE)، Analytics (USABLE)، Document Center (USABLE)، Search (USABLE)، AI Copilot (USABLE — وابسته به provider)، Import & Export (USABLE)، Program Builder (USABLE)، Procedure Builder (USABLE)، Daily DDR + DDR Candidates + Batch DDR Import + Survey Import + Intake (USABLE — از قبل موجود)، Calculations (USABLE — فقط V1 قابل اجرا)، Sections / Plan vs Actual / Records / Evidence / Conflicts / Relations / History / Decision / Comparison / Report (READ-ONLY — از قبل موجود).

## D. تمامیت داده‌ها (integrity) — حفظ‌شده
- هیچ مقدار مهندسی اختراعی (مقدار، فرمول، واحد، threshold، استاندارد، دستورالعمل)؛ extracted ≠ verified؛ candidate ≠ accepted؛ بدون substitution silent برای revision؛ بدون overwrite silent رکوردهای manual/approved (execution record فقط append-only است).
- فقط `npt.hours_rollup` نسخهٔ ۱ قابل اجرا؛ همهٔ متدهای دیگر OWNER-GATED هستند (service gate قبل از خواندن input refuse می‌کند).
- دادهٔ demo با برچسب SYNTHETIC؛ فقط SQLite؛ DDR candidates تا زمان review به‌صورت کانديدا باقی می‌مانند.
- تعمیرات قابلیت‌اطمینان مأموریت قبلی حفظ شدند (stdlib `msvcrt.open_osfhandle`، reparse refusal با class 9، `O_BINARY`، batch atomic staging، append-only dispositions، pinned Qt CI، classification evidence).
- هیچ تستی weaken یا skip نشده؛ `docs/exception_inventory.md` پس از هر تغییر source بازتولید شد.

## E. Evidence محلی
- Testهای هدفمند: authoring/templates (۳۴ passed)، promotion modules (۹۹ passed)، search/documents/controller/ai (۸۲+۳۱۰ passed)، ui smoke (محلی skip — libGL در دسترس نیست؛ CI به‌صورت offscreen اجرا می‌کند)، تست inventory policy استثناها green.
- ruff check/format پاک.

## F. CI
- Linux و Windows CI روی SHA نهایی این گزارش — run IDها پس از push نهایی در بخش G درج می‌شوند.

## G. SHA نهایی و نتیجهٔ CI (exact-SHA)
- **SHA کد:** `472fe0e1b0d44b2bf4b1d264177ab3d1db9b572c` — Linux run 46384308370 و Windows run 46384308295 هر دو success.
- **SHA نهایی branch (پس از commit گزارش):** `1d51144c78021150abcd9ab76408cabccb1a62e9` — Linux CI run 46393475795 و Windows CI run 46393475791 هر دو روی همین SHA دقیق success بودند.
- runهای میانی: `a3808de` به علت korrektamente pin (lxml 6.2.1/coverage 7.18.0 upstream) و یک assertion UI (تعداد familyهای template) red بود؛ هر دو اصلاح و در `472fe0e` سبز شدند.
