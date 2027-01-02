# Ideal Citizens Academy — School Management System (ICA-SMS)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/TipCodez/ideal-citizens-academy)

### Phase 5 — Finance, School Fees and Expenses

The repository now covers the delivered roadmap slices from the SRS (§16):
the Django foundation, role-aware school operations, admissions, academics,
attendance, assessment reporting, and the core finance workflows — wrapped in
a modern, mobile-responsive UI built to the brand palette and typography in
SRS §9.

## What's included

- **Custom user model** with roles (Admin, Headteacher, Teacher, Parent, Accountant, …)
- **School & Campus** setup (multi-campus ready)
- **Academic Years & Terms**
- **Education Levels, Classes/Streams, Subjects**
- **Users & Roles** management (create, edit, suspend/reinstate)
- **Audit Trail** — every create/update/login is logged with actor, IP and timestamp
- **Student & guardian profiles** with tenant-scoped search and role-aware editing
- **Academic enrolment history** linking learners to classes and academic years
- **Admission workflow** from draft intake through documents, interview, decision, offer and conversion
- **Teacher assignments** scoped by academic year, class and subject
- **Daily attendance registers** with bulk marking, submission, locking and absence reports
- **Conflict-aware weekly timetables** for classes and teachers
- **Homework workflow** with attachments, deadlines, publication and closure
- **Assessment workflow** with assigned-teacher setup, bulk score entry, grade calculation, publication and controlled reopening
- **Parent result access** limited to published assessments for linked children
- **Term report cards** aggregating published subject averages, grades, attendance and staff comments
- **Protected publication snapshots** with class-teacher preparation, leadership approval, parent privacy and print layout
- **Tenant-scoped fee structures** for school-wide and class-specific charges by term
- **Bulk student invoicing** with immutable fee descriptions and amounts for reliable historical records
- **Payment recording and printable receipts** with partial-payment balances, references and overpayment protection
- **Parent fee access** limited to linked children whose guardians receive financial updates
- **Expense accounting workflow** with categories, numbered drafts, submission, administrator approval and payment tracking
- **Maker–checker protection** preventing expense preparers from approving their own requests
- **Cash movement summary** comparing collected school fees with paid expenses for a selected period
- **Read-only auditor access** to expense records and finance summaries
- **Role-specific workspaces and server-side permissions** separating teaching from administration
- **Django Admin** for trusted/support access
- A branded, animated, responsive UI (sidebar + topbar on desktop, bottom nav
  on mobile) using the crest's colour tokens and Poppins/Inter type

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

python manage.py migrate         # only needed if db.sqlite3 is not included
python manage.py seed_demo       # optional: loads demo school/classes/subjects
python manage.py runserver
```

Open http://127.0.0.1:8000/ and sign in:

| Username | Password          | Role                  |
|----------|-------------------|------------------------|
| admin    | ICA-Admin2026!    | School Administrator   |
| k.owusu  | ICA-Demo2026!     | Teacher                |

(Demo staff/parent accounts created by `seed_demo` use password `ICA-Demo2026!`.)

**Change these credentials before any real deployment.**

## Student and department dashboards

The default home page uses the signed-in account's role. Active student
registration, accepted application conversion, enrolment and guardian linking
set up the student and family portals. Select the verified existing guardian
when admitting a sibling. This preserves the guardian's existing password.

1. Open **Portal access** from the student record as a headteacher or
   administrator. Verify the recipient before issuing each password separately.
   Unissued accounts cannot sign in. The password is displayed once, expires
   after 24 hours and must be changed before entering the portal. No temporary
   password is emailed. If lost, use **Forgot password?** when the account has
   a unique email, or have a school administrator verify the identity and
   reset the password in Users & Roles.
2. Students normally use their admission number, including slashes. If another
   school uses the same identifier, use the displayed school-qualified username.
   Guardians use their generated username or a unique email address.
3. Existing student logins may link on sign-in when school, applicable campus,
   role, first and last names and admission-number username match. Guardians
   require the same school, name, phone and email. Names alone never grant
   access. Conflicts require verification in **Portal access → Unlinked only**.
   Administrators can edit the student or guardian to assign a verified login.
   Explicitly clearing the selection prevents automated re-linking.

### Email recovery on Render

Choose **one** sender. Gmail works with the free Render website address.
Resend remains the default for existing deployments. No automatic fallback
is attempted: a reset link is sent through the selected provider only.

#### Gmail API — no custom domain

1. Use a dedicated school Gmail account. In [Google Cloud](https://console.cloud.google.com/)
   create or select a project, then [enable Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com).
2. In **Google Auth Platform** configure Branding, support/contact email and
   Audience. For personal Gmail choose **External**. If testing, add only the
   sender as a test user. Recipients do not authorize this application.
   In Data Access add only `https://www.googleapis.com/auth/gmail.send`.
   Follow Google's verification requirements before rollout. External projects
   in Testing receive [seven-day refresh tokens](https://developers.google.com/identity/protocols/oauth2#expiration)
   for this scope. For ongoing use, set the appropriate production status,
   then authorize the sender again.
3. In [Clients](https://console.cloud.google.com/auth/clients) choose
   **Create client → Desktop app**. Download its JSON to a private location
   outside the project (for example, Downloads). No public callback URL is needed.
4. From the local `ica_sms` directory in PowerShell, run the commands below.
   Substitute your download path and actual Gmail address. Sign into that
   same account in the browser and approve sending mail. The helper listens
   only on the local computer for up to five minutes.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py authorize_gmail --client "C:\Users\user\Downloads\client_secret.json" --sender "your-school@gmail.com"
```

5. The helper creates a private, Git-ignored `.env.gmail`. In your Render
   service select **Environment → Add variable → Import from .env** and import
   its five settings. Confirm `RECOVERY_EMAIL_PROVIDER=gmail`, `GMAIL_SENDER_EMAIL`,
   `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET` and `GMAIL_REFRESH_TOKEN` are set.
   Keep existing database and Django settings. No SMTP, Gmail password,
   Resend key or DNS changes are needed. Render supplies the hostname; if
   setting `PUBLIC_BASE_URL` explicitly, use the site's HTTPS origin without
   a path. Deploy the updated code with **Save, rebuild, and deploy**.
6. Use **Forgot password?** with an eligible test account and check its inbox,
   spam folder and the school mailbox's Sent folder. Try the link, then after
   a minute request another reset and test the code. A success page alone
   does not confirm delivery. Check Render logs for authorization errors,
   HTTP 403 (API access or permissions) or 429
   ([sending limits](https://developers.google.com/workspace/gmail/api/guides/handle-errors)).

Never share, upload to Git, or paste the JSON or `.env.gmail` into chat.
Secure them like passwords. For reauthorization move the old file out of the
project, run the helper again and replace the five values in Render. If leaked,
revoke the app's access in the sender's Google account and rotate credentials.

#### Resend — verified domain

1. Verify your sending domain with [Resend](https://resend.com/domains).
   Disable click tracking for authentication messages so the reset link is not rewritten.
2. In Render → Environment, set `RESEND_API_KEY` to a sending-only key and
   `DEFAULT_FROM_EMAIL` to a sender on that domain (for example,
   `accounts@school.example.org`). Never commit a real key. The default URL
   uses Render's hostname. For a custom domain, set `PUBLIC_BASE_URL` to
   its HTTPS origin and include its host in `ALLOWED_HOSTS`.
3. Redeploy with migrations applied. Test **Forgot password?** from a school
   test account. Verify delivery, reset by link, sign in, then request another
   email after a minute and test the code. Check provider logs for delivery
   failures. The in-process mail queue is bounded and not durable across restarts.

#### Both providers

Set a separate email per account under **Users & Roles**. Direct active
student registration can collect it for new logins. For students admitted
by application conversion, add it to the login after admission. A guardian's
email is not automatically a student's recovery address. The in-process
delivery queue is bounded and does not survive a server restart.

Only active, unsuspended accounts with an issued password and a unique email
are eligible. Requests have a one-minute cooldown and a five-email hourly
limit per account. The newest email is valid for 15 minutes. Five wrong guesses
disable that code, but the link still works. Completing either method revokes
both and requires a fresh sign-in. Without email configuration the form directs
users to the school office.

### Student portal

**If a student signs in but cannot see records:** open **Personal data →
Check access** to retry the same verified admission-number match used at
sign-in. For a different username, an administrator can open **Portal access →
Unmatched logins → Connect student**, verify the identity, enter the admission
number and save. Refresh the portal; no password reset is needed. If another
login already owns the record, use that school-issued login. Review inactive
or deliberately disconnected records in **Students** before restoring access.
New student logins in Users & Roles require an existing active student;
normally the school creates both together through admission.

The dashboard keeps homework, timetable, recent grades and reports. Students
can also open **Personal data**, **Fee statement**, **Results** and **Notice board**.
Only the active learner linked to the signed-in student account is used. The
fee statement is read-only and excludes void invoices and staff notes.

- **Index:** `ICA000126` means ICA, serial 0001, admission year 2026.
  The prefix uses the first three A–Z letters in the school code (short
  codes are padded with X). A shared prefix/year has one counter with up to
  9,999 serials. Existing admitted or enrolled students are numbered in
  admission-date order by the migration. Subsequent activation or enrolment
  assigns a missing index once. Changing class or editing a record does not
  renumber it. The admission number and login remain unchanged.
- **Personal data:** students can update phone, address and a private profile
  photo. The school maintains the official admission photo and identity fields.
  Email changes require the current password and a six-digit code sent to the
  new address. The code expires in 15 minutes.
- **Results:** publish assessments and term reports through the existing
  academic screens. Class position uses published term averages rounded to
  two decimals, with competition ranking (1, 1, 3). Position remains pending
  until every eligible learner has a published report with marks; reopening a
  report hides positions again.

### Daily learning and academic records

Run `pip install -r requirements.txt` and `python manage.py migrate --noinput`
before starting the updated service. No new mail credentials are needed.

- **Academics** includes the daily and weekly schedule, timetable PDF,
  attendance calendars (submitted or locked marks only), homework history,
  upcoming dates, exams and performance trends. Past due means the deadline
  passed, not that the student failed to submit.
- **Exam & calendar dates** is available to administrators, headteachers
  and academic officers. Save a draft, check the intended class and publish.
  For optional seat assignments enter one `index, seat` per line. Only the
  student's own seat appears in the portal and exam PDF. Withdraw before
  editing. School events published on the notice board also appear in the calendar.
- **Notifications** shows recent visible records independently of email.
  Opening an alert marks its current version read. Updated items can alert again.
- **Results → My progress** compares published reports and subject averages.
  Download individual term reports in Results. **Fees** provides all-term
  or term-specific statements and individual receipt PDFs. Downloads check
  the active learner and source record on each request.

### Learning materials, study planning and clearance

Apply dashboard migration 0005 with `python manage.py migrate --noinput`
(included in the Render build). No new environment variables are needed.

- **Teachers → Learning materials:** select an active teaching assignment
  and matching term. Add text or a trusted PDF or image up to 3 MB. Save,
  preview and publish. Withdraw before editing. Attachments use database
  storage; monitor database capacity. PDF checks are not malware scanning.
- **Academics → Learning materials:** search published class resources by
  subject or type. Revision answers are for self-check, not graded submissions.
  Withdrawal removes portal access but cannot recall downloaded copies.
- **Study planner:** sessions are private to the linked student account.
  Open sessions appear on the calendar. Reminders and new materials appear
  in Notifications on page load if learning alerts are enabled. They are not
  email or phone push notifications. Times use Africa/Accra.
- **My progress:** select a subject to chart published marks. Download an
  unofficial transcript of published term reports here or in Results.
- **More → Clearance:** unpaid fees across all terms or unreturned library
  books override approval while outstanding. An administrator or headteacher
  reviews the active enrollment in **Students → Review clearance**. Clearance
  does not restrict access to results or downloads.

### Online homework and feedback

Apply the academics migration with `python manage.py migrate --noinput`.
Existing assignments stay offline. On a new or draft assignment, tick
**Accept online submissions** and publish. Students open **Academics →
Homework → Open my work**, enter text or one photo (JPEG, PNG or WebP up
to 3 MB), then save privately or submit. A numbered receipt confirms submission.
The school stores re-encoded photos in the database, not in public media.

The assigned teacher opens **Homework → View homework → View submissions**.
Filter by status, review submitted attempts and send feedback. Returning work
permits another attempt after the original deadline until the assignment,
term or academic year closes. Closing stops revisions but still allows final
feedback. Reviews appear in the student's homework history and, if learning
alerts are enabled, Notifications. Feedback does not change published grades.

### Student self-service

Run `python manage.py migrate --noinput` before serving the updated app.
Check that `PUBLIC_BASE_URL` points to the public HTTPS site before printing IDs.
It defaults to the Render service URL when `RENDER_EXTERNAL_HOSTNAME` is set.

- **Students → select a student → Manage student ID:** administrators and
  headteachers verify a separate school-approved portrait and set an expiry
  within the active academic year. Students with an index and active enrolment
  can view and download their issued card under **More → Student ID**.
  Revoking or replacing a card invalidates its old QR link. Scanning confirms
  the school, card number and expiry, not the holder's identity. Compare the
  card number and check the printed photo against the holder.
- **More → Requests & support:** students can request corrections and follow
  replies. Staff open **Student requests**. Finance handles payments; academic
  officers handle attendance, results and documents. School leadership can
  handle all categories, including personal data, lost IDs and technical issues.
  Replying assigns the request. Resolving it does not edit official records or
  revoke a lost card; staff must complete those actions separately.
- **More → Account & security:** students can change passwords, sign out
  other devices and choose optional email and portal
  alerts. School notices remain available in the portal. Student preferences
  do not change guardian delivery, password recovery or security messages.

### School notices and automatic email

Run `python manage.py migrate --noinput` before serving this release (included in
`build.sh`). School emails reuse the configured Gmail API or Resend sender and
`PUBLIC_BASE_URL`. No extra sender credentials or paid worker are required.
If the sender authorization expires, both recovery and school mail need it restored.

- Administrators and headteachers: **Notice board → New notice**. Select the
  school, guardians, students or both, then save and preview. Events require a
  future time (Ghana time) and a venue. Only publishing makes the notice visible
  to the selected audience. Reopen it to see email delivery counts.
- Guardian and student recipients must have active learners in that school.
  Linked accounts use their own email; unlinked guardians use their recorded
  contact email. The same mailbox receives a notice once, even for siblings.
- Approving an application sends the offer to the applicant's guardian.
  Conversion or direct active admission confirms registration to the primary
  guardian and student where email is available. Portal account and temporary
  access alerts never contain passwords. Missing or invalid emails are skipped.
- New invoices and payment receipts go only to financially authorized guardians.
  Published assessments and report cards notify students and academically
  authorized guardians; sign-in is required to read results.

Non-recovery messages are queued in the database inside the originating
transaction. A background thread starts after commit. Each message has one
recipient; the worker checks permissions again before sending. Sent means the
provider accepted it, not that it reached the inbox. Reset links and codes stay
out of this queue and are never retried here.

After an interrupted deployment, the next new notification resumes pending
work. To drain it directly, run `python manage.py send_notifications`.
After checking provider logs and fixing an outage, use
`python manage.py send_notifications --school-id 1 --retry-failed` (replace 1
with the school ID). A timeout may mean the provider accepted the message;
check before retrying. Sent, skipped and interrupted in-flight (sending) rows
are not automatically replayed. Review interrupted sends against provider
records before taking further action.

### Existing schools

Back up the target database and test on a staging copy. Run migrations before
serving the new code. Preview one school at a time (replace ICA with its code):

```sh
python manage.py migrate --noinput
python manage.py provision_portals --school ICA
python manage.py provision_portals --school ICA --apply
```

Review the preview before using `--apply`. Each record is rechecked and saved
independently; rerunning skips linked profiles. The command never issues
passwords. Without shell access, administrators can filter **Portal access**
by school and unlinked students or guardians, then process selected records.
Check both lists and **Unmatched logins** (accounts without a profile), then
verify a student and guardian sign-in before rollout.

Active learners see their latest 10 published marks and 3 published term
reports. An active enrolment in the active academic year and an active term
enable the weekly timetable and upcoming published homework.

HR, library, school health, transport, stores and counselling staff can
add, filter, complete and reopen personal tasks. Tasks are scoped to the
account, school and role. Health and counselling tasks only take an activity
and due date. The dashboard links above these personal tasks open the
department's operational registers.

## Department registers

Assign each officer a school and the appropriate role in Users & Roles.
The sidebar and dashboard show the registers for that role. Within their
assigned school, administrators can also manage the first four areas below.
An account without a school cannot access any register.

| Area | Workflow |
| --- | --- |
| HR | Link staff accounts to employment records. Track onboarding, job titles and contract dates. File leave requests for staff. A different HR officer or administrator must approve or decline. Employment status and sign-in permissions are independent. |
| Library | Catalogue each physical copy with a unique accession number. Issue to an active learner, monitor overdue loans and record returns. |
| Stores | Create an item with a unit and reorder level. Receive and issue quantities with a distinct reference per item and direction. Record a reversing movement to correct a mistake. |
| Transport | Add routes and vehicles, then plan a trip with a transport officer as driver and a learner passenger list. Start, finish or cancel a planned journey. |
| School health | Nurses book visits, record attendance or referrals and schedule follow-ups. |
| Counselling | Counsellors book sessions and track outcomes and follow-ups separately from clinic visits. |

Appointments are visible through the portal only to the practitioner who
created them, while assigned to that role and school. No clinical notes,
diagnoses or counselling narratives are collected. Audit entries record
appointment changes without the learner's name or appointment details.
These registers do not include payroll, live vehicle tracking or medical
treatment management.

## Project layout

```
config/            settings, root urls, wsgi/asgi
apps/
  accounts/        custom User model, roles, login, user management
  organisations/   School, Campus
  academics/       AcademicYear, Term, EducationLevel, ClassRoom, Subject, GradeScale
  audit/           AuditLog + middleware + log_action() helper
  dashboard/       role-aware landing page
  departments/     staff, leave, circulation, inventory, transport and appointment registers
  students/        student, guardian, emergency-contact and enrolment records
  admissions/      applications, documents, interviews, decisions, offers and conversion
  attendance/      daily registers, learner marks, submission and absence reporting
  assessments/     assessment setup, grading, result publication and term report cards
  finance/         fees, invoices, receipts, expense approvals and cash summaries
templates/         base layout + one folder per app
static/css/ica.css design tokens, components, animations
```

## Design system

Colour tokens, fonts and layout rules follow SRS §9 exactly:

- Primary Navy `#092A48`, Academy Blue `#1768B3`, Bright Cyan `#16C8D0`,
  Academy Yellow `#F2E735`, Light Blue `#EAF6FC`
- Headings in **Poppins**, body/interface in **Inter**
- Collapsible sidebar + top bar on desktop; bottom navigation on mobile
- Motion: staggered card entrances, animated login gradient, hover-lift cards,
  toasts, skeleton/pulse states — all respecting `prefers-reduced-motion`

## Current delivery boundary

Phase 1, Phase 2, the core Phase 3 academics and attendance workflows, Phase 4
assessment/results/report-card workflows, and the Phase 5 fees, collections,
expense-approval and cash-summary workflows are available. Online payment
gateways, payroll, full general-ledger accounting and the remaining
parent-portal modules are outside this delivery slice.

## Notes

- Uses SQLite locally and automatically switches to PostgreSQL when the
  `DATABASE_URL` environment variable is present.
- Production requires an environment-provided `SECRET_KEY`; Render generates
  this automatically from `render.yaml`.

## Continuous preview deployment on Render

The repository includes a Render Blueprint that provisions a free Python web
service connected to a Neon PostgreSQL database. Each push to the connected
branch can trigger a fresh deployment.

1. In Neon, create a project and open its **Connect** dialog.
2. Copy the pooled connection string (hostname contains `-pooler`). Keep the
   SSL query parameters.
3. In Render, choose **New → Blueprint** and connect this repository.
4. Keep the Blueprint path as `render.yaml` and apply it.
5. Enter the pooled URL as `DATABASE_URL` when prompted.
6. Enter the prompted `DJANGO_SUPERUSER_USERNAME`,
   `DJANGO_SUPERUSER_EMAIL`, and `DJANGO_SUPERUSER_PASSWORD` values.
7. Wait for `/health/` to pass, then open the generated `.onrender.com` URL.

No MCP integration is required. For manual deployment, copy
`.env.render.example` to `.env.render`, replace every placeholder, then use
Render's **Environment → Add from .env** option to import the variables. Never
commit `.env.render`; it is excluded by `.gitignore`.

Render runs `build.sh` on each deployment to install dependencies, collect
static assets, apply database migrations through `DATABASE_URL`, and create or repair the bootstrap
superuser when all three `DJANGO_SUPERUSER_*` variables are present. After the
first successful sign-in, remove `DJANGO_SUPERUSER_PASSWORD` from Render.
Bootstrap preserves existing superusers with a usable password. Do not run
`seed_demo` on the public deployment because its local demonstration
credentials are documented.

The free Render web tier has an ephemeral filesystem. Neon records persist, but
uploaded photos and attachments do not survive every restart or deployment.
Use a paid Render disk or object storage before relying on uploads in production.
