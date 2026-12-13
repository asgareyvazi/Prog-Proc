# Prog-Proc — فاز ۱: خط مبنا، CI و قرارداد محصول

**تاریخ:** 2026-12-13 (UTC)<br>
**شاخهٔ فعال نشست:** `arena/7d0bc413-prog-proc`<br>
**commit مبنا / والد شاخه:** `d601b016423481ca4be77a284eaa550cce5d790e` (همان نوک `arena/5957b76d-prog-proc`)<br>
**وضعیت worktree در آغاز:** clean؛ `git status --porcelain=v1 --untracked-files=all` خالی بود<br>
**فایل محافظت‌شده:** `out/performance.json` دستنخورده، SHA-256 `273e503876b20098ed618de903cb67b37f94a224fa78262d63d13559a2b48f64`<br>
**حکم خط مبنا:** **INCOMPLETE**؛ صلاحیت نهایی فاز ۱ فقط پس از ثبت CI معتبر روی SHA نهایی تغییرات، در گزارش جداگانه همان SHA اعلام میشود.

> یادداشت تحویل، نام شاخهٔ `arena/5957b76d-prog-proc` را گفته بود؛ نشست فعلی روی شاخهٔ `arena/7d0bc413-prog-proc` است. کاربر تأیید کرد بدون تعویض شاخه، روی شاخهٔ فعال ادامه دهیم. هیچ `reset`، `clean`، `stash`، بازنویسی تغییرات موجود، تغییر `main` یا force-push انجام نشد.

---

## ۱. تثبیت وضعیت و شواهد دقیق SHA مبنا

| مورد | مقدار / نتیجه |
|---|---|
| `git branch --show-current` | `arena/7d0bc413-prog-proc` |
| `git rev-parse HEAD` | `d601b016423481ca4be77a284eaa550cce5d790e` |
| history محلی | shallow/grafted؛ تنها همان commit |
| `git ls-remote origin refs/heads/arena/5957b76d-prog-proc` | `d601b016423481ca4be77a284eaa550cce5d790e` |
| وضعیت CI روی SHA دقیق مبنا | ۴ workflow run، همگی `failure` |

### CI دقیق `d601b016...` — ثبت بدون حدس

| Workflow | Run | Event | نتیجهٔ کلی | شکست‌های اصلی |
|---|---|---|---|---|
| CI Windows | [49076390788](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49076390788) | push | **failure** | `windows ui (offscreen Qt, cp3.11)` و `cp3.14`: 62 collected، 61 passed، **1 failed**، 0 skipped؛ تست `test_launcher_starts_real_qt_window_and_uses_production_shutdown` با `AssertionError: assert False` |
| CI Windows | [49076394689](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49076394689) | pull_request | **failure** | همان شکست UI در cp3.11/cp3.14 |
| CI | [49076390753](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49076390753) | push | **failure** | `test (cp3.11)` در step «The pins still resolve to what the files say» پیش از pytest شکست خورد؛ jobهای Qt/workbench/shard/report نیز بهدلیل همان تست لانچر یا وابستگی به آن قرمز شدند |
| CI | [49076394703](https://github.com/asgareyvazi/Prog-Proc/actions/runs/49076394703) | pull_request | **failure** | همان الگو |

Jobهای موفق در همان SHA: Windows core `cp3.11`/`cp3.14`، clean-install smoke، run-card PowerShell، stability jobs، Windows attribution report و برخی Linux shardها. **هیچ skip به PASS تبدیل نشد.** شکست UI، skip نبود؛ لاگ کامل job مذکور `skipped: 0` و `run_state: COMPLETED exit=1` را نشان میدهد.

لاگ کامل همان Windows UI job همچنین نشان میدهد stress گیتدار `deadline` و `deadline-synthetic`، ۵۰/۵۰ تلاش را با `exit=4`، صفر native fault، صفر timeout، صفر مالکیت دوگانه و `stress step conclusion: PASSED` به پایان رسانده است. بنابراین قرمزی job بهدلیل assert تست لانچر است، نه تکرار `0xC0000005`؛ ولی این شاهد جای CI نهایی روی تغییرات فاز ۱ را نمیگیرد.

> **تفاوت دقیق eventها:** لاگ checkout دو run مربوط به `pull_request` نشان میدهد که GitHub Actions بهجای `d601b016...`، merge commit `7cce81959e091355808c112ee6d25f2daddd6aa8` با والدین `317c553...` و `d601b016...` را چکアウト کرده است. API چهار run را با `head_sha=d601b016...` گزارش میکند، اما تنها دو run `push` دقیقاً همان commit object را checkout میکنند. بررسی `git rev-parse` نشان داد tree هر دو یکی است: `18ce2fb97ddff3c02f8d99d5c666c6122f322560`؛ یعنی runهای PR همان محتوای فایلها را آزمودهاند ولی شاهد commit-object دقیق نیستند. شواهد دقیق SHA مبنا از runهای push گرفته شده و runهای PR جداگانه بهعنوان شواهد merge-commit با tree یکسان ثبت شدند.

---

## ۲. شکست Windows قدیمی روی `317c553...` — محدودکردن با شواهد

| مورد | مقدار |
|---|---|
| SHA کامل | `317c55365319af61138000664293ae2d84e27a6e` |
| شاخهٔ تاریخی | `arena/01a0c936-prog-proc` |
| پیام commit | `V8.15: keep the access violation fail-closed` |
| Windows run | [39208929500](https://github.com/asgareyvazi/Prog-Proc/actions/runs/39208929500) — **failure** |
| job شکستخورده | `windows ui (offscreen Qt)`، job `117917753945` |
| Linux run همان SHA | [39208929562](https://github.com/asgareyvazi/Prog-Proc/actions/runs/39208929562) — success |
| Windows core jobs همان SHA | `cp3.11` و `cp3.14` success |
| تست شکستخورده | `tests/ui/test_qt_shutdown.py::test_production_deadline_exits_4_and_the_parent_bounds_the_wait` |
| خروجی child | `3221225477` = `0xC0000005` / `STATUS_ACCESS_VIOLATION`، نه exit قراردادی `4` |
| شمارش UI job | 22 collected، 21 passed، 1 failed، 0 skipped، 0 errors، 53.271 s |
| frameهای faulthandler | `finish_qt_application` → `application_shutdown` → `production_deadline` → `main` |
| markerها | `REAL_QTHREAD`, `LOOP_STARTED`, `QUIT_REQUESTED`, `ABOUT_TO_QUIT_WINDOW_VALID`, `EXEC_RETURNED` |

تفسیر مستندشده در `END_TO_END_FINAL_REPORT.md` و `V8.17_FINAL_REPORT.md`: دو مسیر پایانِ فرایند، یکی از طریق `os._exit`/`ExitProcess` و دیگری `TerminateProcess`، همزمان process را خاتمه میدادند؛ `ExitProcess` به DLLها `DLL_PROCESS_DETACH` میداد در حالی که نخ GUI داخل callback Qt/Python بود. اصلاح بعدی: تکمالکیت خاتمه (`_TerminalExit`)، `TerminateProcess` بهجای `ExitProcess` روی Windows، و predicate سختگیر `is_fail_closed_shutdown_exit` که فقط `int 4` را میپذیرد.

در کد فعلی `d601b016...` این سازوکارها وجود دارند و annotationهای Windows همان SHA نشان میدهند ۱۰/۱۰ تلاش `shutdown-stress` با `exit=4` و بدون native fault بوده است. **اما:** این شواهد جای تأیید Windows روی SHA نهایی تغییرات این فاز را نمیگیرد؛ پذیرش فیزیکی Windows 10/11 نیز همچنان **NOT RUN** است و به فاز ۵ موکول میماند.

---

## ۳. علت شکست فعلی لانچر — بازتولید محلی، بدون حدس

تست `tests/ui/test_prog_proc_launcher.py` در child process، `QApplication.topLevelWidgets()[-1]` را بهعنوان پنجرهٔ اصلی فرض میکرد. با یک محیط Qt offscreen موقت در `/tmp` (شامل shim کتابخانههای سیستمی؛ **نه CI و نه جایگزین Windows**) بازتولید شد:

- تعداد top-level widgetها: **۶۰**
- `MainWindow` با عنوان `Prog-Proc — Drilling Program & Procedure Authoring`: اندیس **۱۸** و `isVisible=True`
- اندیس ۵۹: `QFrame` با عنوان خالی `''` و `visible=False` — یک popup/frame کمکی Qt
- نتیجه: `assert evidence["window_title"].startswith("Prog-Proc")` → `AssertionError: assert False`، دقیقاً خط ۷۸ تست

بنابراین شکست، نقص انتخاب پنجره در تست است، نه نقص هویت محصول یا مسیر shutdown. اصلاح انجامشده: بهجای `windows[-1]`، پنجرهٔ `QMainWindow` از میان `topLevelWidgets()` انتخاب میشود و تست علاوه بر عنوان، `main_window_count == 1` و `main_window_visible is True` را نیز تأیید میکند. ادعاهای هویت، shutdown و exit code بدون تضعیف باقی ماندند.

---

## ۴. انحراف pinهای وابستگی — شواهد و تصمیم

اجرای `python tools/constraints.py --set <name> --check` در محیط محلی، پیش از تغییر:

| Set | تفاوت |
|---|---|
| runtime | `idna 3.21 → 3.22` |
| development | `idna 3.21 → 3.22`، `ruff 0.17.6 → 0.17.7` |
| ui | `idna 3.21 → 3.22`، `ruff 0.17.6 → 0.17.7` |
| build | بدون تفاوت |
| audit | `filelock 4.3.3 → 4.5.3`، `idna 3.21 → 3.22`، `platformdirs 4.14.9 → 4.14.10` |

این همان دلیلی است که step «The pins still resolve to what the files say» در `test (cp3.11)` پیش از اجرای pytest قرمز میشد. کاربر صراحتاً نوسازی چهار pin بالادستی را تأیید کرد. نوسازی فقط با ابزار رسمی مخزن انجام شد؛ `pyproject.toml`، workflowهای CI، schema، migration و بستهبندی تغییر نکردند. پس از نوسازی، `--check` برای هر پنج set عبارت `is up to date` داد.

---

## ۵. فهرست نقصها / تصمیمهای باز

| # | مورد | وضعیت |
|---|---|---|
| D1 | فرض نادرست `topLevelWidgets()[-1]` در تست لانچر | **FIXED** در این commit؛ تست تقویت شد |
| D2 | انحراف pinها نسبت به metadata بالادستی | **FIXED** با تأیید کاربر و ابزار مخزن |
| D3 | `0xC0000005` تاریخی روی `317c553...` | **BOUNDED**؛ مکانیسم اصلاحشده در کد فعلی حاضر است و Windows UI job روی `d601b016...` ثبت کرده ۵۰/۵۰ stress با `exit=4` و صفر native fault؛ ولی تأیید نهایی Windows روی SHA جدید فاز ۱ همچنان لازم است |
| D4 | CI دقیق `d601b016...` قرمز | ثبت شد؛ باید روی SHA نهایی تغییرات دوباره خوانده شود |
| D5 | پذیرش فیزیکی Windows 10/11، installer، ارتقا و حذف | **NOT RUN / فاز ۵ / تصمیم مالک** |
| D6 | مغایرت نام شاخه در متن تحویل | با تأیید کاربر، شاخهٔ فعال نشست مبنا قرار گرفت؛ شاخه عوض نشد |
| D7 | `out/performance.json` | محافظتشدہ؛ hash بالا دوباره بررسی خواهد شد |
| D8 | تبدیل skip به PASS | رخ نداد؛ UI job مذکور `skipped: 0` داشت |

تصمیمهای باز برای فازهای بعدی: شروع فاز ۲ فقط با تأیید کاربر؛ سیاست installer/انتشار در فاز ۵؛ پذیرش انسانی Windows؛ و هرگونه تغییر تازه در dependency policy نیازمند شواهد و تأیید جداگانه است.

---

## ۶. کنترلهای انجامشده پیش از push

| کنترل | نتیجهٔ محلی |
|---|---|
| `ruff check .`، `ruff format --check .` با `ruff==0.17.7` | `All checks passed!`؛ `553 files already formatted` |
| `tools/constraints.py --set ... --check` برای پنج set | پنج بار `is up to date` |
| `compileall -q src tests migrations tools` | exit 0 |
| `python -m mypy` پس از نصب editable همانند CI | `Success: no issues found in 44 source files` |
| `alembic heads` | `0033 (head)`، یک head |
| `tools/dependency_audit.py` با `pip-audit==2.10.1` | `outcome: clean`؛ `findings: 0` برای `constraints/runtime.txt` و `constraints/ui.txt` |
| تست هدف + تستهای unit لایهٔ Qt/lifetime | `121 passed` |
| کل `tests/ui` با Qt offscreen و shim موقت | `62 passed`؛ صفر skip |
| کل suite محلی پس از رفع shallow-clone | `3170 passed, 1 skipped, 0 failed`؛ skip مربوط به PostgreSQL به PASS تبدیل نشد |
| `git diff --check` | exit 0 |
| `out/performance.json` | در diff نیست؛ hash برابر `273e5038...` |

**نتیجهٔ ناموفق محلی که پنهان نشد:** نخستین اجرای تکرشتهٔ کل suite پس از ۱۵۰۰ ثانیه و ۵۹٪ پیشرفت، با timeout متوقف شد؛ شاهد PASS نیست. اجرای موازی بعدی روی همان checkout کمعمق `3167 passed / 2 failed / 2 skipped` داد: دو شکست در `tests/unit/test_report_integrity.py` بهدلیل نبود objectهای تاریخی در clone shallow بود و یکی از skipها نیز همان علت را داشت. برای بررسی، `git fetch --unshallow --no-tags origin` اجرا شد؛ این فقط objectهای Git را تکمیل کرد و worktree، شاخه و فایلهای تغییرکرده را عوض نکرد. سپس پنج تست `test_report_integrity.py` با `5 passed` و کل suite موازی با `3170 passed / 1 skipped / 0 failed / 137 warnings` در ۹۷۱٫۹۲ ثانیه سبز شد. `pytest-xdist` فقط در محیط تشخیصی `/tmp` نصب شد و وارد policy وابستگی مخزن نشد.

**یادداشت صادقانه درباره mypy محلی:** نخستین اجرای `python -m mypy` در همان محیط موقت، قبل از `pip install --no-deps -e .`، با `PYTHONPATH` تنظیمشده ۲۹۷ خطا در ۳۱ فایل خارج از مرز پیکربندیشده نشان داد؛ CI همان دستور را پس از نصب editable و بدون تغییر کد، `Success` اعلام کرده بود. پس از نصب editable در محیط تشخیصی، همان نسخه `mypy==2.4.1` محلی نیز `Success: no issues found in 44 source files` داد. علت، تفاوت resolved imports در محیط محلی بود نه نقص محصول؛ هیچ تغییری در `pyproject.toml`، workflow یا کد برای پنهانکردن آن انجام نشد.

لاگ کامل job `windows ui (offscreen Qt, cp3.11)` روی SHA مبنا اکنون خوانده شد (پیشتر فقط annotation در دسترس بود). خطای دقیق: `''.startswith('Prog-Proc')` → `AssertionError: assert False`؛ شمارش: 62 collected / 61 passed / 1 failed / 0 skipped / 0 errors / 0 xfail / 0 xpass. همان job، stress گیتدار `deadline` و `deadline-synthetic` را ۵۰/۵۰ بار با `exit=4`، صفر native fault، صفر timeout و صفر مالکیت دوگانه ثبت کرده است: `stress step conclusion: PASSED`.

> نتیجهٔ CI روی SHA نهایی این تغییرات، پس از push در گزارش تکمیلی همان SHA ثبت میشود. این سند عمداً ادعای سبز بودن SHA بعدی را نمیکند.

**بهروزرسانی اسناد این فاز:** جملهٔ قدیمی `README.md` دربارهٔ «verified baseline» حذف نشد؛ یک بند تاریخدار و صریح در بالای آن اضافه شد که شاخهٔ فعال، قرمزی CI مبنا و ناکامل بودن فاز ۱ را مشخص میکند. `DEVELOPMENT_STATUS.md` نیز تاریخ، شاخه و کنترل تحویل را با شاخهٔ فعال نشست هماهنگ کرد، ولی متن تاریخی و قواعد حفاظت را حفظ نمود. در `docs/PRODUCT_DECISIONS_REQUIRED.md` فقط یک ضمیمهٔ تاریخدار غیرشمارهدار اضافه شد؛ پنج تصمیم مالک، فهرست قابلیتهای مستثنا و تستهای مربوط بدون تغییر ماندند. `13 passed` برای تستهای `test_product_decisions.py` و `test_report_integrity.py` پس از این ویرایشها ثبت شد. پس از نهاییشدن همهٔ اسناد، کل suite بار دیگر با `-c pyproject.toml` (markerهای رسمی مخزن، بدون addopts CI) اجرا شد: `3170 passed / 1 skipped / 0 failed / 53 warnings` در ۹۷۳٫۸۶ ثانیه؛ تنها skip همان PostgreSQL فاقد صلاحیت است.
