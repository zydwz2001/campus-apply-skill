# Local resume data

Only `resume.example.yaml` and this file belong in Git.

- `resume.yaml`: the current user's private structured resume. It is ignored by Git.
- `source/`: optional user-selected source resumes or notes. The whole directory is ignored by Git.
- local PDF/DOC/DOCX files: ignored by Git and never uploaded by this project.

Initialize or import data from the repository root:

```powershell
python resume_tool.py init
python resume_tool.py import "<path-to-structured-resume>"
python resume_tool.py check
```

The importer accepts YAML, JSON, YAML front matter, and a single fenced YAML/JSON Markdown block. It rejects unstructured prose instead of guessing. A user may explicitly ask an assistant to map a selected free-form source into the public schema; unknown facts must remain empty.

Before committing, verify that private files are ignored:

```powershell
git check-ignore data/resume.yaml
git status --short
```
