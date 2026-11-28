---
description: Weekly token and efficiency report for this Claude Code setup, with setup changes marked; A/B experiment comparison
argument-hint: "[--weeks N] | --mark \"what changed\" | --experiment NAME"
---
Run `python3 -I "${CLAUDE_PLUGIN_ROOT}/skills/sculpt/scripts/usage.py" $ARGUMENTS` and show the table.

If it was a `--mark`, just confirm.

If it was `--experiment NAME`: below the table, say in at most five lines which arm looks better on tokens per prompt, interrupts, corrections and rating, and whether the gap is large enough to trust given the session counts. If the experiment has its own funnel (`sidequest stats` for sidequest), run it too and add one line on the keep rate and kept-and-done. Recommend keep, drop or keep measuring.

Otherwise add at most five lines below the table:
- the trend in **tokens per prompt** and **total tokens** since the most recent setup change (the "Setup changes" column), naming the weeks you compare;
- which column moved most (subagent %, Fable %, avg main context, calls over 300k, advisor-on %, external runs), and the likely cause;
- one concrete next step if efficiency got worse; nothing if it got better.
Say plainly when a week is still in progress or the sample is too small to judge.
