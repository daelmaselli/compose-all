# Agent instructions

- Preserve existing behavior unless changes are justified and approved.
- Keep changes focused and verify the affected cases.
- Do not publish local configuration, secrets, or unnecessary personal references.
- Use Conventional Commits for commit messages; follow CONTRIBUTING.md for their impact on SemVer versions.
- Do not create commits, tags, releases, or publish without explicit authorization from the project owner.

## Code and output conventions

- Keep the distributable command in the single `compose-all` Python file and use only the Python standard library. The sample configuration is TOML stored with a `.conf` suffix.
- Format configured service lists as multiline arrays so stack order remains easy to scan and edit.
- Write user-facing command output, help and maintained documentation in English.
- Prefer readable code over compact code: use spaces around operators and after delimiters, and blank lines between setup, validation, loops and separate operations.
- Keep control-flow blocks in the usual Python style with the opening statement and its indented body together. Break long functions into clearly separated logical sections.
- Add a short docstring to each function. Comment non-obvious constraints, workarounds and edge cases near the code they explain; avoid comments that only restate the code.
- Keep update phase output paired: each phase has a clear start and completion marker. Group per-stack details under `[stack-name]` and keep the final change report consistent in normal and quiet modes.
