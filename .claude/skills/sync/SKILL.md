---
name: sync
description: Sync this repo with GitHub - save local changes as a commit, pull the latest state, and push. Use when the user says "sync", "save and upload", "hochladen", "speichern", "aktualisieren", "neuesten Stand holen", or when starting or finishing work on a device.
---

# Sync with GitHub

Bring the current branch in line with GitHub in both directions, so work can continue on any device. Report to the user in their language, briefly and in plain words.

## Steps

1. **Check the state**
   - `git status --short --branch` and `git remote -v`.
   - If there is no `origin` remote, stop and tell the user.
   - If a merge or rebase is already in progress, stop and explain; do not continue it on your own.

2. **Commit local changes (if any)**
   - Review what changed: `git status --short` and `git diff` (plus `git diff --cached`).
   - Never commit secrets or local data: `.env`, `*.db`, credentials, tokens, `.venv/`. They are in `.gitignore`; if such a file shows up anyway, leave it out and tell the user.
   - Stage with `git add -A` (after the check above), then commit with a short English message in imperative mood that says what changed, e.g. `Add delete confirmation to item list`. One commit for the whole batch is fine.
   - End the commit message with the attribution line from the current system instructions, if one is given.

3. **Get the latest state**
   - `git pull --rebase`
   - On conflicts: run `git rebase --abort`, so nothing is lost, and tell the user which files conflict. Do not resolve conflicts silently.

4. **Upload**
   - `git push`. If the branch has no upstream yet, use `git push -u origin <branch>`.
   - Never use `--force`.

5. **Report**
   - One or two lines: what was committed (or "nothing to commit"), whether new changes came from GitHub, and that the push succeeded.
   - If `requirements.txt` changed in the pulled commits, remind the user to run `.venv\Scripts\pip install -r requirements.txt`.

## Notes

- Sync only the branch that is checked out. Do not switch branches or merge `staging` into `main` unless the user asks.
- If `gh`/Git asks for a login, tell the user to run `gh auth login` (on Windows, if `gh` is not found: `& "C:\Program Files\GitHub CLI\gh.exe" auth login`).
