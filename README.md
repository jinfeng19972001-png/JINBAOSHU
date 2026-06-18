# Codex Custom Skills

Personal Codex skills for document translation workflows.

## Skills

- `book-translation-pipeline`: Pipeline for preparing, repairing, translating, proofreading, and auditing Hume research book chapters.
- `pdf-translate`: Extract body text from PDF articles or chapters and translate it into clean Markdown.

## Install On Another Laptop

Clone this repository, then copy the skill folders into your Codex skills directory:

```powershell
git clone https://github.com/<your-github-user>/codex-custom-skills.git
Copy-Item -Recurse .\codex-custom-skills\skills\* "$env:USERPROFILE\.codex\skills\"
```

After copying, restart Codex so the skills list refreshes.

## Notes

- Runtime caches such as `__pycache__` and `.pyc` files are intentionally excluded.
- Real API keys should stay in environment variables or local config files, not in this repository.
