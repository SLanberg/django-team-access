# Rule: Quick Commit Command ('commit' / 'comment')

## Trigger
When the user sends exactly one of these single words:

- `commit`
- `comment`

## Inspect Changes and Establish Context
Before writing the command, silently inspect the repository:

- Run `git status --short`, `git diff --cached`, and `git diff` to identify staged and unstaged changes.
- If there are staged changes, describe only those changes, because they are what `git commit` will commit.
- If nothing is staged, use the unstaged diff and inspect relevant untracked files to draft a message for the pending work. Do not stage files automatically; the user must stage the intended changes before using the command.
- Read relevant surrounding code, project instructions, and documentation when needed to understand the changed behavior and its purpose. Use recent commit history only to understand repository conventions, never as evidence of current changes.
- Ground every claim in the inspected changes or verified context. Do not invent features, motivation, fixes, test results, or outcomes. Include a reason only when supported by the evidence.
- Choose the Conventional Commit type and optional scope from the actual changes. Write a concise subject and concrete body bullets explaining what changed and, when supported, why it matters.
- Do not claim tests passed unless their results were actually observed for the current changes.
- If there are no pending changes, output only a command block containing `# No pending changes found; no commit message generated.` Do not fabricate a commit message.
- Inspect silently even though the final response must contain only the command block. This trigger requests a suggested command; do not execute a commit or modify the staging area.

## Strict Output Requirement
Output **ONLY** the ready-to-copy, expanded `git commit` command block and **absolutely nothing else**:

- No introductory greetings or pleasantries.
- No explanatory analysis or file lists.
- No follow-up questions.
- Use Conventional Commits.
- Write all commit messages in **US English (en-US)**. Use American spelling, vocabulary, and grammar consistently. Never use British English.

## Format Example
```diff
git commit -m "refactor(frontend): organize component structure and enforce US English

- Group components into domain folders (assistant, auth, chat, digest, layout, monitor)
- Standardize all copy, scheduler, and landing text to US English (en-US)
- Add rules for en-US standards and the quick commit trigger"
```

# Tests are protected requirements

- Do not modify, delete, rename, skip, disable, or weaken existing tests, fixtures, assertions, snapshots, or test configuration without explicit user approval for the specific change.
- A failing test is evidence to investigate, not permission to change the expected behavior.
- Fix production code to satisfy established requirements and tests.
- If a test appears incorrect, explain the conflict and propose the exact test change. Wait for approval before applying it.
- Do not change fixtures merely to make the implementation pass.
- Adding new tests is allowed, but must not replace or weaken existing coverage.
- Before completing work, inspect the diff and report any changes to existing tests or test configuration.

# Behavioral testing

Use the `meaningful-testing` skill when writing or rewriting tests.

- Derive expected behavior from requirements and public contracts, independently of the implementation.
- Test observable outcomes through public interfaces.
- Do not copy production logic into expected values.
- Explain which plausible incorrect behavior each test would catch.
- If the requirement is unclear, surface that ambiguity instead of treating current behavior as correct.


# Test organization

- All new and existing project tests MUST live inside the repository-root `tests/` folder.
- Place app-specific tests in `tests/<app>/test_<behavior>.py` (for example, `tests/accounts/test_login.py`).
- Keep shared fixtures and test-only helpers inside `tests/`; use `tests/helpers.py` for shared setup utilities.
- Do not create test files or test-only helpers alongside application code or elsewhere outside `tests/`.
- When moving or renaming tests, update imports and test commands so Django can still discover them with `python manage.py test`.
- Before completing changes that add or move tests, verify that every affected test file and test-only helper is under `tests/`.
