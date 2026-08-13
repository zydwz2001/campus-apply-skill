# Privacy and repository boundary

This repository is designed to be public. It contains code, rules, tests, documentation, and a blank resume schema only.

Never commit:

- `data/resume.yaml` or source resume libraries;
- phone numbers, email addresses, identity numbers, home addresses, student IDs, or emergency contacts;
- PDF/DOC/DOCX resumes and portfolio attachments;
- browser profiles, cookies, session metadata, application URLs, or run reports;
- API keys, tokens, private keys, `.env` files, or machine-specific paths.

The default `.gitignore` excludes these categories. Before publishing a change, review `git status`, scan the staged snapshot rather than only the working tree, and verify that `data/resume.yaml` is ignored.
