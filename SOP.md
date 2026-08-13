# Campus Apply Assistant SOP

This SOP defines the cross-site workflow for completing campus recruitment forms quickly while keeping login, consent, and final submission under user control. Attachment upload is excluded from the workflow.

## 1. Non-negotiable Boundaries

1. Never click a final or irreversible button such as `提交`, `确认投递`, `Submit`, or `Final submit`.
2. The user handles login, CAPTCHA, SMS/QR verification, and privacy authorization. The assistant neither uploads attachments nor asks the user to upload them.
3. Use `data/resume.yaml` as the source of truth. Do not invent facts or trust PDF parsing blindly.
4. Preserve the active application tab. If an attachment already exists, leave it unchanged during filling and repair.
5. Stop before submission and report the visible final state, missing facts, technical failures, and manual steps.
6. Scope every controlled browser to one Codex conversation. Never attach to, restart, close, or reuse another conversation's browser session.

7. Internship descriptions are exact source text. Do not summarize, polish, shorten, merge, translate, or generate replacement wording unless the user explicitly requests a separate version and confirms it as a new resume field.

## 2. Project Files

```text
direct_apply.py              optional CLI entry point
resume_tool.py               private resume initializer/import validator
browser_agent.py             browser scanning/filling logic
data/resume.yaml             private local structured resume data (Git-ignored)
data/resume.example.yaml     public schema example
data/README.md               local data and import rules
rules/                       reusable platform/host field rules
reports/                     latest run reports
.chrome-profiles/             browser profiles isolated by conversation session key
本次对话操作记录.md             temporary run history
```

Store stable user facts in `resume.yaml`, platform mechanics in `rules/` or generalized code, and cross-site process improvements in this SOP.

The public repository must never contain `data/resume.yaml`, source resumes, attachments, browser profiles, or reports. On first use, import a user-selected structured source with `resume_tool.py`, or map a user-selected free-form source into the public schema without inventing missing facts. Do not scan the user's filesystem for possible resumes.

## 3. Fast Workflow for a New Site

### 3.1 Preflight

1. For a newly supplied URL, open it with direct browser interaction or one normal CLI invocation; `CODEX_THREAD_ID` scopes the session automatically. Do not run `--session-status` first.
2. Use `--session-status` only to reconnect to an existing run or diagnose an uncertain controller, then identify the live state: job detail, login, attachment-blocked page, or form.
3. Inspect the page before choosing automation. Prefer browser-first work for an unfamiliar or dynamic site.
4. Use the CLI only when it is likely to save time on scanning, broad safe filling, section expansion, or a known platform.
5. Read only the resume paths needed for visible fields and the matching host rule, if present. Do not load this whole SOP, old reports, the source tree, or tests during a normal live preflight.

### 3.2 Reach the Form Without an Attachment Gate

1. Treat browser launch as initialization and continue clicking safe `申请/投递/投简历` entry controls until the real login/verification UI or form is visible; do not hand the user a job-detail page and ask them to navigate.
2. When an entry control opens a new tab or popup, switch the controlled page to it and continue. Verify every click by URL, page-kind, popup, modal, or visible-content change; a click return value is not progress.
3. Let the user complete login and verification only after that UI is visibly reached.
4. Re-check whether login redirected to the job detail page; enter the application form again automatically when needed.
5. Do not click an upload control or ask the user to upload a file.
6. Continue scanning and filling every available resume-backed field, whether or not an attachment control is visible.
7. If the site hard-blocks the next form step because an attachment is missing, record the blocker and stop before that step.

Login/verification readiness is the only manual workflow gate; attachment readiness is never a gate.

### 3.3 Reconcile Parser Output

Treat parser output as untrusted but potentially useful:

1. verify the attachment filename/count first;
2. compare visible parser-filled values with `resume.yaml`;
3. keep values that are already correct;
4. overwrite only conflicts;
5. remove only incorrect or duplicate parser-created records;
6. recount repeated sections after any cleanup.

Do not globally clear a correct form. Correct final values matter more than whether the assistant typed every field itself.

### 3.4 Diagnose Repeated Sections

For education, internships, projects, awards, languages, self-evaluation, and works:

1. locate the exact named section;
2. count real record/card containers, not inputs, field wrappers, delete buttons, or duplicated labels;
3. calculate `target - current`;
4. click the add control inside that exact section;
5. on an unfamiliar control, verify the first visible count increase;
6. when the first verified increase is exactly `N -> N+1` and the platform adapter marks the control deterministic, batch the remaining bounded clicks and verify the final target count;
7. if the first increase is larger than one or the batch postcondition mismatches, return to one-at-a-time verification without guessing the increment;
8. rescan indexes before filling.

A successful click without a visible count increase is an `unverified action`, not a successful expansion.

Targets normally come from the resume. These modules are default targets whenever the page exposes the corresponding section; the user must explicitly say to skip one if it should be omitted:

- education: `len(education)`;
- internships: `len(internships)` in a section explicitly named `实习经历/实习经验`; when that section is absent and a work-experience section exists, use the work section only as an explicitly reported fallback;
- projects: `len(projects)`; when no dedicated portfolio/works section exists but a project section does, add one additional fallback project card, for a target of `len(projects) + 1`;
- awards: `len(awards)`;
- language: one module when explicitly requested and a stable language value exists;
- self-evaluation: one module from the selected self-evaluation version;
- portfolio/works: one overall module when a stable portfolio link exists, or `len(portfolio.items)` for repeated work items.

Never use the internship-to-work fallback when a real internship section exists.

### 3.5 Fill Once

1. Classify each field as `fill`, `review`, or `skip`.
2. Match fields inside the correct section and repeated index.
3. Inspect the actual HTML/widget type before choosing a handler; labels do not determine control type.
4. Fill stable text fields first, then custom selects, dates, radios, and checkboxes.
5. Re-locate controls after any page re-render.
6. Verify visible retained values, not hidden DOM state or click return values.
7. For school/major and other autocomplete controls, type the query, wait for candidates, commit one visible candidate, blur, re-locate, and verify. Do not fall back to direct input injection or count an uncommitted query as filled.

Run one broad pass only. If a platform-specific field fails, stop broad autofill and keep the browser open.

For a known platform with an explicit form-level save action, fill the planned fields first, execute one explicit save, wait for a new save-success postcondition, and then run one read-only audit. Do not treat an old success label, attempted fill count, or click return value as proof.

### 3.6 Targeted Repair

When the user asks to continue or prioritizes speed:

1. reuse the same tab and attachment state;
2. identify only the fields or sections that visibly failed;
3. patch the smallest reusable handler or interact directly with those controls;
4. for a failed autocomplete, use one alternate commit path and then patch the matching platform adapter when the same component is reproducible;
5. repair only those targets;
6. verify each repaired visible value once after blur and re-render;
7. do not rerun the whole form or return a generic custom-control warning while deterministic repair remains possible.

Limit controller recovery to one re-scan and one reconnect (at most two diagnostic commands or about 20 seconds of tool time). If that fails, restart only the dedicated browser when safe or report the blocker; do not keep repeating status probes or source-code searches while the live form waits.

Reopen the browser only when the current page is expired, wrong, or unusable.

### 3.7 Final Read-only Audit

Before handoff, inspect without changing the form:

- exact URL and page title;
- attachment filename/count, if an attachment already exists (read-only);
- repeated-section counts against resume targets;
- key visible values in every populated section;
- required fields that remain visibly empty;
- privacy/consent state;
- final submit button is still visible and has not been clicked.

One final audit is enough unless the page changes after it.

## 4. Mapping Rules

Generic labels such as `名称`, `描述`, `内容`, `时间`, and `日期` must never fall back across sections. A source value in one section cannot fill another section merely because the label looks similar.

Project and portfolio policy:

- Leave project role and dates blank when they are not required.
- Fill an explicit project-link field from `projects.N.link`.
- If no project-link field exists, append `链接：<projects.N.link>` to that project's description.
- Fill an explicit portfolio/works link field from `portfolio.link` and fall back to `links.portfolio` only for compatibility.
- Fill an explicit portfolio/works description field from `portfolio.description`.
- If the page asks for repeated work-item title/description pairs, fill them from `portfolio.items.N.title` and `portfolio.items.N.description` in order.
- If no dedicated portfolio/works section exists but a project-experience section exists, add exactly one project card after the normal project records. Use `portfolio.fallback_project_name` (the YAML value is `个人作品集`) as the project name, use the public URL from `portfolio.link` (falling back to `links.portfolio`) as the project link, and reuse the complete `portfolio.description` as the project description.
- If that fallback project has no project-link field, append `链接：<portfolio.link>` to its description. Do not duplicate the fallback card when an explicit portfolio/works section exists.
- Keep portfolio attachment upload manual, but use `portfolio.attachment_path` as the source-of-truth file reference.
- If an explicit portfolio/works section exists but has no link field, leave it for the user; do not substitute the URL into an unrelated field.

For year/month widgets, fill only year/month. When a YAML date has month precision only but the page requires a full date, expand the range to the first day of the start month and the last calendar day of the end month. The user has a confirmed persistent preference: for ongoing experience without a `至今` control, use the current month; if the control requires a full date, use the last calendar day of the current month.

Internship-description control:

- Every internship description must map only to `internships.N.description` for the same card index.
- After a description is corrected in `resume.yaml`, do not trust the existing parsed/page value. Clear or overwrite only the internship-description controls, then refill from the current YAML.
- A description is successful only when the visible textarea matches the YAML text after line-ending normalization and the same card's company/role still matches. A write count is not verification.
- If card identity or text comparison fails, stop the broad fill and report a `technical failure`; do not invent a shorter fallback.

## 5. CLI and Browser Handling

Run a real CLI fill as a bounded command:

```bash
python direct_apply.py '<job-or-application-url>' \
  --fill-confirmed --fill-experience-dates --fill-education-levels
```

`--include-optional-sections` remains the opt-in switch for the language module. It is no longer required for projects, awards, self-evaluation, or portfolio/works: those four are filled by default when the page exposes them and the resume library has a stable value. An explicit user instruction to skip a module takes precedence.

- Login checkpoints return `need_login` and exit immediately; they never wait on `input()`.
- After the user completes login/verification, run the same command again. Attachment flags are legacy compatibility options and do not trigger upload behavior.
- In Codex, each command derives its isolation key from `CODEX_THREAD_ID`. A different conversation therefore receives a different profile, dynamic localhost CDP port, session file, timing state, and `reports/sessions/{session-key}/` directory.
- Each command reconnects only to the current conversation's dedicated browser through localhost CDP, then disconnects without closing Chrome.
- Keep one active application link per conversation. Use separate Codex conversations for parallel links; never reuse another conversation's session id, profile path, or endpoint.
- Outside Codex, pass the same stable unique `--session-id` on every command belonging to one application. Do not share it between concurrent applications.
- Preserve parser-filled values by default. Use `--clear-parsed` only after a visible audit justifies a full reset.
- Use `--fresh-browser` when the current conversation's exact dedicated session is irrecoverably stale; explain any login/verification loss first. Use `--close-session` to close only that profile.
- Do not use `--close-on-finish` for normal real applications or debugging.
- Treat reports and fill counts as attempted actions, not proof.
- Do not use OS-level pointer, keyboard, clipboard, or Accessibility automation for form filling or repair.
- Never target a personal browser, another conversation's browser, or an unrelated tab by display name, profile, endpoint, menus, or address bar.
- Do not enable persistent browser/developer settings without explicit authorization.

## 6. Failure Classification

Use these labels consistently:

- `correctly filled`: the visible value matches its resume source;
- `technical failure`: the source value exists but the widget did not retain it;
- `planner defect`: the wrong section/path was selected;
- `unverified action`: the tool attempted an action but the visible postcondition was not confirmed;
- `missing information`: a required stable fact is absent from the resume library.

Do not report technical failures as missing resume information.

## 7. Reusable Learning

After the form is safe and stopped before submission:

- save stable user facts only after user confirmation;
- put reusable platform/component behavior in `rules/{host-or-platform}.json` or generalized code;
- put cross-site workflow improvements in this SOP;
- keep company/job-specific history only in the report or temporary operation notes.

Do not create durable rules from company names, job IDs, source tokens, campaign URLs, target cities, referral choices, or one-off wording. Capture the mechanism instead.

## 8. Closing Report

Every report should include:

```text
Current state:
- attachment present
- form filled / remaining failures
- final submission not clicked

Correctly filled:
- ...

Technical failures / unverified actions:
- ...

目前简历库缺少/需补充的信息:
- ... or none

Manual steps:
- privacy/consent if not yet completed
- final submission
```

Success means the live form is correct, complete enough to submit, and still stopped before the irreversible action.
