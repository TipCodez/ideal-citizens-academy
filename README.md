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

## Project layout

```
config/            settings, root urls, wsgi/asgi
apps/
  accounts/        custom User model, roles, login, user management
  organisations/   School, Campus
  academics/       AcademicYear, Term, EducationLevel, ClassRoom, Subject, GradeScale
  audit/           AuditLog + middleware + log_action() helper
  dashboard/       role-aware landing page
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
first successful sign-in, remove `DJANGO_SUPERUSER_PASSWORD` from Render so a
later deployment cannot reset the administrator password. Do not run
`seed_demo` on the public deployment because its local demonstration
credentials are documented.

The free Render web tier has an ephemeral filesystem. Neon records persist, but
uploaded photos and attachments do not survive every restart or deployment.
Use a paid Render disk or object storage before relying on uploads in production.
