# Prog-Proc — فاز ۱: گزارش پایانی CI روی SHA نهایی

**تاریخ:** 2026-12-13 (UTC)<br>
**شاخهٔ فعال نشست:** `arena/7d0bc413-prog-proc`<br>
**SHA نهایی push‌شده:** `2784beb88c131fb400f6ca28b864337a60591211`<br>
**SHA از راه دور پس از push:** همان مقدار بالا، روی `refs/heads/arena/7d0bc413-prog-proc`<br>
**والد / نوک شاخهٔ مادر:** `d601b016423481ca4be77a284eaa550cce5d790e` روی `arena/5957b76d-prog-proc`<br>
**پیام commit:** `Qualify Phase 1 launcher baseline and refresh drifted pins`<br>
**وضعیت تحویل:** فاز ۱ از نظر **CI دقیق SHA نهایی Linux + Windows سبز است**؛ پذیرش فیزیکی Windows 10/11 و installer همچنان **NOT RUN / فاز ۵** است. در زمان نگارش این گزارش، فاز ۲ آغاز نشده و نیازمند تأیید صریح مالک بود؛ مالک بعداً صریحاً فاز ۲ را آغاز و تأیید آن را به عامل سپرد.

> این سند ضمیمهٔ پس از push است و عمداً در همان commit تست‌شده قرار نگرفت تا SHA نهایی تغییر نکند. اسناد داخل commit، فاز ۱ را «ناکامل تا ثبت CI نهایی» اعلام کرده‌اند؛ این سند همان ثبت جداگانه است. worktree پس از push پاک بود؛ ایجاد این فایل یک سند محلی/untracked است و تغییری در کد، تست، policy یا SHA آزموده‌شده ایجاد نمی‌کند.

---

## ۱. Push و هویت دقیق

| کنترل | نتیجه |
|---|---|
| `git branch --show-current` | `arena/7d0bc413-prog-proc` |
| `git rev-parse HEAD^` | `d601b016423481ca4be77a284eaa550cce5d790e` |
| `git merge-base --is-ancestor HEAD^ HEAD` | exit 0؛ فرزند مستقیم و fast-forward |
| `git ls-remote` پیش از push | شاخهٔ فعال از راه دور وجود نداشت؛ شاخهٔ مادر روی `d601b016...` بود |
| دستور push | `git push -u origin arena/7d0bc413-prog-proc`؛ بدون force، بدون تغییر شاخه، بدون push به شاخهٔ مادر |
| `git ls-remote` پس از push | `2784beb88c131fb400f6ca28b864337a60591211` |
| `out/performance.json` | دستنخورده؛ SHA-256 `273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64` |

---

## ۲. workflowهای دقیق همان SHA

| Workflow | Run | Event | Attempt | نتیجه |
|---|---|---|---|---|
| CI (Linux/Ubuntu) | [49123444332](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49123444332) | push | 1 | **success** |
| CI Windows | [49123444388](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49123444388) | push | 1 | **success** |

API check-runها برای همان SHA: **۳۰ چک**؛ ۲۹ `success`، ۱ `skipped` (job اختیاری و فقط‌خواندنی `Replay historical Linux shard evidence`)، **۰ failure**، **۰ error**. هیچ run دیگری با `head_sha` این commit ثبت نشد؛ برخلاف مبنا، این بار شاهد checkout دقیق commit object است، نه merge commit رویداد PR. خلاصهٔ فارسی هم به‌عنوان [comment همان commit](https://github.com/asgareyvazi/Prog-Proc/commit/2784beb88c131fb400f6ca28b864337a60591211#commitcomment-214997255) روی GitHub ثبت شد.

---

## ۳. شمارش واقعی تست‌ها، بدون تبدیل skip به PASS

| Lane | Collected | Passed | Skipped | Failed / Errors | نتیجه |
|---|---:|---:|---:|---:|---|
| Linux `test (cp3.11)` | 3171 | 3077 | 94 | 0 / 0 | exit 0؛ `dependency audit: no known vulnerabilities`؛ coverage کل 72٪، full-suite 73.66٪ line / 66.49٪ branch |
| Linux `test (cp3.14)` | 3171 | 3077 | 94 | 0 / 0 | exit 0 |
| `test Ubuntu 26.04 (cp3.14)` | 3171 | 3170 | 1 | 0 / 0 | exit 0 |
| Ubuntu 26.04 Qt shard 0 | 765 | 765 | 0 | 0 / 0 | exit 0 |
| Ubuntu 26.04 Qt shard 1 | 811 | 811 | 0 | 0 / 0 | exit 0 |
| Ubuntu 26.04 Qt shard 2 | 808 | 807 | 1 | 0 / 0 | exit 0 |
| Ubuntu 26.04 Qt shard 3 | 787 | 787 | 0 | 0 / 0 | exit 0 |
| جمع چهار shard + reconciliation | 3171 | 3170 | 1 | 0 / 0 | `Ubuntu 26.04 Qt shard evidence reconciliation` success |
| Windows `windows test (cp3.11)` | 3171 | 3071 | 100 | 0 / 0 | exit 0؛ `dependency audit: no known vulnerabilities` |
| Windows `windows test (cp3.14)` | 3171 | 3071 | 100 | 0 / 0 | exit 0 |
| Windows UI `cp3.11` | 62 | 62 | **0** | 0 / 0 | `pytest_result: PROCESS EXIT 0` |
| Windows UI `cp3.14` | 62 | 62 | **0** | 0 / 0 | `pytest_result: PROCESS EXIT 0` |

همهٔ laneهای فوق `xfailed=0` و `xpassed=0` داشتند. jobهای `workbench (offscreen Qt, cp3.11/cp3.14)`، `clean install smoke` در Linux و Windows، `Windows run-card behavioral tests`، چهار `windows stability`، `Ubuntu 26.04 compatibility`، و دو report attribution نیز `success` شدند. ۹۴/۱۰۰ skip در laneهای full-suite و ۱ skip در Ubuntu 26.04/شارد‌ها به‌عنوان skip ثبت شدند و به PASS تبدیل نشدند؛ skip اختیاری replay شاهد هم جداگانه باقی ماند.

---

## ۴. Windows UI و stress خاتمه — همان SHA نهایی

لاگ کامل job `windows ui (offscreen Qt, cp3.11)` روی Windows Server 2022 / `windows-2022` و Python 3.11.9 خوانده شد:

- `62 passed, 52 warnings in 87.16s`؛ سپس totals رسمی: `collected 62 / passed 62 / failed 0 / errors 0 / skipped 0 / xfailed 0 / xpassed 0 / exit 0 / shell_exit 0 / session_exit 0` و `run_state: COMPLETED exit=0`.
- `unexpected Qt skips (Qt-enabled audit): []`.
- Stress گیتدار: ۲۵ تلاش `deadline` + ۲۵ تلاش `deadline-synthetic` = **۵۰/۵۰**، همگی `exit=4` / `0x00000004`.
- خلاصهٔ رسمی: `attempts=50 failures=0 native_faults=0 other_failures=0 timeouts=0 double_terminal_ownership=0 incomplete_transcripts=0 native_fault_rate=0.0%`؛ `stress step conclusion: PASSED`.
- artifact: `qt-windows-ui-logs-cp3.11`، ID `16680216336`، ۳۸٬۳۹۰ بایت.

همین الگو در `windows ui (offscreen Qt, cp3.14)` با Python 3.14.10 تکرار شد: ۶۲/۶۲ PASS، صفر skip، ۵۰/۵۰ `exit=4`، صفر native fault، `stress step conclusion: PASSED`، artifact ID `16679918511`، ۳۸٬۴۵۷ بایت. بنابراین خطای تاریخی `0xC0000005` روی `317c553...` در SHA نهایی تکرار نشد؛ ولی این شاهد CI است، نه پذیرش فیزیکی Windows 10/11.

---

## ۵. مقایسه با خط مبنا و کنترلهای محلی

| مورد | مبنای `d601b016...` | نهایی `2784beb...` |
|---|---|---|
| CI Linux | قرمز؛ pin drift و تست لانچر | **success** |
| CI Windows | قرمز؛ ۶۱/۶۲ تست UI | **success**؛ ۶۲/۶۲ در هر دو نسخه Python |
| علت تست لانچر | `topLevelWidgets()[-1]` یک `QFrame` با عنوان خالی بود | انتخاب `QMainWindow` و assert یک پنجرهٔ اصلی visible |
| Pinها | `idna`, `ruff`, `filelock`, `platformdirs` منحرف | چهار set با ابزار رسمی نوسازی؛ پنج set `--check` سبز |
| کل suite محلی | اجرای تکرشته timeout؛ اجرای موازی روی shallow clone ۲ شکست | پس از `git fetch --unshallow`: **3170 passed / 1 skipped / 0 failed / 53 warnings** با پیکربندی رسمی `pyproject.toml` |
| mypy / Ruff / Alembic / pip-audit | پس از نصب editable سبز | همان؛ `Success: no issues found in 44 source files`، `All checks passed!`، `0033 (head)`، `outcome: clean / findings: 0` |

---

## ۶. تصمیمها و دروازه‌های باقیمانده

- **فاز ۲ آغاز نشده است.** ادامه فقط با تأیید صریح مالک پس از این گزارش مجاز است.
- پذیرش انسانی Windows 10/11 64-bit، نصب/اجرا/ارتقا/حذف installer، و clean-machine release candidate همچنان **NOT RUN** و مربوط به فاز ۵ است؛ CI سبز جای آن را نمیگیرد.
- PostgreSQL، MinerU/OCR، محاسبات مهندسی فراتر از `npt.hours_rollup`، و تصمیمهای پنج‌گانهٔ مالک در `docs/PRODUCT_DECISIONS_REQUIRED.md` بدون تغییر باقی ماندند.
- `out/performance.json`، policy بستهبندی، schema، migration، workflowهای CI و رفتار محصول تغییر نکردند؛ تنها استثناهای تأییدشده، اصلاح test-only لانچر و نوسازی چهار pin بالادستی بود.
- این SHA نهایی است؛ هیچ amend، force-push، تعویض شاخه، یا commit بعدی برای «سبز نشان دادن» انجام نشد.
