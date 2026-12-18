# Contributing

Propose focused changes, document their effects on behavior, and verify the affected cases. Do not include real configuration files or secrets.

## Code style

The distributed command is a single Python file and should remain dependency-free beyond the Python standard library. The sample configuration is TOML, even though its filename ends in `.conf`.

Write readable Python in English. Use conventional indentation, spaces around operators and after delimiters, and blank lines to separate setup, validation, loops and distinct operations. Keep long functions divided into logical sections. Give each function a concise docstring and add comments where constraints, workarounds, edge cases or non-obvious decisions need explanation.

Keep terminal output and help text in English. Update output should mark phase boundaries clearly, group stack details consistently, and retain the same final change-report structure in normal and quiet modes. Document user-visible option and configuration changes in the README and update the project handoff when it carries stale implementation context.

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/), for example `fix: correct the path`, `feat: add an option`, or `docs: clarify installation`. Mark breaking changes with `!` after the type or with a `BREAKING CHANGE:` footer.

After the first stable release, `fix` normally indicates a patch increment and `feat` a minor increment; a breaking change requires a major increment. Other types do not by themselves require an increment. Commits guide the choice, but actual compatibility and all changes included in the release must be assessed. See the README for the release procedure.
