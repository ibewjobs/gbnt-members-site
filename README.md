# gbnt.us: members' site for a camping club

The code behind [gbnt.us](https://gbnt.us), an independent site run by members of a private
membership camping club in Washington State. It is **not an official site of the club**: its board
and park staff don't run it. Members use it to read news and documents, see members-only
pages, and add their names to sign-on lists. About 60 to 70 members have accounts, most of them not
technical, so the wording on every screen is kept plain.

## What it does

- **Member accounts with roster checks.** Members sign up with their name and lot numbers. After
  they confirm their email, each lot is checked against the club's membership roster. The check
  allows one typo in a surname, and accepts nicknames, initials, hyphenated surnames and a spouse's
  name. A match approves the account straight away. Anything unclear goes to staff with the reason.
- **Two-factor sign-in.** Members get an emailed code on each new device. Staff and editors must
  use an authenticator app, and an emailed code never opens the admin. Failed sign-ins lock the IP
  address out (django-axes), with the real client IP taken from behind the reverse proxy.
- **Content editing** with Wagtail: news sections, members-only pages and posts, and
  permission-checked documents and images. Editors can change the site's wording without code
  changes.
- **Sign-on lists:** a page block where members add or remove their name, with an optional closing
  date and a CSV export for staff.
- **Announcement emails:** staff write, preview and test-send an announcement. A separate mailer
  service sends one copy per member within a daily cap. Every email has a signed unsubscribe link
  and RFC 8058 one-click unsubscribe headers.
- **My account:** members can see their details, change their password, sign out other devices,
  manage email preferences and delete their account.

## Built with

Python 3.13, Django 5.2, Wagtail, PostgreSQL 17, django-two-factor-auth and django-otp,
django-axes, gunicorn (threaded workers) and WhiteNoise. It runs in Docker Compose as three
services: `app`, `mailer` and `db`. Caddy runs on the host in front of it and handles HTTPS.

There are 168 automated tests, run against PostgreSQL before every deployment.

## Privacy

No member data is in this repository. The test suite uses made-up names and example.com
addresses. The roster is loaded through standard input and never stored in the repository. Secrets
live in `.env`, which is git-ignored; `.env.example` lists the settings.

---

# Operator's guide

## Site name and address
- Name: Wagtail editor -> Settings -> Sites -> (the site) -> Site name. Used in the header, browser
  tab titles, the editor, email subjects, sign-offs and the email sender name. Takes effect right away.
- Address: SITE_URL in .env (email links). Restart the app after changing it: docker compose up -d

Runs as two containers: `app` (Django + gunicorn on 127.0.0.1:8201) and `db` (Postgres 17).
Caddy handles HTTPS and proxies to 8201. WhiteNoise serves static files, so Caddy needs no static block.

## First run
    cd /opt/stack/sites/gbnt
    cp .env.example .env && chmod 600 .env
    # fill in DJANGO_SECRET_KEY and POSTGRES_PASSWORD (same password inside DATABASE_URL)
    docker compose up -d --build
    docker compose exec app python manage.py createsuperuser
    curl -s https://gbnt.us/healthz     # -> {"ok": true}

Admin: https://gbnt.us/admin/

## Day to day
    docker compose up -d --build                     # deploy code changes
    docker compose logs -f app                       # watch logs
    docker compose exec app python manage.py shell   # Django shell
    docker compose exec db pg_dump -U gbnt gbnt > backup-$(date +%F).sql

New models: edit core/models.py, run `python manage.py makemigrations` locally
(or `docker compose run --rm app python manage.py makemigrations`), commit the
migration file, rebuild. Migrations apply automatically on container start.

## Content (Wagtail)
- Editor: https://gbnt.us/cms/ (staff with the authenticator app only; a member's emailed code is refused).
- Starter pages: Home, News (public, /news/), Members (/members/, signed-in only) with Member news
  (/members/news/). Anything added under Members inherits its sign-in requirement; any page's privacy
  can be changed in the editor: open the page, click the (i) Status icon at the top right ->
  Privacy -> Change privacy.
- Layout: the top menu lists Home's child pages that have "Show in menus" ticked (page editor ->
  Promote tab); the left sidebar lists the pages inside the current section (news lists show their
  latest posts). Menus only ever list pages the visitor is allowed to open. Drag pages in the editor's
  page list to reorder the menus. The home page can show the newest public news post as a "Featured" banner (tick "Show featured banner" on the home page; it appears below the page content, under an editable "Banner heading");
  give a post a banner image in its Image field.
- Highlight block: in any page body, add "Highlight" for a green-glow panel with a heading, text
  and an optional button (link to a page or an outside address).
- Title glow: every page has a "Green glow behind title" checkbox (on by default) just under its title.
- Post order: each news-style section (e.g. Financials) has "Order posts": newest first by post date
  (default), or as sorted in the editor (page list -> ... -> Sort menu order). Applies to the section's
  list and the left sidebar.
- Sign-on list block: add "Sign-on list" to a page body (e.g. a letter members co-sign). Only
  signed-in approved members see it (visitors get a "Members: sign in to add your name" line); nobody is on the list until they tick the box and save, and they
  can remove their name until the optional closing date. Names of active accounts are listed on the
  page (optional). Admin -> Sign-ons: filter by page, select all, "Export selected to CSV".
  The block's wording is editable: the message after opting in, the message after opting out
  (both shown in a green box next to the Save button), and the notes under Save for members who
  have and haven't signed. "Open until ..." is added automatically when there's a closing date.
- Green glow behind pages: editor -> Settings -> Site appearance (off by default).
- Members-only posts: tick "Members only" on a news post. Its title and summary stay listed publicly;
  opening it sends visitors to sign in (where they can also join). Files in the post keep their own
  folder's privacy, so put its documents and images in the "Members only" folder too.
- Documents and images: upload into the "Members only" folder (collection) for sign-in-only files, or
  Root for public ones. Both are served through the app, which checks the folder's privacy first; a
  members-only file's direct link gets "not found" for anyone not signed in. Don't put members-only
  images on public pages (visitors would see a broken image).
- Approved members are added to the "Members" group, so a page can also be limited to that group
  (or to a group you create, e.g. Board) in its Privacy setting.
- Editors (e.g. office staff): Wagtail -> Settings -> Users -> Add user (use their email as the
  username) and add them to the Editors group. The first time they open /cms/ they're taken to set
  up the authenticator, then a "Go to the editor" button takes them in.
- Uploads live on the "media" volume (mounted at /app/media); the nightly backup copies it.

## Member accounts
- Sign in with email address and password (staff can also use their username, e.g. gbntadmin).
- Signup at /account/signup/: name, email, password, one or more lot numbers. The member confirms
  their email with a 6-digit code; the account then waits for approval and MEMBER_SIGNUP_NOTIFY
  is emailed.
- Approve or suspend in Admin -> Members (select, then the Action menu). Approving emails the member.
  Suspending blocks sign-in and ends their sessions everywhere. "Lots also claimed by" shows other
  accounts listing the same lot, for checking against the roster.
- On a new computer or phone, members get an emailed code after their password; "Don't ask again"
  remembers that device for 30 days. Everyone stays signed in for 90 days, renewed on each visit.
- An emailed code never opens the admin: staff need the authenticator app (or a backup code).
  To make a member staff or an editor: first tick Staff status or add them to the Editors group
  (the two-factor pages stay closed to plain members), delete their Email device in
  Admin -> OTP Email, then have them set up the authenticator at /account/two_factor/setup/.
- Signup wording: editor -> Settings -> Signup messages (the signup form's intro, and the heading and
  text shown after a member enters their emailed code). Changes show right away.
- Forgotten passwords: /account/password/reset/ (link valid 24 hours).
- Emailed codes (confirming the email at signup, and signing in on a new device) last 24 hours.
  A member who left the confirmation page can sign in with their email and password: the site
  emails a code (at most one a minute) and takes them back to the confirmation page.
- Asking again doesn't kill earlier codes. At sign-in, a still-good code is simply emailed again
  (a new one is made only once it's used or has under an hour left). At signup, each request sends
  a new code but the earlier ones keep working: up to 5 at once, each for 24 hours. Five wrong
  tries in total lock the confirmation page; asking for a new code then starts clean, and the
  older codes stop working.
- The sign-in page reminds members to use their gbnt.us password, not the park member portal's.
- Approving: always use the Approve action (or Check against roster). Setting Status to Approved
  by hand doesn't turn on the login; the admin warns if you do. The "Login on" column and filter
  in Admin -> Members show who can actually sign in.
- Lot numbers are padded to 4 digits however they're entered, including in the admin (174 -> 0174).
- Lot numbers: members can type them almost any way ("1099, 926", "1099 and 926", "1099AND926",
  "#1099 & #926", "1099/926"); the site splits them and pads to 4 digits (926 -> 0926). The signup
  form shows a hint above the lots box asking for commas.
- My account (/account/, linked in the top bar): members see their name, email, lots and approval
  date (read-only, with "contact us to change these"), the sign-on lists they've signed,
  and can change their password (signs out their other devices), sign out other devices (also
  makes remembered devices ask for an emailed code again) or delete their account. Deleting needs
  their password, ends their sessions, removes the login, member record and lots, and emails
  MEMBER_SIGNUP_NOTIFY with their name, email and lots. Their name stays on sign-on lists they
  already signed (shown in Admin -> Sign-ons as "(account deleted)"). Staff accounts can't
  self-delete; remove those in the admin.
- The office address shown on My account is CONTACT_EMAIL in .env, or DEFAULT_FROM_ADDRESS if unset.
- Without EMAIL_HOST in .env, emails print to `docker compose logs app` (fine for testing).

## Roster and automatic approval
- Admin -> Roster holds the MAAS membership list (lot, membership code, names). Load or refresh it with:
      docker compose exec -T app python manage.py import_roster - < /home/debian/gbnt_roster.csv
  (add --replace to also delete memberships missing from the file), then delete the CSV.
- When a member confirms their email, each lot they claimed is checked against the roster:
  surname must match (one typo allowed for 5+ letters), first name may be exact, a nickname
  (Admin -> Nickname groups), a short form (Chris/Christopher), an initial, or a spouse's name.
  One or more lots matching -> approved automatically with only the matched lots on the account;
  MEMBER_SIGNUP_NOTIFY gets an "Auto-approved" email with the reason and any lots left off.
  No lot matching -> it waits for a person (all claimed lots kept), and the email says why. At most 4
  approved accounts per lot before new ones go to manual. The member sees the same page either way.
- Members -> "Roster check" shows the reason for each account. Action "Check selected pending
  members against the roster" re-runs the check (e.g. after adding a nickname or fixing the roster).
- Editing or deleting a roster entry opens a review of site accounts on that lot that no longer
  match. Ticked accounts lose the lot; if it was their last lot, the account is paused (inactive,
  signed out everywhere, back to awaiting approval, emailed). Hand-approved accounts aren't ticked
  by default. Staff accounts are never affected.

## Login security
- Admin requires password + authenticator-app code (django-two-factor-auth). Sign in at /account/login/;
  /admin/ redirects there. Manage the app and backup codes at /account/two_factor/.
- "Don't ask again on this computer" on the code step skips the code (not the password) for
  30 days in that browser. Changing the password or re-scanning the authenticator forgets
  every remembered computer; clearing that browser's cookies forgets just that one.
- 5 failed logins from one IP address lock that address for 1 hour (django-axes). Locks by IP only,
  so nobody can lock the real user out by typing their username.
- The real visitor IP comes from the rightmost X-Forwarded-For entry that Caddy sets
  (core/middleware.py). This depends on the app being reachable only through Caddy.

Recovery (run in /opt/stack/sites/gbnt):
    docker compose exec app python manage.py axes_reset_ip <ip>          # unlock one address
    docker compose exec app python manage.py axes_reset                  # clear all lockouts
    docker compose exec app python manage.py two_factor_disable <user>   # lost phone and backup codes
    docker compose exec app python manage.py changepassword <user>

Tests: docker compose exec app python manage.py test

## Announcement emails
- Editor (/cms/) -> Announcements. Staff only (Staff status + authenticator); editors don't see it.
- New announcement: subject, formatted message, and optionally "Only these lots". Save draft, check
  the preview, "Send a test" to yourself, then tick the box and "Send to N members".
- Goes to approved members who haven't unsubscribed. Each member gets their own copy (no shared
  To/CC list), with Reply-To = CONTACT_EMAIL (set CONTACT_EMAIL=info@gbnt.us in .env).
- Sending is done by the `mailer` service (`docker compose logs -f mailer`), within a minute.
  At most ANNOUNCEMENT_DAILY_LIMIT (default 250) per 24 hours, leaving room in Brevo's free 300/day
  for sign-in codes; anything over waits and goes out automatically later.
- The announcement's page shows each member's status: Sent (with time), Waiting, Failed (address
  refused; "Try the failed ones again"), or Skipped (unsubscribed or no longer approved before it
  went out). If the mail server is down, copies stay Waiting and are retried. Bounces that come
  back later arrive in the sending mailbox, not on this page.
- Sent announcements can't be edited; "Copy to a new draft" to send a corrected version.
- Opting out: every email has an Unsubscribe link (asks to confirm, can be undone) and the
  List-Unsubscribe headers that give Gmail/Outlook their own Unsubscribe button. Members can also
  untick "Email me announcements" on My account. Admin -> Members shows and filters by it.
  Sign-in codes, password resets and approval emails are always sent.
