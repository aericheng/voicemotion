# Git hooks for MakeNTU 2026

Repository-local git hooks. Enable once per clone:

```sh
git config core.hooksPath .githooks
```

That setting lives in `.git/config` (per-clone, not committed), so every
fresh clone has to run the command once.

## Convention: no AI attribution in commit messages

This repository's commit history should reflect human decisions only.
Commits whose message carries an AI co-authorship trailer — or the
"Generated with [Claude Code]" / robot-emoji auto-generation footers that
some tools add by default — must not land on any branch.

Reason: `git blame` and `git log` are decision-record tools. If every
second trailer is "Co-Authored-By: Claude", the signal is lost. When an
AI tool helps draft a commit, the human who runs `git commit` owns the
change and takes the attribution.

## Hooks

### `commit-msg` — block AI co-author trailers

Rejects commits whose message contains any of:

- `Co-Authored-By:` lines pointing at Claude / Anthropic / Codex /
  Copilot / ChatGPT / Gemini / OpenAI
- `Generated with [Claude Code]` markers at line start
- `🤖 Generated with …` headers at line start

The vendor-name match uses POSIX-portable non-alnum boundaries (not the
non-standard `\b`) so names like "claudelab.com" don't false-positive.

Emergency bypass — rare, think first:

```sh
git commit --no-verify -m "..."
```

Legitimate uses: upstream-attributed merges, cherry-picks that preserve
an intentional third-party trailer.

## Self-test after enabling

```sh
# Should exit 0 (clean message)
printf 'subject only\n' > /tmp/.commit-msg-ok
.githooks/commit-msg /tmp/.commit-msg-ok && echo PASS
rm /tmp/.commit-msg-ok

# Should exit 1 (AI trailer rejected)
printf 'subject\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n' > /tmp/.commit-msg-bad
.githooks/commit-msg /tmp/.commit-msg-bad && echo FAIL || echo PASS
rm /tmp/.commit-msg-bad

# Should exit 0 (substring in contributor name, not a real AI trailer)
printf 'subject\n\nCo-Authored-By: Human Dev <human@claudelab.com>\n' > /tmp/.commit-msg-edge
.githooks/commit-msg /tmp/.commit-msg-edge && echo PASS || echo FAIL
rm /tmp/.commit-msg-edge
```
