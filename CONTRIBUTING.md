# Contributing to bloodtrail

Follow these standards for code, docs, and commits in this repository.

## Code and comments

Keep code self-explanatory through names, types, and tests instead of prose.

- Delete narration comments, section banners, commented-out code, and workaround excuses.
- Keep comments only for license headers, public API contracts, or non-obvious behavior forced by an external log format, Blood, or the operating system.
- When code in this repository feels surprising enough to need a comment, rename, extract, or type it instead.
- Do not add lint suppressions that hide correctness or safety checks.

## Agent instructions and rules

Encode every enforceable constraint in Blood types, capability layers, unit tests, `.gitignore`, or CI before writing prose.

- Delete any doc or rule that restates source layout, flags, `.gitignore` entries, or CI checks.
- Keep `AGENTS.md` limited to short guardrails that the compiler and CI cannot enforce on their own.

## Documentation and commit messages

Write docs and commit messages so a tired engineer understands them on the first read.

- Use short, active sentences in present tense with one idea per sentence.
- Write sentence-case headings, straight quotes, serial commas, and tab-indented code snippets.
- Avoid em dashes, en dashes, slashes in prose, mid-sentence colons, vague hedging, and filler vocabulary.
- Spell out abbreviations and arrows in prose, and write real symbol, file, and command names.
- Verify every number, benchmark claim, and command at the commit that lands it.

## Pre-push check

After editing the viewer in `docs`, run `python3 tools/embed_viewer.py` and include the updated `viewer_assets.blood` in your change.

Turn on the pre-push hook once per clone.

	git config core.hooksPath .githooks

The hook and CI both run `tools/check.sh`. It needs `jq`. Along with the Blood checks, it runs [Bandage](https://github.com/anveld-dev/bandage) to find dead code, repeated code, and overly complex functions. Bandage fails only on problems your change adds. The first run downloads and builds Bandage.

Before you push a feature or doc change, also run a fresh review against `git diff main` to remove unnecessary comments and prune duplicate prose.
