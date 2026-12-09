# گزارش authoritative مأموریت ۲۰۲۶-۱۱-۳۰B — تکمیل عمیق محصول مهندسی حفاری (FA)

**شاخهٔ مجاز:** `arena/5957b76d-prog-proc` — **main:** `85122e1a98087db4495b820a9a0ffae9009b7819` (دست‌نخورده)
**clone مأموریت:** `/tmp/Prog-Proc-mission6` — درخت تمیز، همهٔ تغییرات commit و push شده.
**فایل محافظت‌شده:** `out/performance.json` هرگز خوانده/ویرایش نشده؛ blob `df63b57fb2a3ff6c78ee7d974d62e074cd303601` بدون تغییر (فقط `git ls-tree`).
**head Alembic:** `0030` (این مأموریت schema اضافه نکرد).

## A. هویت محصول و وضعیت جاری
Prog-Proc یک پلتفرم دسکتاپ Qt با مخزن SQLite محلی است که از «ثبت و بازبینی مدارک حفاری» به سمت «سیستم طراحی مهندسی حفاری» حرکت کرده است. هنوز یک سیستم طراحی کامل نیست؛ محاسبهٔ قابل‌اجرا: `npt.hours_rollup` v1 و `survey.minimum_curvature` v1.

## B. Inventory قابلیت‌های پیاده‌شده
- Workspace/Well/Field/Project/Section، intake و registry مدارک با versioning و provenance — USABLE.
- DDR authoring + lifecycle + batch import + candidates — USABLE (candidate تا human disposition).
- Operations/NPT/Events/Problems با semanticsِ یکدست confirmation status — USABLE.
- Program Builder با قالب ۱۷بخشی A–Q، panneau کاملیت، validation، revision، export — USABLE (ساختاری؛.async sezione‌ها با OWNER_DECISION_REQUIRED extinción هستند).
- Procedure Builder با ۱۶ family کنترل‌شده، generate-from-Program با پیوند exact-revision (LINKED/STALE/NONE)، execution record append-only — USABLE.
- Trajectory workspace با محاسبهٔ minimum-curvature v1 — USABLE (ژئومتری؛ بدون مدل عدم‌قطعیت survey).
- Engineering Modules (۱۱ تب read-only از رکوردهای ذخیره‌شده) — READ-ONLY.
- Planning & Offsets، Analytics، Document Center، Search، AI Copilot (grounded)، Import & Export — USABLE/READ-ONLY مطابق reality.

## C. Inventory محاسبات قابل‌اجرا
| متد | نسخه | ورودی | خروجی | وضعیت |
|---|---|---|---|---|
| `npt.hours_rollup` | 1 | رکوردهای NPT با duration و evidence | npt_hours + records | EXECUTABLE, تست‌شده |
| `survey.minimum_curvature` | 1 | stationها (MD/inc/az + واحد announce‌شده) | TVD/N/E/closure/DLS/VS per station | EXECUTABLE, cross-check با مدل برداری مستقل + closed-form |

سایر متدها OWNER-GATED هستند (gate در `engineering/service.py`).

## D. قابلیت‌های partial
- Program template ≠ برنامهٔ کامل؛ Procedure skeleton با placeholder ≠ رویهٔ operational کامل؛ listeٔ رکوردها ≠ ابزار design؛ survey ذخیره‌شده با trajectory محاسبه‌شده فرق دارد (حالا محاسبه }}- exists برای min-curvature)؛ summary export ≠ interchange کامل پروژه؛ copilot search-based ≠ تصمیم‌یار مهندسی.

## E. محدودیت‌های جاری
- فقط SQLite؛ OCR/MinerU NOT QUALIFIED؛ فقط دو متد محاسبه EXECUTABLE؛   advanced (torque & drag، surge/swab، stability، pore/fracture gradient، anti-collision، ISCWSA uncertainty، hydraulics models، casing design loads، cement volumes، well-control kills) NOT IMPLEMENTED یا OWNER-GATED؛ WITSML/LAS import NOT IMPLEMENTED؛ demo data فقط SYNTHETIC.

## F. قابلیت‌های جدید این مأموریت
1. Phase 0 repairs: semanticsِ open-NPT (CANDIDATE-based)، fix rendering survey run، اصلاح evidence CI گزارش قبلی.
2. Phase 5 core: موتور `survey.minimum_curvature` v1 + gate + persisting + صفحهٔ Trajectory + ۸ تست.
3. Phase 3: ۱۶ procedure family + generator family-mapped + ۳ تست.
4. Phase 15: demo workspace غنی SYNTHETIC با ۲ چاه و محاسبهٔ persist‌شده.

## G. Roadmap باقیمانده (اولویت‌دار)
1. Hydraulics engine (models با دامنهٔ announce‌شده) + Mud engineering workspace.
2. Casing design (load cases با design factors announce‌شده) + Cementing volumes.
3. Well-control calculation methods با method/version انتخابی.
4. Trajectory uncertainty (ISCWSA) و anti-collision.
5. WITSML/LAS interop با schema واقعی.
6. Torque & drag، surge/swab، stability.

## H. استفادهٔ محلی
```
pip install -e ".[dev,ui]"
QT_QPA_PLATFORM=offscreen python -m drilling_intelligence.cli.app   # یا لانچر UI
```

## I. Evidence مخزن و CI
- SHA نهایی شاخه (final/remote): `0fd94f10f2fa83eea96cdf114fc87dc4ee4be50a` (remote == local، worktree تمیز).
- main دست‌نخورده: `85122e1a98087db4495b820a9a0ffae9009b7819`.
- CI روی exact final SHA — Linux run **46431188151** = success، Windows run **46431188275** = success (۳۰/۳۰ check success؛ یک مورد optional skipped). به‌علاوه run cancelled میانی (`46431158859`/`46431158682`) مربوط به push میانی هستند و روی SHA نهایی green شده‌اند.
- SHAهای میانی این مأموریت: `0cf3e1e` (Phase 0)، `180cd76` (Phase 5 core)، `3560f5e` (Phase 3)، `29e1554` (Phase 15 + repair)، `56378d3` (lint)، `a6673c5` (report/capability)، `8c202a2`+`0fd94f1` (e2e assertion به‌روزرسانی + format).
