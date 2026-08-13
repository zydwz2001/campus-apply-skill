---
name: campus-apply
description: Safely prepare and fill campus-recruitment applications from the user's private local resume. Use whenever the user says “投递”, “申请职位”, “填网申”, provides a campus-recruitment/job URL, asks to continue an application, or needs the locally imported resume normalized. Use available browser/computer tools, keep login and verification manual, never upload attachments, and always stop before final submission.
---

# Campus Apply

## Objective

Prepare and fill one recruitment application using the current user's private resume. Use the host Agent's existing browser or computer-use capability. Do not ask the user to install Python, Git, browser drivers, extensions, packages, or this Skill again.

Never click the final or irreversible submit action. Never upload attachments. Keep login, CAPTCHA, SMS/QR verification, privacy authorization, and ambiguous subjective choices under user control.

## Local Files

Resolve every path relative to this `SKILL.md`:

- `data/resume.yaml`: private local resume and source of truth.
- `data/resume.example.yaml`: public schema reference.
- `references/application-workflow.md`: detailed filling and audit rules; read it only when opening or filling a form.
- `rules/`: reusable host-specific hints; read only the file matching the live host.
- `reports/sessions/`: private per-run reports when the host permits local writes.

Do not search the broader filesystem for resumes. Do not print sensitive resume values unless the user explicitly asks to review them.

## Resume Normalization Gate

The one-file installer writes `data/resume.yaml`. Before opening a job page:

1. Load the YAML and confirm it is a mapping.
2. If `_import.needs_agent_review` is true, normalize the extracted `_source.text` into the public schema automatically:
   - copy only exact facts supported by the text;
   - preserve wording for experience and project descriptions;
   - leave uncertain or missing values empty;
   - never infer identity, dates, scores, preferences, or disclosures;
   - preserve `_source` locally for traceability;
   - set `_import.needs_agent_review` to false and record `_import.reviewed_at` after the normalized YAML has been re-read successfully.
3. If the source text is empty or unreadable, report one concise import blocker and ask the user to drag a text-based PDF, DOCX, Markdown, TXT, YAML, or JSON file onto `CampusApply.exe` again.
4. Continue directly to the application after successful normalization. Do not make the user inspect or edit YAML as a setup step.

## Start an Application

Treat one conversation as one application workspace.

1. If the user provides a URL, open that exact URL. If the user names only an employer and role, locate the employer's official careers listing; ask only when multiple materially different roles remain ambiguous.
2. Continue through safe application-entry controls until the actual login/verification UI or application form is visible. Do not hand a job-detail page back to the user as a navigation task.
3. Pause only for login, CAPTCHA, SMS/QR verification, or privacy authorization. After the user says `ok`, re-enter the form automatically when needed.
4. Inspect the visible form, read only the needed resume paths and matching host rule, then create a field plan.
5. Fill stable facts, audit visible write-back, repair only mismatches, and stop before final submission.

If the host Agent has no usable browser/computer capability, state that capability blocker. Do not respond with dependency-install commands.

## Field Policy

Classify every control:

- `fill`: a stable fact with one clear resume path.
- `review`: ambiguous, subjective, job-specific, or technically unverified.
- `skip`: final consent/submission, referral codes, photos, all attachments, and unrelated preferences.

Common paths include `basic.*`, `preferences.*`, `education.N.*`, `internships.N.*`, `projects.N.*`, `awards.N.*`, `campus_experiences.N.*`, `language_summary`, `summary`, `portfolio.*`, and `links.*`.

Keep every repeated card aligned with the same source index. Never let generic labels such as `名称`, `内容`, `描述`, `时间`, or `日期` borrow data from another section. Keep internships in an internship section when one exists; use a work-experience section only as an explicitly reported fallback.

Preserve the resume's date precision. When a resume value contains a year and month but no day, and the site requires a day, use day `01` for every date including both start and end dates. For example, map `2025-06` to `2025-06-01`. Preserve an explicit source day, keep `至今/现在` semantics unchanged, and do not invent a month or day when the source contains only a year.

## Interaction Safety

- Inspect a control's real type before choosing a handler.
- For autocomplete fields, type the query, select a visible candidate, blur, re-locate after re-rendering, and verify the retained value. Typed text alone is not success.
- Count real repeated record/card containers. Verify the first addition changes `N -> N+1`, then verify the final count.
- Remove only a trailing blank card or an exact parser-created duplicate; otherwise leave excess records for review.
- Preserve correct parser-filled values. Overwrite only visible conflicts and never globally clear a correct form.
- Never move the user's real pointer, steal keyboard focus with OS automation, or manipulate another conversation's browser.

## Attachments and Submission

Do not click upload controls, set file inputs, or ask the user to upload an attachment as part of this workflow. If an attachment is already present, preserve it and verify only its visible parsed result. If the site hard-blocks progress without an attachment, report the blocker and stop.

Never click `提交`, `确认投递`, `立即投递`, `Submit`, `Final submit`, or any equivalent irreversible action.

## Completion Gate

Before calling the form ready for human review, require all of the following:

- every planned stable field has visible write-back evidence;
- mismatches and unverified fields are zero;
- repeated-section counts match resume targets;
- no unsafe excess card or planner defect remains;
- no visible required field is empty, except items explicitly classified as manual;
- the final submit control remains visible and was not clicked.

Allow one broad fill pass and at most two targeted repair rounds. Continue only while unresolved items decrease. If the gate fails, say `仍需修复/确认` and list exact blockers; do not say `ready` or `完成`.

Write a private report when possible with the URL, section counts, verified coverage, mismatches, unverified actions, manual blockers, and missing resume facts. Always state that final submission was not clicked.
