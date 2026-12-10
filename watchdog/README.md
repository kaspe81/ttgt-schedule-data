# TTGT Watchdog 1.0

Independent Google Apps Script scheduler. It polls GitHub (not the college website) only in the first 20 minutes of each of the 18 existing UTC slots, beginning after a two-minute grace period. One-minute triggers are best effort. At most two dispatch attempts per slot, at least five minutes apart. Any active update workflow blocks dispatch. Automatic workflows share the existing concurrency group and check persisted lastCheckAt after acquiring the lock: no second PDF request for a slot already checked. Manual live mode is unchanged. The source backoff and publication validation are preserved. A duplicate automatic run can still redeploy persisted data, useful after a failed Pages deployment.

## Setup (owner only)
1. Create a standalone project at https://script.google.com/; name it TTGT Watchdog.
2. Copy the contents of Code.gs into the project. Do not publish a web app or share editing access.
3. Create a fine-grained PAT at https://github.com/settings/personal-access-tokens/new with only kaspe81/ttgt-schedule-data selected, Actions read and write, automatic Metadata read, and a finite expiry. Never paste the token into chat or commit it.
4. In Apps Script Project Settings > Script properties, add GITHUB_TOKEN and optionally WATCHDOG_ALERT_EMAIL (your address). Keep the token out of source code.
5. Run testWatchdogConnection and authorize Google scopes. It checks read access without dispatching. Only after the server PR is merged, run installWatchdog once. It creates one time-driven trigger owned by you. Check Executions and Triggers. The first fallback will verify write access.
6. To pause, run stopWatchdog. Repository TTGT_ENABLE_SCHEDULE=false prevents both automatic modes from executing (the external controller can still send a bounded request until paused). Manual live remains separately available.

Alerts are logged after 12 minutes without success; optional email requires WATCHDOG_ALERT_EMAIL. The controller does not claim that GitHub has processed the PDF merely because a dispatch returned 2xx. GitHub run success only proves execution completed; consult status.json and manifest.json for actual data validation. Google trigger delays, GitHub service outages, token expiration and service quotas remain possible. No APK changes.

Tests: node --test watchdog/test_watchdog.cjs; python -m unittest discover -s tests -v.
