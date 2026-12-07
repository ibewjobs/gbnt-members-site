# Changelog

The development history of gbnt.us, an independent members' site for a private camping club. It is
not an official site of the club. Steve Clark directed, tested and deployed it.

Each entry below is one release as it was deployed to the server. Dates are UTC, and commit IDs
refer to this repository. The "Tests" column is the number of automated tests in that release. Every
release ran its full suite before deployment, on PostgreSQL from early on.

## Timeline at a glance

| Date | Release | Tests |
|---|---|---|
| 2026-11-06 | Django skeleton in Docker, behind Caddy | 0 |
| 2026-11-06 | Two-factor sign-in and brute-force lockout | 10 |
| 2026-11-06 | Styled sign-in pages; "remember this computer" for 30 days | 16 |
| 2026-11-06 | Member accounts: signup, email confirmation, approval | 38 |
| 2026-11-06 | Wagtail CMS: home, news and members-only pages | 53 |
| 2026-11-06 | Sidebar layout, editable site name, banners, highlight block, glow settings | 76 |
| 2026-11-07 | Editor sign-in flow, members-only posts and files, upload fix | 87 |
| 2026-11-07 | Show/hide password buttons | 88 |
| 2026-11-10 | Editable signup messages | 94 |
| 2026-11-10 | Roster matching and automatic approval | 120 |
| 2026-11-10 | Sign-on lists (members add their name to a page) | 131 |
| 2026-11-12 | Manual post ordering | 133 |
| 2026-11-13 | My account page; account deletion | 143 |
| 2026-11-17 | Announcement emails; 24-hour codes; admin safeguards | 168 |
| 2026-12-07 | Asking again for a code no longer kills earlier ones; sign-in password hint | 179 |

---

## 2026-11-06: Foundation

### Django skeleton (`40e04d1`)
- Django app in Docker Compose: gunicorn and WhiteNoise in `app`, PostgreSQL 17 in `db`.
- Published only on `127.0.0.1:8201`, with Caddy in front for HTTPS.
- Settings come from `.env`. A `/healthz` endpoint is there for monitoring.
- The entrypoint script runs migrations on start.

### Two-factor sign-in and lockout (`547de71`)
- django-two-factor-auth and django-otp handle sign-in.
- django-axes locks an IP address after 5 failed attempts.
- Middleware takes the real client IP from the rightmost `X-Forwarded-For` entry, so the lockout
  works behind the reverse proxy.
- First test suite.

### Styled sign-in pages (`37501a7`) and "remember this computer" (`737d069`)
- The two-factor templates are restyled to match the site.
- A trusted device skips the code for 30 days.

### Member accounts (`51b6902`)
- Signup with name, email, lot numbers and password. The email address is the username.
- A six-digit code emailed at signup confirms the address.
- Statuses: unconfirmed → awaiting approval → approved.
- Staff are emailed when a new member signs up. Members get an email when they're approved.
- Members sign in on a new device with an emailed code. Staff need an authenticator app to open
  the admin.
- Password reset by email.

### Wagtail CMS (`515a7e9`)
- Wagtail editor at `/cms/`, with page types: home, news index, news post, standard page and
  members-only page.
- Uploaded files are stored in a `media` volume.

### Layout and appearance (`9fde283`, `d6b3e09`, `3ab4886`, `66bfb26`, `21dc6cb`)
- Sidebar navigation and a top menu. The site name can be edited in the CMS.
- A featured banner on the home page, with an editable heading.
- "Highlight" content block: a panel with a heading, text and an optional button.
- Optional glow effects behind pages and titles, set in the CMS.
- Heading levels fixed for accessibility.

## 2026-11-07: Editors and private content

### Members-only content and editor access (`1f1b136`)
- News posts can be marked "Members only". Their title and summary stay public, and opening one
  asks visitors to sign in.
- Documents and images in the "Members only" collection go through a permission check. Visitors
  who aren't signed in get "not found".
- Editors are taken to set up an authenticator app the first time they open `/cms/`.
- Fix: large uploads failed. gunicorn now uses threaded workers, so a slow upload ties up one
  thread instead of a whole worker.

### Password fields (`587918e`, `dede493`)
- Show/hide buttons on password boxes.
- Microsoft Edge's built-in reveal button is hidden, so only one eye icon shows.

## 2026-11-10: Roster and sign-on lists

### Signup wording (`10d2370`)
- Editors can change the signup form's intro and the confirmation messages in the CMS.
- Signup pages remind members to check spam and junk folders for the code.

### Roster matching and automatic approval (`2594363`, `e86842a`)
- The club's membership roster (lot, membership code, member names) is imported from CSV through
  stdin, so the file never needs to stay on the server.
- At signup, the name is matched against the roster entry for each lot the member claims. The
  match allows:
  - one typo in surnames of 5 or more letters, including two letters swapped;
  - nicknames, from an editable list;
  - shortened first names (Chris / Christopher) and initials;
  - hyphenated and two-word surnames.
- A match approves the member automatically and emails staff. A surname-only match goes to staff
  with the reason. A lot can have at most 4 accounts.
- Lots that don't match are left off the account and listed for staff. The member is still
  approved on the lots that do match.
- Lot numbers are accepted in almost any format ("1099AND926", "#1099 & #926", "1099/926") and
  padded to 4 digits.
- Roster changes in the admin show which members are affected. A member who loses their last lot
  is paused: their login is turned off, they're signed out and emailed.

### Sign-on lists (`6a8810e`)
- A content block that lets signed-in members add or remove their name on a page, for example to
  back a petition or request.
- It has an optional closing date, and an option to show the list of names.
- In the admin, sign-ons can be filtered by page and exported to CSV.

## 2026-11-12: Post ordering (`1f20063`)
- Each news section can list posts newest first (the default) or in the order set in the editor.

## 2026-11-13: My account (`70134fe`)
- A new My account page shows the member's details, their lots and the sign-on lists they've
  signed.
- Members can:
  - change their password, which also signs out their other devices;
  - sign out other devices, which also makes remembered devices ask for a code again;
  - delete their account, after entering their password. Staff are emailed.
- When an account is deleted, the name stays on sign-on lists already signed.
- Staff and editor roles are kept separate from plain members' two-factor setup.

## 2026-11-17: Announcements and fixes (`14912a5`)

### Announcement emails
- Staff write an announcement in the CMS, optionally limited to certain lots. They preview it,
  send a test to themselves, then confirm and send.
- Each member gets their own copy, with Reply-To set to the club's contact address.
- A separate `mailer` service sends the queue. A daily cap leaves room in the mail relay's free
  allowance for sign-in codes.
- Each copy's status is tracked: Sent, Waiting, Failed or Skipped. If the mail server is down,
  copies are retried.
- Every email has a signed unsubscribe link (with confirmation, and it can be undone) and RFC 8058
  one-click `List-Unsubscribe` headers. Members can also opt out on My account.

### Sign-in and signup
- Emailed codes now last 24 hours.
- A member who leaves the confirmation page can sign in with their password. They get a fresh
  code (at most one a minute) and are taken back to the confirmation page.

### Admin safeguards
- A warning appears when a member's status is set to Approved by hand, since that doesn't turn on
  their login. The Approve action does.
- New "Login on" column and filter in the member list.
- Lot numbers are padded to 4 digits however they're entered, including in the admin.

### Wording
- Member-facing text now refers to the site's operators as "us".
- The messages in the sign-on block can be edited.

## 2026-12-07: Codes that keep working

Members got confused when several attempts sent several codes and only the newest worked.

### Sign-in codes
- Asking again re-sends the member's current code instead of replacing it, so every email they've
  had works. A new code is made only once the old one has been used or has less than an hour left.
- The sentence above the code box now gives the right lifetime (24 hours, not 10 minutes) and says
  repeat emails carry the same code.

### Signup confirmation codes
- These are stored hashed, so the same code can't be sent twice. Instead, earlier codes keep
  working when a new one is sent: up to 5 at once, each for 24 hours.
- Wrong tries are counted across all of them. After 5, asking for a new code starts clean and the
  older codes stop working.

### Sign-in page
- A hint under the password box: "Your gbnt.us password, not your park member portal password."
  A member had been locked out after typing the other one.
