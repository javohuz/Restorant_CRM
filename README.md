# Jingiskan Attendance

A Django attendance application with username/password accounts for administrators and employees. The original client specification remains in `info.txt`; the current login and employee-profile flow follows the later project direction.

## Run locally

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
# set DJANGO_SECRET_KEY in .env to a long random value
.venv/bin/python manage.py migrate
.venv/bin/python manage.py setup_roles
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver
```

The demo command works only with `DJANGO_DEBUG=true`. It creates `demo_admin`, active employees `staff1`, `staff2`, `farida`, `aziz`, and `diyor`, plus inactive `malika`, across Main Restaurant, Branch 2, and Branch 3. It writes the current test passwords to `.demo-credentials` (local, git-ignored, owner-readable). Running it again rotates the demo passwords. Existing personal administrator accounts are not changed.

## Pages

| URL | Purpose |
| --- | --- |
| `/login/` | Employee or admin username/password sign in |
| `/` | Employee clock actions, hours, history, and planned schedule on one page |
| `/profile/` | Redirects to the employee page |
| `/admin/` | Application admin dashboard and month chart |
| `/admin/time-control/` | Start/stop shifts and see live status and hours |
| `/admin/time-control/add/` | Enter a missed shift for an earlier date |
| `/admin/branches/` | Add/edit branches and their restaurant locations |
| `/admin/employees/` | Create, edit, deactivate, and inspect employees; set passwords |
| `/admin/attendance/` | Filter and correct attendance with an audit trail |
| `/admin/export/` | Filter and download attendance as CSV or Excel |
| `/django-admin/` | Jazzmin-styled Django Admin for users, branches, employees, shifts, and read-only attendance |
| `/telegram/` | Telegram Mini App entry and one-time existing-account link |

Employees see their own attendance and clock actions on one page. Employee clock actions require browser location permission and a position within the assigned branch's allowed radius; the server still supplies the timestamps. Set latitude, longitude, and radius for each branch before using employee clock actions. Browser geolocation works on localhost or HTTPS. Browser supplied coordinates can be spoofed, so location checks alone are not a strong anti-fraud control.

Employees change their password from the profile section on that page. New employee accounts and accounts whose password an administrator resets must change the temporary password on first sign-in; the same requirement blocks Telegram quick actions until the employee changes it. Existing accounts are not forced to change on deployment. Because email is optional, forgotten passwords are reset by an administrator.

An administrator can also be an employee. In Django Admin, create the User first, then open that User and select **Create employee profile**. Choose the account, restaurant branch, name, and position. The linked person appears in the workspace Employees list for that branch and can open **My attendance** from the workspace sidebar. Editing their employee details in the workspace preserves their administrator credentials and permissions.

Workspace users choose among their assigned branches in the sidebar. Superusers can also select **All branches** for overview, employees, attendance, and export. Time Control uses one branch at a time. Each attendance record retains its original branch when an employee moves. Moving an employee also moves future planned shifts. The branch default start time prefills manual entries; Start work always uses the current time. Overnight shifts use the clock-in date as the work date. CSV is UTF-8 with BOM and local Asia/Tashkent times. Admin time actions and manual additions create audit entries.

Export supports CSV and Excel, including branch, hours, and status. Both downloads respect the selected branch, employee, and date filters. The original requirements specify export, so there is no file import feature.

One employee has one attendance record per local work date. Starting again on that date reopens the same record; the final stop updates its end time. The total spans the first start to the final stop, including any gaps between them. Existing duplicate days were merged by migration; their original segments are stored in `merged_segments` on the retained record.

## Workspace roles

`setup_roles` creates example Django groups: **Workspace Manager**, **Time Supervisor**, and **Attendance Viewer**. In `/django-admin/core/user/`, assign a group and select the user's **Allowed branches**. Only superusers can edit these assignments. A workspace user with no assigned branch cannot enter the workspace. All workspace roles, including Viewer, can export data from their assigned branches; a plain employee cannot. Each workspace page and action has a separate `core` permission, such as `workspace_time_view` or `workspace_time_manage`. Give both the view and manage permissions when someone should perform actions. Employees can keep their personal page and also receive selected workspace permissions; a link in the workspace returns to their page. Set `is_staff` only when they should enter Django Admin. Superusers retain full branch access.

The interface has English, Uzbek, Russian, and Japanese selectors. Dark mode is stored in the browser.

## Telegram Mini App

The bot is `@jingisukan_m_bot`. The Mini App uses Telegram's signed `initData`; the backend verifies its HMAC and freshness before creating a pending Telegram contact. The first visit asks for the **existing** account username and password. A regular website login does not claim a Telegram ID. No new employee account or permission is created by Telegram. One Telegram identity links to one Django account, and an account cannot link to two Telegram identities. Later openings sign in automatically and route to the employee page or permitted workspace. Users in Django Admin show their linked Telegram ID; Telegram identities show the current linked user and the last user who signed in through Telegram. A manual reassignment in Django Admin takes effect for an existing Mini App session on its next page load.

Use **Switch account** in the Mini App or send `/switch` to the bot to unlink the current website account and sign in as another one. The last signed-in user remains visible in Django Admin. After switching, open the Mini App from Telegram and enter the new account's username and password once.

The bot's `/start` and `/menu` commands show a persistent two-column quick-action keyboard. Employees see Open, Clock in, Clock out, and My hours; Telegram requests a fresh location and checks it against their restaurant before changing a shift. The pending clock action is stored in the database for three minutes so it works across server processes. Workspace users with the right permissions see Open, Today's summary, Export, and Team report. Today's summary includes who is working now. Export asks for Last 7 days, Last 30 days, Previous calendar month, or All time, then CSV or Excel. Team report sends a monthly chart and employee totals as an image, limited to the user's permitted branches. Send `/menu` after a role change to refresh the keyboard. To push updated buttons to existing chats, run `configure_telegram_bot --refresh-keyboards` with `TELEGRAM_MINI_APP_URL` set to the current public URL.

The token shown in the setup screenshot must be revoked in BotFather. After rotation and HTTPS deployment, set these **only in the server environment** (never in source control):

```text
TELEGRAM_BOT_TOKEN=<new BotFather token>
TELEGRAM_WEBHOOK_SECRET=<random URL-safe secret>
TELEGRAM_MINI_APP_URL=https://your-domain.example/telegram/
```

Then run `.venv/bin/python manage.py migrate` and `.venv/bin/python manage.py configure_telegram_bot`. The command registers `https://your-domain.example/telegram/webhook/`, the Telegram menu button, and bot commands. Set the public domain and Mini App branding in BotFather if you want a direct `t.me/...?...` Mini App link; the menu button and chat buttons work through the Bot API configuration. The local `127.0.0.1` server cannot be used as Telegram's Mini App URL; use public HTTPS for a real-device test.

For ngrok testing, run the public-facing Django process with the same `db.sqlite3` as the local process. Set `PUBLIC_ORIGIN` and `PUBLIC_HOST` to the current ngrok URL and hostname:

```bash
PUBLIC_ORIGIN=https://your-ngrok-domain.ngrok-free.dev
PUBLIC_HOST=your-ngrok-domain.ngrok-free.dev
DATABASE_URL="sqlite:///$PWD/db.sqlite3" \
DJANGO_DEBUG=false \
DJANGO_ALLOWED_HOSTS="127.0.0.1,localhost,$PUBLIC_HOST" \
DJANGO_CSRF_TRUSTED_ORIGINS="$PUBLIC_ORIGIN" \
TELEGRAM_MINI_APP_URL="$PUBLIC_ORIGIN/telegram/" \
.venv/bin/python manage.py runserver 127.0.0.1:8001 --insecure
```

Then run `ngrok http 8001`. Both addresses show the same users, branches, and attendance data. The public tunnel exposes that data to anyone with a valid account, so replace weak test passwords before leaving it open.

In the bot, linked employees can send `/menu` to show Clock in, Clock out, and My hours. A clock action asks them to share their current location within three minutes; the bot checks their branch radius and replies with the recorded time or a clear error. The location keyboard includes **Back to menu**, which cancels the pending clock action and restores the main buttons; `/cancel` works too. My hours sends a personal PNG report for the current month. The bot uses the same attendance records as the web app.

Test with an existing staff account: send `/start` to the bot, open the Mini App, link with the staff username and password, close it, then reopen and confirm it signs in without asking again. Test a workspace user separately to confirm its permitted pages and branches. Try linking the same website account from another Telegram account; it must be rejected. Use `/switch` to test changing accounts. Revoking a mistaken link in Django Admin lets an administrator reconnect it.

The screens in `Frontend Only/` are static design previews. The live Django pages use the same blue design system and real database data.

## Checks

```bash
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py test core
```

## Before deployment

Use PostgreSQL, HTTPS, backups, and production secrets. Configure actual branch coordinates and test location accuracy on the staff devices. The device gateway is not implemented. Add shared-cache rate limiting for all sign-in routes and remove demo accounts/data before production use. No OTP or email sign-in is required by this implementation.
