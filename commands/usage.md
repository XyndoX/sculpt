---
description: Weekly token and efficiency report for this Claude Code setup, with setup changes marked
argument-hint: "[--weeks N] | --mark \"what changed\""
---
Run `python3 -I "${CLAUDE_PLUGIN_ROOT}/skills/sculpt/scripts/usage.py" $ARGUMENTS` and show the table.

If it was a `--mark`, just confirm. Otherwise add at most five lines below the table:
- the trend in **tokens per prompt** and **total tokens** since the most recent setup change (the "Setup changes" column), naming the weeks you compare;
- which column moved most (subagent %, Fable %, avg main context, calls over 300k, advisor-on %), and the likely cause;
- one concrete next step if efficiency got worse; nothing if it got better.
Say plainly when a week is still in progress or the sample is too small to judge.
