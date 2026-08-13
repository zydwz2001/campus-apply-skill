# Application workflow reference

Read this reference only after a recruitment page or application form has been opened.

## 1. Non-negotiable boundaries

1. Never click the final or irreversible submit action.
2. Never upload an attachment or ask the user to upload one in this workflow.
3. Leave login, CAPTCHA, SMS/QR verification, and privacy authorization to the user.
4. Use `data/resume.yaml` as the only source of personal facts. Do not invent missing values.
5. Use only the browser belonging to the current conversation.
6. Preserve exact resume wording unless the user explicitly asks for a separate rewritten version.

## 2. Reach the real form

1. Open the supplied URL, or the exact official role selected from the user's employer/role description.
2. Follow safe `申请/投递/Apply` entry controls until login or the actual form is visible.
3. Adopt a popup/new tab when the entry control opens one.
4. Verify progress by URL, page kind, modal, popup, or visible content; a click return value is not proof.
5. Pause only at a real login/verification/privacy checkpoint.
6. After the user says `ok`, continue automatically and re-enter the form if login redirected to the job detail page.

## 3. Plan integrity

For each visible control, record its section, card index, label, control type, intended resume path, and policy (`fill`, `review`, or `skip`).

Before writing anything, require:

- repeated card index equals the source collection index;
- one source path does not feed two distinct repeated-card controls;
- an exact label does not fall through to another attribute after its intended path is consumed;
- internship, project, education, award, campus, and portfolio data stay in their named sections;
- ambiguous generic labels remain unresolved until their owning section/card is proven.

Repair planner defects before filling. Never knowingly continue with a wrong section or index.

## 4. Repeated sections

- Education target: `len(education)`.
- Internship target: `len(internships)` in an internship section; use work experience only when no internship section exists.
- Project target: `len(projects)` plus one portfolio fallback card only when there is no works/portfolio section and a portfolio exists.
- Award target: `len(awards)`.
- Campus target: `len(campus_experiences)`.
- Portfolio target: one overall module or `len(portfolio.items)`, depending on the page.

Count real record/card containers, not field wrappers. Verify the first add changes `N -> N+1`; batch later additions only when the same control is deterministic. Recount and rescan indexes after every structural change.

Remove only a trailing visibly blank card or an exact duplicate created by the page parser. Leave any other excess record untouched and report it.

## 5. Custom controls

For school, major, company, location, and similar query-backed controls:

1. identify the owning section and card;
2. enter the source query;
3. wait for visible candidates;
4. select the intended candidate through the page;
5. blur or advance normally;
6. re-locate after re-rendering and verify the retained selected value.

If the first commit fails, rescan the same card and try one different bounded commit method. Treat an uncommitted query as a technical failure, never a filled field.

## 6. Date precision

- Preserve a full date when the resume provides one.
- When the resume provides year and month only but the site requires a day, select day `01` for every date, including start dates, end dates, graduation dates, and award dates.
- Convert `2025-06`, `2025.06`, or `2025年6月` to `2025-06-01` only at a day-required control; keep the YAML value at its original precision.
- Keep `至今/现在` unchanged and use the site's current/ongoing control when one exists.
- When the resume provides only a year, leave the missing month/day for review instead of inventing them.
- Verify the retained year, month, and day after the control loses focus or re-renders.

## 7. Fill and repair budget

1. Preserve parser-filled values that visibly match the resume.
2. Run at most one broad pass for stable fields.
3. Audit visible values immediately.
4. Run at most two targeted repair rounds.
5. Continue only when the unresolved count decreases.
6. Save a draft only when all planned stable values have verified write-back and no planner defect remains.

Aggregate fill counts show attempted work only. They are not completion evidence.

## 8. Portfolio placement

- Use `portfolio.link` for a public portfolio page; do not substitute a repository URL.
- Keep a dedicated works/portfolio section separate from project experience.
- When no works section exists, add one project fallback card after normal projects using `portfolio.fallback_project_name`, `portfolio.link`, and `portfolio.description`.
- If no link field exists on the fallback card, append the portfolio link to that card's description only.
- Treat `portfolio.attachment_path` as a local reference and never upload it.

## 9. Final audit

Perform one final read-only audit:

- exact URL and title;
- repeated-section counts versus resume targets;
- key visible values in every section;
- visibly empty required fields;
- technical failures, planner defects, and unverified actions;
- privacy/consent state;
- final submit control remains visible and untouched.

Report planned stable fields, visibly verified fields, coverage, mismatch count, unverified count, repair rounds, and the quality-gate result. Separate real resume-data gaps from technical failures. Always state that final submission was not clicked.
