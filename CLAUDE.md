# Working on this repository

How to run the tests: [README, Contributing](README.md#contributing).

- Lint with `uv run --project plugins/story-shorts ruff check .`: it finds faults (syntax, unused or repeated names, bad escapes) and `cv2` file calls, which fail on some Windows paths.
- Open text with `encoding="utf-8"`: the system's own encoding differs between machines, and a test fails without it.
- Check line endings with `git ls-files --eol`, never by grepping for a CR: grep in Git Bash reports none, or every line.
- Tests are in `tests/` at the root, source in `plugins/story-shorts/`: from inside that folder write `../../tests/`, as `git diff -- tests/` there is empty without a word.
- Never `git stash` while several worktrees are in use: they share one stash.
- Write a script that holds backslashes with the editor's file tool and run the file: a heredoc in an agent's Git Bash can halve them.
- Run tests or ruff as their own command before a commit, or with `set -o pipefail`: a pipe to `tail` hides the failure.
- Never start Python with nothing to run (`python -` with an empty heredoc): on Windows it loops at full processor load until it is killed.
