# Prog-Proc — فاز ۲: گزارش نهایی CI روی SHA نهایی و اعلام «تأیید شده»

**تاریخ:** 2026-12-13 (UTC)<br>
**شاخهٔ فعال:** `arena/7d0bc413-prog-proc`<br>
**SHA مبنای شاخه / والد:** `d601b016423481ca4be77a284eaa550cce5d790e` روی `arena/5957b76d-prog-proc`<br>
**SHA آغاز فاز ۲ / فاز ۱ تأییدشده:** `2784beb88c131fb400f6ca28b864337a60591211`<br>
**SHA نهایی فاز ۲:** `7d8738faedd89cbb21c77415fe6271a3d538852a`<br>
**SHA از راه دور پس از push:** همان مقدار بالا، روی `refs/heads/arena/7d0bc413-prog-proc`<br>
**پیام commit:** `feat(ui): focus default Prog-Proc v1 navigation`<br>
**وضعیت تحویل:** **فاز ۲ برای پوستهٔ متمرکز Program/Procedure «تأیید شده / QUALIFIED» است**؛ مشروط به شواهد دقیق همان SHA نهایی در Linux و Windows که در ادامه آمده است. این تأیید، پذیرش فیزیکی Windows 10/11، installer، PostgreSQL، MinerU/OCR یا مجوز استفادهٔ میدانی نیست.

> این سند پس از push نهایی نوشته شد و عمداً untracked باقی ماند تا SHA دقیق آزموده‌شده تغییر نکند. گزارش پیادهسازی [`PHASE2_FOCUSED_SHELL_2026-12-13.md`](PHASE2_FOCUSED_SHELL_2026-12-13.md) داخل commit است و وضعیت «CI-PENDING» پیش از push را به‌صورت تاریخی نگه میدارد؛ این سند همان ثبت جداگانه و نهایی است.

---

## ۱. هویت، push و محافظت از مسیرها

| کنترل | نتیجه |
|---|---|
| `git branch --show-current` | `arena/7d0bc413-prog-proc` |
| `git rev-parse HEAD^` | `2784beb88c131fb400f6ca28b864337a60591211` |
| `git merge-base --is-ancestor origin/arena/7d0bc413-prog-proc HEAD` پیش از push | exit 0؛ fast-forward |
| دستور push | `git push origin arena/7d0bc413-prog-proc`؛ بدون force، بدون amend، بدون تعویض شاخه، بدون push به `main` |
| `git ls-remote` پس از push | `7d8738faedd89cbb21c77415fe6271a3d538852a` |
| شاخهٔ مادر از راه دور | بدون تغییر روی `d601b016...` |
| PR #6 / ساخت PR جدید | بدون تغییر / ساخته نشد |
| `out/performance.json` | دست‌نخورده؛ پیشوند SHA-256 محافظت‌شده `273e5038...` (مقدار کامل در گزارش فاز ۱) |
| `git stash list` | خالی؛ هیچ stash/reset مخرب/clean انجام نشد |
| `git diff --check` | خالی / exit 0 |
| وضعیت worktree پیش از نگارش این سند | پاک؛ پس از نگارش فقط همین فایل untracked است |

خلاصهٔ فارسی نتیجهٔ نهایی همچنین به‌صورت [comment همان commit](https://github.com/asgareyvazi/Prog-Proc/commit/7d8738faedd89cbb21c77415fe6271a3d538852a#commitcomment-215094825) با شناسهٔ `215094825` روی GitHub ثبت شد.

پیش از اعمال تغییرات فاز ۲، `git fetch --unshallow --no-tags origin` و سپس `git reset --mixed 2784beb...` برای همترازسازی غیرمخرب HEAD/index محلی با همان commit فاز ۱ که از قبل روی remote بود انجام شد؛ هیچ فایل کاری از بین نرفت و هیچ force-pushای رخ نداد.

---

## ۲. خلاصهٔ دقیق workflowها و شفافیت یک rerun

| Workflow | Run | Event | Attempt | نتیجهٔ نهایی |
|---|---|---|---|---|
| CI (Linux/Ubuntu) | [49248626678](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49248626678) | push | 1 | **success** |
| CI Windows | [49248626889](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49248626889) | push | 1 → 2 | **success** در attempt 2 |

API check-run‌ها برای همان SHA در پایان: **۳۰ چک**؛ ۲۹ `success`، ۱ `skipped` (job اختیاری و فقط‌خواندنی `Replay historical Linux shard evidence`)، **۰ failure**، **۰ error**.

### شکست attempt 1 ویندوز، بدون پنهانسازی

در attempt 1 همان SHA، job `windows ui (offscreen Qt, cp3.14)` با شناسهٔ [151512780707](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49248626889/job/151512780707) قرمز شد:

- `66 collected / 65 passed / 1 failed / 0 errors / 0 skipped`؛
- تست `tests/ui/test_qt_shutdown.py::test_a_gil_holding_callback_is_not_preempted_but_still_fails_closed` به‌دلیل `AssertionError: assert 'CPU_BLOCKED' in 'CPU_ARMED\n'`؛ خروجی فرزند `exit=4` و `deadline elapsed before release finished` داشت، یعنی خطای بومی/دو مالکیت ترمینال نبود؛
- همان job استرس خاتمه را **۵۰/۵۰** با `exit=4` / `0x00000004`، صفر native fault، صفر timeout و `stress step conclusion: PASSED` گذراند؛
- `windows ui (offscreen Qt, cp3.11)` همان attempt با ۶۶/۶۶ PASS سبز بود؛ Linux attempt 1 نیز success بود.

بدون تغییر کد، بدون commit یا push جدید و دقیقاً روی همان SHA، `gh run rerun 49248626889 --failed` اجرا شد. attempt 2 همان run ویندوز با ۱۵ job همگی `success` شد و نتیجهٔ کلی run به `completed/success` تغییر کرد. بنابراین شکست attempt 1 یک رقابت زمانی در تست قدیمی shutdown ارزیابی شد، نه نقص ناوبری فاز ۲؛ و شواهد نهایی exact-SHA از attempt 2 گرفته شده است.

---

## ۳. شمارش واقعی تست‌ها در SHA نهایی

| Lane / Job | Collected | Passed | Skipped | Failed / Errors | نتیجه |
|---|---:|---:|---:|---:|---|
| Linux `test (cp3.11)` job `151512779727` | 3179 | 3081 | 98 | 0 / 0 | exit 0؛ `dependency audit: no known vulnerabilities`؛ coverage کل ۷۲٪، full-suite ۷۳.۶۳٪ line / ۶۶.۴۴٪ branch |
| Linux `test (cp3.14)` job `151512779323` | 3179 | 3081 | 98 | 0 / 0 | exit 0 |
| `test Ubuntu 26.04 (cp3.14)` job `151512780031` | 3179 | 3178 | 1 | 0 / 0 | exit 0 |
| Ubuntu 26.04 Qt shard 0 job `151513271984` | 768 | 768 | 0 | 0 / 0 | exit 0 |
| Ubuntu 26.04 Qt shard 1 job `151513271970` | 811 | 811 | 0 | 0 / 0 | exit 0 |
| Ubuntu 26.04 Qt shard 2 job `151513272030` | 810 | 809 | 1 | 0 / 0 | exit 0 |
| Ubuntu 26.04 Qt shard 3 job `151513271986` | 790 | 790 | 0 | 0 / 0 | exit 0 |
| جمع چهار shard + reconciliation job `151524648697` | 3179 | 3178 | 1 | 0 / 0 | success |
| Windows `windows test (cp3.11)` job `151552060725` attempt 2 | 3179 | 3075 | 104 | 0 / 0 | exit 0 |
| Windows `windows test (cp3.14)` job `151552073230` attempt 2 | 3179 | 3075 | 104 | 0 / 0 | exit 0 |
| Windows UI `cp3.11` job `151552095086` attempt 2 | 66 | 66 | **0** | 0 / 0 | `pytest_result: PROCESS EXIT 0` |
| Windows UI `cp3.14` job `151551984618` attempt 2 | 66 | 66 | **0** | 0 / 0 | `pytest_result: PROCESS EXIT 0` |

همهٔ laneهای فوق `xfailed=0` و `xpassed=0` داشتند. `workbench (offscreen Qt, cp3.11/cp3.14)`، چهار `windows stability`، `clean install smoke` در Linux و Windows، `Windows run-card behavioral tests`، `Ubuntu 26.04 compatibility` و report attributionها نیز success شدند. Qt/UI coverage gate با ۷۳.۱۹٪ line / ۵۲.۰۵٪ branch بالاتر از آستانهٔ ۷۰/۴۰ PASS شد.

### علت skip‌ها، بدون تبدیل skip به PASS

- تنها skip اجرای کامل محلی و lane Qt-enabled Ubuntu 26.04 / شارد‌ها: `PostgreSQL is NOT QUALIFIED: SQLite is the only currently qualified backend`.
- ۹۸ skip در هر lane headless Linux و ۱۰۴ skip در هر lane headless Windows: skip‌های صریح وابسته به پلتفرم/وابستگی اختیاری، از جمله نبود Qt/امکان ساخت `QApplication` در lane headless، محدودیت symlink/امتیاز ویندوز، نبود `/proc` یا شرایط خاص فایل/پلتفرم، و PostgreSQL. اینها در JUnit و شمارش رسمی بهعنوان skip ثبت شدند و به PASS تبدیل نشدند.
- Windows UI دو نسخه Python: **صفر skip**؛ `unexpected Qt skips (Qt-enabled audit): []`.
- ۱ skip نهایی check-run‌ها: job اختیاری `Replay historical Linux shard evidence` که فقط‌خواندنی و از پیش مستثنی است.

---

## ۴. Windows UI و stress خاتمه در attempt نهایی

لاگ کامل job attempt 2 خوانده شد:

- `windows ui (offscreen Qt, cp3.11)` job `151552095086`: `66 collected / 66 passed / 0 failed / 0 errors / 0 skipped / exit 0 / runtime 105.652s`؛ `unexpected Qt skips: []`؛ استرس `50/50` با `exit=4`، `attempts=50 failures=0 native_faults=0 other_failures=0 timeouts=0 double_terminal_ownership=0 incomplete_transcripts=0 native_fault_rate=0.0%`؛ `stress step conclusion: PASSED`؛ artifact `16733146404` (۳۸٬۶۶۲ بایت).
- `windows ui (offscreen Qt, cp3.14)` job `151551984618`: `66 collected / 66 passed / 0 failed / 0 errors / 0 skipped / exit 0 / runtime 106.51s`؛ همان الگوی استرس ۵۰/۵۰ و `stress step conclusion: PASSED`؛ artifact `16736464416` (۳۸٬۶۹۳ بایت).

خطای تاریخی `0xC0000005` محدود و مستند باقی ماند؛ در SHA نهایی، ۱۰۰ تلاش استرس دو job ویندوز صفر native fault داشت. این شاهد CI است، نه پذیرش فیزیکی Windows 10/11.

---

## ۵. کنترلهای محلی پیش از push

محیط محلی Linux فاقد کتابخانه‌های بومی Qt/OpenGL بود؛ فقط در `/tmp/phase2venv` و `/tmp/phase2shims` یک venv و stubهای تشخیصی ساخته شد. هیچ pin، policy، وابستگی یا فایل مخزن تغییر نکرد.

| دستور | نتیجه / exit |
|---|---|
| `python -m ruff check .` | `All checks passed!` / 0 |
| `python -m ruff format --check .` | `557 files already formatted` / 0 |
| `python -m mypy --no-incremental` | `Success: no issues found in 44 source files` / 0 |
| `python -m compileall -q src tests migrations tools` | exit 0 |
| `python tools/constraints.py --set <set> --check` برای پنج set | پنج set «up to date» / 0 |
| `python -m alembic heads` | `0033 (head)` / 0 |
| `python tools/dependency_audit.py ...` | `outcome: clean`, `findings: []` / 0 |
| `pytest` هدفمند فاز ۲ | `35 passed` / 0 |
| `pytest -q tests/ui` | `66 passed, 52 warnings` / 0 |
| `pytest -c pyproject.toml -ra -n 2 --dist loadscope` کل suite | `3178 passed / 1 skipped / 0 failed / 53 warnings در 1346.15s` / 0 |
| `git fetch --unshallow --no-tags origin` + بازتولید `docs/exception_inventory.md` | خروج از shallow و ۱۸۰ هندلر بهروز / 0 |
| `git diff --check` | خالی / 0 |

شفافیت: نخستین اجرای کامل xdist پیش از unshallow و بازتولید inventory دو شکست محیطی/تولیدی داشت؛ یک اجرای تشخیصی `-n 4` نیز چهار شکست وابسته به بار/زمانبندی نشان داد که همان تست‌ها به‌صورت جداگانه `18 passed` شدند و اجرای نهایی `-n 2` کاملاً سبز شد. هیچ تستی تضعیف، skip یا حذف نشد.

---

## ۶. محدودهٔ تحویلشده و محدودیت تأیید

**DONE / تأییدشده با شواهد دقیق SHA نهایی:**

- لانچر `prog-proc-ui` اکنون `MainWindow(navigation_mode="focused")` میسازد؛
- ناوبری پیش‌فرض فقط ۱۰ برچسب مصوب Program/Procedure را نشان می‌دهد؛
- DDR، mud، trajectory، review/intelligence، engineering-design، analytics و سایر صفحات خارج از محدوده از ناوبری v1 پنهاناند، ولی همچنان ساخته، importپذیر و آزمونپذیراند؛
- ساخت مستقیم `MainWindow()` حالت تاریخی `full` را حفظ کرد؛
- تست‌های واقعی offscreen Qt، تست‌های سیاست ایستا، شواهد subprocess لانچر و بهروزرسانی اسناد جاری اضافه شدند؛
- `docs/exception_inventory.md` فقط از نظر شماره‌خط با ابزار رسمی بهروز شد؛
- هیچ تغییری در schema/migration، workflow CI، آستانهٔ coverage، policy بستهبندی/وابستگی، PR #6 یا `main` انجام نشد.

**PARTIAL / NOT RUN / OWNER-GATED:**

| مورد | وضعیت |
|---|---|
| Windows 10/11 فیزیکی، نصب/اجرا/ارتقا/حذف installer، clean-machine RC | **NOT RUN / فاز ۵ / OWNER-GATED** |
| PostgreSQL | **NOT QUALIFIED** |
| MinerU/OCR با استنتاج واقعی و ground truth معتبر | **NOT RUN / NOT QUALIFIED** |
| تصمیمهای پنج‌گانهٔ مالک، export کنترلشده، تکمیل فنی Program/Procedure، محاسبات مهندسی فراتر از `npt.hours_rollup`، مجوز استفادهٔ میدانی | **OWNER-GATED / بدون تغییر** |

عبارت «تأیید شده» در این سند فقط به **artifact فاز ۲ یعنی پوستهٔ متمرکز ناوبری + تست‌ها + اسناد روی SHA نهایی** و شواهد exact-SHA CI اطلاق می‌شود، نه به کل محصول، installer یا پذیرش میدانی.

---

## ۷. الحاقیهٔ تحویل در GitHub (2026-12-13)

بنا به دستور بعدی مالک («نیازی ب گوگل درایو نیست همه کارها رو در گیت هابم انجام بده / ادامه بده»)، این گزارش که ابتدا فقط بهصورت فایل محلی/untracked ارائه شده بود، اکنون در یک **commit فقط-مستندات** روی همان شاخهٔ فعال `arena/7d0bc413-prog-proc` به مخزن GitHub اضافه شد. هیچ سرویس ذخیرهسازی خارجی استفاده نشد.

- کد، تستها، policy وابستگی، workflow CI و SHA دقیق آزمودهشدهٔ فاز ۲ همچنان `7d8738faedd89cbb21c77415fe6271a3d538852a` هستند؛ شواهد بخشهای ۱ تا ۶ دقیقاً به همان SHA تعلق دارند.
- commit الحاقی فقط این سند را اضافه میکند و هیچ ادعای CI تازهای برای خود ایجاد نمیکند؛ شواهد نهایی فاز ۲ پیشتر روی همان SHA و نیز بهصورت [comment همان commit](https://github.com/asgareyvazi/Prog-Proc/commit/7d8738faedd89cbb21c77415fe6271a3d538852a#commitcomment-215094825) در GitHub ثبت شده است.
- جملهٔ بخش ۱ مبنی بر «untracked ماندن» وضعیت زمان نگارش اولیه را بهصورت تاریخی ثبت میکند و با این الحاقیه supersede میشود؛ متن تاریخی حذف نشد.
