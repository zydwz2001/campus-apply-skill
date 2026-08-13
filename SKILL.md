---
name: campus-apply
description: Use when helping a user initialize a private local resume library or prepare, inspect, debug, or complete campus recruitment application forms using conversation-isolated browser sessions, safe browser interaction, login/verification checkpoints, attachment-agnostic filling, missing-information capture, and no final submission.
---

# Campus Apply

## Goal and Boundary

Help the current user initialize their own private resume data and complete campus recruitment forms quickly and accurately. This skill is a compact operating guide, not a requirement to force every site through the local CLI.

The final irreversible submission is always manual and is never clicked. Do not upload attachments or ask the user to upload them in this workflow. Login, CAPTCHA, SMS/QR verification, and privacy authorization remain manual checkpoints. If a site hard-blocks the form on a missing attachment, record the blocker and stop; do not turn it into an upload request.

When the user asks to complete an application, that authorizes filling stable resume-backed facts and the optional modules they explicitly request. It does not authorize the final submission.

## Local Sources

- Project: the repository root containing this `SKILL.md`
- Resume source of truth: `data/resume.yaml`
- Optional source resume library, only when present: `data/source/简历库.md`
- Cross-site workflow: `SOP.md`
- Platform/host rules: `rules/`
- Conversation-scoped run reports: `reports/sessions/{session-key}/`
- Optional temporary history, only when present: `本次对话操作记录.md`

Use `resume.yaml` as the source of truth. Read only the paths needed for the current form, do not invent missing facts, and do not expose sensitive values unnecessarily.

## First-Run Resume Import

The public repository never contains a real `data/resume.yaml`. If it is missing, initialize the current user's private local copy before opening an application:

1. If the user supplies a structured YAML/JSON file, or a Markdown file containing fenced YAML/JSON or YAML front matter, run `python resume_tool.py import <user-selected-path>` and then `python resume_tool.py check`.
2. For free-form Markdown, PDF, DOCX, or another resume library, read only the file(s) the user explicitly selected. Map exact facts into the schema in `data/resume.example.yaml`, save the result as `data/resume.yaml`, and leave uncertain or missing values empty. Never search the broader filesystem for resume files and never infer facts.
3. Confirm that `data/resume.yaml` is ignored by Git and that no attachment or source resume was copied into a tracked path. Do not print sensitive values during setup.
4. Do not start browser automation until a local resume file exists and parses successfully. A syntactically valid but incomplete resume may proceed only after reporting the missing stable facts relevant to the current form.

The import tool supports deterministic structured inputs; it intentionally rejects unstructured prose rather than guessing. The assistant may perform the explicit schema mapping for user-selected free-form files under the same no-invention rule.

For a routine live application, load only `resume.yaml` and the matching host rule, if one exists. Do not read all of `SOP.md`, old reports, the source tree, tests, or temporary history as a preflight ritual. Read a named SOP section or inspect code only when the live page exposes a rule gap or reproducible technical failure. Never reread this `SKILL.md` after it has already been loaded for the turn.

## Conversation and Browser Isolation

Treat one Codex conversation as one application workspace. Let the CLI derive its session from the current `CODEX_THREAD_ID`; this creates a distinct browser profile, dynamic CDP port, session metadata, timing state, and report directory for that conversation. A new Codex conversation therefore opens or reconnects only its own controlled browser, while several conversations may work on different links concurrently.

- Keep one active application link per conversation. Use separate Codex conversations for parallel applications.
- Let `--session-id` override `CAA_SESSION_ID`, which overrides `CODEX_THREAD_ID`. In a normal Codex conversation, do not pass an override. Outside Codex, pass a stable unique `--session-id` explicitly.
- Never copy, invent, or reuse another conversation's session id, profile path, CDP endpoint, or report directory.
- Never enumerate, attach to, restart, or close another conversation's controlled browser. `--fresh-browser`, `--session-status`, `--close-session`, and normal reconnects apply only to the current conversation scope.
- For direct Playwright or CDP repair, first read the current conversation's `--session-status` and use only its reported endpoint and profile. Stop if the session key or profile does not match.
- Do not set one shared `CAA_SESSION_ID` across parallel conversations. Automatic `CODEX_THREAD_ID` isolation is the default.
- Isolation permits parallel applications, but simultaneous cold starts can compete for model and browser resources. When speed matters, stagger new conversations until the previous one has opened its page or reached a manual checkpoint; never inspect other sessions to enforce this.

## Fast Success Path

Use this flow by default, especially when the user prioritizes speed:

1. For a newly supplied URL, act after one short status sentence: open it through direct browser interaction or one normal CLI invocation. Treat opening the browser as initialization, never as a checkpoint or completed action. Continue through safe application-entry controls until the page reaches either the actual login/verification UI or the application form. If an entry control opens a new tab or popup, adopt that page and continue there. Session isolation is implicit, so do not run `--session-status` first. Reserve `--session-status` for reconnecting to an existing run, repairing an uncertain controller, or diagnosing a missing URL.
2. Batch the first safe read/probe: load only the needed resume paths and matching host rule, then inspect the live URL and page state. Prefer direct browser interaction on an unfamiliar or dynamic site; use the CLI for a known site, broad safe fill, section expansion, or report generation.
3. Pause only after the real login, verification, or privacy UI is visibly present. Do not ask the user to click `申请/投递/投简历` or to navigate from the job detail page. After the user confirms the checkpoint with `ok`, re-enter the application flow automatically when login redirects back to job detail, then begin inspecting and filling immediately; attachment upload is never a prerequisite or a user action requested by this skill.
4. If an attachment is already present, preserve it and wait for parsing to finish before relying on parsed values. Prefer the same healthy, command-responsive browser session and inspect the visible result. If its controller cannot be reattached or accept commands after one short diagnostic cycle, safely restart the dedicated controlled browser instead of blocking indefinitely or taking over the user's real mouse. Before restarting, record the URL and visible attachment/form state, and tell the user only if login or verification must be repeated; never request a new upload.
5. Preserve the attachment. Keep parser-filled values that visibly match `resume.yaml`; overwrite only conflicts and remove only incorrect or duplicate parser-created records. Do not globally clear a correct form as a ritual.
6. Count repeated sections from real record/card containers. On an unfamiliar add control, verify the first `N -> N+1`; once the mechanism is proven stable, batch the remaining identical additions when faster, then verify the final target count. Fall back to one-at-a-time only after a mismatch.
7. Inspect each control's actual type before selecting a handler. For autocomplete fields such as school or major, enter the query, select the correct visible candidate through a page locator, blur, re-locate after re-rendering, and verify the retained candidate value. Typed text alone is not success and must never be counted as filled. If the first commit method fails, use one different bounded commit method (for example locator click versus keyboard selection), then repair or add the platform adapter when the failure is reproducible; do not immediately hand the control back to the user with a generic custom-control warning.
8. Before filling, enforce the plan-integrity gate: each repeated card index must equal its `collection.N.*` source index; one source path must not feed two distinct repeated-card controls; and an exact label must not fall through to another attribute after its intended path was consumed. Repair the scanner or mapping in the current run when possible; never knowingly continue with a planner defect.
9. Run at most one broad fill pass. Treat its aggregate `filled` count as attempted work, never as completion. Audit the live values immediately, then repair only the mismatched or unverified fields. Allow at most two targeted repair rounds after the broad pass, re-auditing after each round. Continue only while the number of unresolved fields decreases; stop when there is no measurable progress or the same failure repeats.
10. Apply a pre-save correctness gate. Save a draft only when every planned stable field has visible write-back evidence, there are no mismatches or unverified fields, and there is no planner defect. A missing platform auditor is a correctness blocker, not permission to save unverified values. Required manual fields and unresolved section counts may still block overall completion even when the verified automated values are safe to save.
11. Apply the completion quality gate after any save: planned-fill coverage is 100%; mismatches and unverified fields are zero; repeated-section counts equal their resume targets; no unsafe excess card remains; no visible required field is empty; and no planner defect remains. Label the run `可进入人工复核` only when this gate passes. Otherwise label it `仍需修复/确认` and list the exact blockers.
12. Write the report and stop before submission. Do not narrate each read, locator, retry, or audit item; report state changes and decisions.

The live page is the source of truth. Logs, click counts, and aggregate fill counts only show attempted actions.

Speed is a budget, not a finish condition. Keep the broad pass fast and batch safe text fields, but do not stop merely because active automation is under one minute. Spend additional time only on failed fields and only while the audited unresolved count is decreasing.

## Field Policy

Classify each field as:

- `fill`: a stable fact clearly mapped to `resume.yaml`;
- `review`: ambiguous, subjective, job-specific, or technically uncertain;
- `skip`: final consent/submission, referral codes, unrelated target roles, photos, and all attachments.

Typical paths include:

- `basic.*`
- `preferences.*`
- `education.N.*`
- `internships.N.*`
- `projects.N.*`
- `awards.N.*`
- `language_summary`, `summary`
- `links.portfolio`
- `portfolio.fallback_project_name`

Keep matching inside the correct section and index. Generic labels such as `名称`, `内容`, `描述`, `时间`, or `日期` must not borrow data from another section. When both `实习经历/实习经验` and `工作经历/工作经验` sections exist, keep internship records in the internship section and never copy them into work experience. If the page has a work-experience section but no internship section, use the work section as the explicit fallback container for the internship records, preserving their order and source paths.

If a site asks for year/month only, fill year/month only. If an ongoing experience has no `至今` option, report the limitation; use the current month only when that behavior is already user-confirmed for the run.

## Repeated and Resume-backed Sections

- Education target: `len(education)`.
- Internship target: `len(internships)` in a section explicitly labeled `实习经历/实习经验`; if that section is absent and a work-experience section exists, target the same number of work records as a documented internship-to-work fallback.
- Projects target: `len(projects)` whenever the page exposes a project section and the resume has project records; if the page has no dedicated portfolio/works section but does expose project experience, add one additional portfolio fallback card, for a target of `len(projects) + 1`.
- Awards target: `len(awards)` whenever the page exposes an awards section and the resume has award records.
- Campus roles target: `len(campus_experiences)` whenever the page exposes a section explicitly labeled `校内职务` or `在校职务`; preserve record order and fill organization, title, dates, and responsibilities from `campus_experiences.N.*`.
- Language: add one module when explicitly requested, a stable language value exists, and the page exposes a language section.
- Self-evaluation: add one module from the selected self-evaluation version whenever the page exposes a self-evaluation field.
- Portfolio/works: keep this section separate from project experience when it exists. When the page provides one overall work module, fill its link and description from `portfolio.link` and `portfolio.description`; when it provides repeated work items, target `len(portfolio.items)` and preserve item order. When no dedicated portfolio/works section exists but a project-experience section does, represent the portfolio as one additional project card instead.

Projects, awards, campus roles, self-evaluation, and portfolio/works are default resume-backed modules, not opt-in modules. Language remains opt-in unless the user asks for it. Skip a default module only when the user explicitly asks to skip it.

For every repeated module, locate the exact named section and count real record/card children, not field wrappers. Prove that a candidate card contains the record's full field group and that its count agrees with the section counter; a row that owns only one label/control is not a record card. Keep internships in the internship section whenever it exists; use work only as an explicitly reported fallback when internship is absent. Click that section's own add control, verify the first visible `N -> N+1` after re-rendering, batch only a proven deterministic control, verify the final count, and rescan indexes before filling. A click without a visible count increase is an `unverified action`, not success.

When the page has more cards than the resume target, do not silently accept the excess. Remove only a trailing visibly blank card or a parser-created card whose key visible values exactly duplicate another card; verify `N -> N-1` and rescan afterward. Otherwise keep it untouched and report the exact excess-card blocker for review.

Project and portfolio rules:

- Leave project role and project dates blank when they are not required.
- If a project-link field exists, fill `projects.N.link`.
- If no project-link field exists, append `链接：<projects.N.link>` to that project's description.
- Treat a section explicitly labeled `作品/作品集` as portfolio data, not as another project-experience section.
- If an overall portfolio/works link field exists, fill `portfolio.link`; fall back to `links.portfolio` only when needed for compatibility. This value is the public GitHub Pages site, never `portfolio.repository_link` or another GitHub repository URL.
- If one overall portfolio/works description field exists, fill the complete `portfolio.description`. If the page instead exposes repeated work title/description fields, fill `portfolio.items.N.title` and `portfolio.items.N.description` in order.
- If no dedicated portfolio/works section exists but a project-experience section exists, add exactly one project card after the normal project records. Set its name to `portfolio.fallback_project_name` (the YAML value is `个人作品集`), put the public portfolio URL from `portfolio.link` (falling back to `links.portfolio`) in the project-link field, and fill the description with the complete `portfolio.description`. This fallback card is an additional project record, not a replacement for any `projects.N` record.
- If the fallback project has no project-link field, append `链接：<portfolio.link>` to that fallback card's description. If neither a dedicated portfolio field nor a project section is available, report the missing placement as review; do not upload a substitute attachment or invent a link.
- Keep `portfolio.attachment_path` as the source reference for a portfolio attachment field, but classify the control as manual and never upload it.
- If an explicit portfolio/works section exists but has no link field, leave that item for the user; do not upload a substitute attachment or append the portfolio URL to an unrelated section.
- Report missing links rather than inventing them.

## Attachment Policy

Attachments are out of scope. Never click an upload control, set a file input, or ask the user to upload anything. After login/verification and the user's `ok`, fill the available resume-backed fields immediately.

If an attachment is already present, wait for parsing to finish and verify its visible record, preserve it and matching parsed values, overwrite only conflicts, remove only incorrect/duplicate parsed records, and recount repeated sections before adding. Keep the same healthy controller when possible. If no attachment is present, fill every other available field; when the next step is hard-blocked, report a manual blocker and stop. Inherited login state, cleanup logs, and pre-restart state are not proof of attachment presence, so reverify it visibly after any restart without requesting another upload.

## Optional CLI

Run from the project directory in an interactive terminal/PTY. On this Windows
installation, always use the repository virtual-environment interpreter so the
installed Playwright and PyYAML versions are deterministic. Invoke it directly;
activation is not required:

```powershell
& .\.venv\Scripts\python.exe .\direct_apply.py '<job-or-application-url>'
```

Confirmed stable fields:

```powershell
& .\.venv\Scripts\python.exe .\direct_apply.py '<job-or-application-url>' --fill-confirmed --fill-experience-dates --fill-education-levels
```

Use the CLI only when it supports the current site and leaves a command-responsive browser controller. An `input()`-only keep-open state preserves the window but is not a usable continuation channel. Prefer direct browser interaction for unfamiliar dynamic forms. Reuse the current tab when healthy; if it is expired, wrong, uncontrollable, or cannot be reattached after a short diagnostic attempt, restart safely and reverify login, attachment, and form state instead of waiting indefinitely.

The CLI automatically uses `CODEX_THREAD_ID` in Codex. Outside Codex, add a stable unique key to every follow-up command for the same application:

```powershell
& .\.venv\Scripts\python.exe .\direct_apply.py '<job-or-application-url>' --session-id '<unique-application-session>'
```

## Browser Control and Recovery

- Use Playwright locators, DOM events, or an ephemeral localhost CDP connection with the current conversation's dedicated recruitment profile. Each conversation must have a different profile and automatically assigned port. Keep the controller capable of receiving follow-up commands across login and verification checkpoints; do not make a blocking `input()` prompt the only continuation mechanism.
- Batch unambiguous text fields and already-proven repeated actions through page-level automation; handle dynamic pickers and ambiguous controls individually. Verification should catch errors without forcing every stable field through a separate round trip.
- Do not use macOS Accessibility coordinate clicks, `CGEvent`, AppleScript/System Events, PyAutoGUI, OS-level clipboard keystrokes, or any other automation that moves the real pointer, steals application focus, or competes with the user's keyboard. This prohibition applies even as a same-session repair fallback.
- Browser-internal locator clicks and Playwright's virtual mouse are acceptable when they do not move the system pointer. The user may keep using other applications, although simultaneous edits in the same controlled tab should still be avoided.
- Recover within a fixed budget: perform one re-scan and at most one controller reconnect, using no more than two diagnostic commands or about 20 seconds of tool time. If it remains unusable, restart the dedicated controlled browser when safe or report the manual blocker. Do not repeat `--session-status`, source inspection, or the same failed locator loop.
- Before restarting, verify the exact session key, controlled profile, URL, visible attachment, and unsaved form state. Never close or manipulate a personal browser or another conversation's browser. If restart may lose login/verification state or unsaved work, explain the impact; do not recover by requesting or performing an upload.
- Install narrowly required automation dependencies without a separate prompt when they are reputable and scoped to the project `.venv`, workspace, or Playwright runtime. Pin or record versions and installation commands. Do not install system-wide packages, browser extensions, remote-control services, or persistent OS settings without explicit approval.
- Treat repeated technical failure as a signal to change approach. Do not keep retrying the same locator, broad fill, or controller path.

## Autocomplete Commit Contract

For school, major, company, location, and similar query-backed controls:

1. identify the input and its owning section/card;
2. enter the source query and wait for the live result list;
3. choose the intended entity from a visible candidate through a page locator, normalizing whitespace and full-width/half-width punctuation only for matching;
4. blur or advance through the page normally;
5. re-locate the control after re-rendering and verify the retained selected label or stable value.

Treat native free-text inputs and query-backed controls differently. A query-backed control may expose an editable `<input>`, but that does not make direct value injection a valid fallback. Never increment `filled`, save, or report success until a candidate-selection postcondition survives blur and re-render.

On the first retained-value failure, re-scan the owning card, confirm the intended record index, and try one alternate commit path without rerunning the whole form. On a known platform, patch or invoke its adapter instead of repeating the same generic handler. Only report a technical blocker after both bounded commit paths fail or candidates remain materially ambiguous, and include the exact field, source value, observed candidates/state, and attempted mechanisms. Never reduce this to a generic “毕业院校/专业自定义控件未能稳定保留写入” handoff when deterministic inspection or an adapter repair remains possible.

If multiple candidates remain materially ambiguous, leave the control for review or ask the user. A query string that was never committed to a candidate is a technical failure, not a correctly filled field.

Platform mechanics belong in `rules/` or generalized project code. Do not keep long employer-specific selector recipes in this skill.

## Timing and Progress

Track these phases separately with start/end timestamps when practical:

- `active_automation`: scanning, filling, verification, and report work;
- `manual_wait`: login, CAPTCHA, verification, privacy, and user review;
- `recovery`: reconnecting, debugging, or restarting automation;
- `browser_residency`: time the controlled browser remains open after active work.

Report active automation time and total wall-clock time separately. Never describe manual waiting or browser residency as execution time. Send one brief opening status and then update only on a material state change, a required manual checkpoint, completion, or when active work would otherwise be silent for 60 seconds. A timeout update must be a single state-and-next-action sentence. Do not repeat the plan, safety boundary, completed microsteps, or “final submission was not clicked” until the final handoff.

The 60-second interval controls progress communication only. It is not a timeout, a target duration, or evidence that the form is complete.

## Model and Reasoning Choice

Use Terra at medium reasoning for a known platform whose scanner, writer, and visible-value auditor already pass representative fixtures. Upgrade the current run to Terra high when the page is unfamiliar, labels change after selection, custom controls dominate, a planner defect is detected, or the first audit exposes a new adapter gap. Use Sol high for difficult adapter/debug work or a novel form whose structure cannot be made reliable with deterministic inspection. Do not upgrade every routine form by default.

A stronger model never replaces the plan-integrity, write-back, section-count, and completion gates. If an auditor is missing or values cannot be verified, stop with an explicit blocker or implement the adapter; do not call the run complete based on model confidence.

## Final Audit and Handoff

Before closure, make a final read-only audit after the bounded audit-and-repair loop:

- exact application URL and title;
- attachment filename/count;
- repeated-section counts against resume targets;
- key visible values in each section;
- required fields that are visibly empty;
- technical failures, planner defects, and unverified actions;
- privacy/consent state;
- final submit button is still visible and was not clicked.

The report must distinguish:

- `correctly filled`: visible value matches its resume source;
- `technical failure`: source value exists but the control did not retain it;
- `planner defect`: the wrong section/path was used;
- `unverified action`: an action was attempted without a visible postcondition.

The report summary must include planned stable fields, visibly verified fields, coverage percentage, mismatch count, unverified count, targeted repair rounds, and the quality-gate verdict. Never use `ready`, `完成`, or `可进入人工复核` for a failed gate.

Call value evidence `write-back` or `写后` unless an explicit Save action was performed and verified. If a platform lacks a dedicated auditor, report that limitation once with the affected count; never repeat the same generic “no auditor” line for every field. Do not list a planner/locator failure as a missing resume fact when the source value already exists elsewhere in `resume.yaml`.

Include a section named `目前简历库缺少/需补充的信息`. Separate genuine resume-data gaps from technical failures. Ask about missing stable facts only when they block the current application or are worth saving.

Always state that final submission was not clicked.

## Learning After a Run

Save only reusable lessons:

- platform/component mechanics -> `rules/{host-or-platform}.json` or generalized project code;
- stable user facts -> `data/resume.yaml` after user confirmation;
- cross-site process improvements -> `SOP.md`;
- temporary run history -> `本次对话操作记录.md` only when useful.

Do not save job ids, application URLs, campaign tokens, employer-specific wording, or one-off role/city/referral choices as durable rules. Capture the mechanism, not the company.

Do not let note-taking interrupt a live application. Update reusable guidance only after the form is safe and stopped before submission.
