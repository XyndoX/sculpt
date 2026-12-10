#!/usr/bin/env python3
"""Weekly token and efficiency monitor for Claude Code. Stdlib only, read-only on transcripts.

  usage.py                 print the weekly table (and update the history file)
  usage.py --quiet         only update the history file (used by the SessionStart hook)
  usage.py --mark "text"   record a setup change today, shown next to its week
  usage.py --rate 4 ["note"]  rate the current session 1-5 (uses CLAUDE_CODE_SESSION_ID)
  usage.py --experiment NAME [--min-prompts N] [--no-workers] [--by-project]
                           compare the arms of an A/B experiment logged in experiments.tsv

History: ~/.claude/sculpt/usage-history.json keeps every week ever seen, so numbers survive
transcript cleanup. Markers: ~/.claude/sculpt/markers.tsv (date<TAB>change).
"""
import argparse, collections, datetime as dt, glob, json, os, re, sys

CFG = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
OUT = os.path.join(CFG, "sculpt")
HIST = os.path.join(OUT, "usage-history.json")
MARK = os.path.join(OUT, "markers.tsv")
EXT = os.path.join(OUT, "external.tsv")  # one line per ext-worker run: time, lane, name, repo, secs, rc, report bytes
FAMILIES = ("fable", "opus", "sonnet", "haiku")


def family(model):
    return next((f for f in FAMILIES if f in (model or "")), "other")


def human_prompt(d):
    if d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
        return False
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return False
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    return isinstance(c, str) and bool(c.strip()) and not c.lstrip().startswith("<")


def advisor_tokens(u):
    # shortcut: the advisor's own tokens are not split out in transcripts yet; count any usage key naming it
    n = 0
    for k, v in u.items():
        if "advisor" in k:
            if isinstance(v, (int, float)): n += v
            elif isinstance(v, dict): n += sum(x for x in v.values() if isinstance(x, (int, float)))
    return n


def scan():
    weeks = collections.defaultdict(collections.Counter)
    sessions = collections.defaultdict(set)
    seen = set()
    for f in glob.glob(os.path.join(CFG, "projects", "**", "*.jsonl"), recursive=True):
        sub = "/subagents/" in f
        try:
            lines = open(f, errors="ignore").readlines()
        except OSError:
            continue
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            ts = d.get("timestamp")
            if not ts:
                continue
            wk = dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).strftime("%G-W%V")
            w = weeks[wk]
            if human_prompt(d) and not sub:
                w["prompts"] += 1
                continue
            if d.get("type") != "assistant":
                continue
            m = d.get("message") or {}
            u = m.get("usage") or {}
            key = m.get("id") or (d.get("requestId"), d.get("uuid"))  # resumed/forked transcripts copy old messages
            if not u or key in seen:
                continue
            seen.add(key)
            ctx = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
            tot = ctx + u.get("output_tokens", 0)
            if not tot:
                continue
            w["calls"] += 1
            w["tokens"] += tot
            w["output"] += u.get("output_tokens", 0)
            w["cache_read"] += u.get("cache_read_input_tokens", 0)
            w["tok_" + family(m.get("model"))] += tot
            w["advisor_tokens"] += advisor_tokens(u)
            w["advisor_calls"] += bool(d.get("advisorModel"))
            if sub:
                w["sub_tokens"] += tot
            else:
                w["main_calls"] += 1
                w["main_ctx"] += ctx
                w["big_ctx_calls"] += ctx > 300_000
            if d.get("sessionId"):
                sessions[wk].add(d["sessionId"])
    for wk, s in sessions.items():
        weeks[wk]["sessions"] = len(s)
    return {k: dict(v) for k, v in weeks.items()}


def merge(history, fresh):
    """Keep the fuller record per week: transcripts get cleaned up, history must not shrink."""
    out = dict(history)
    for wk, row in fresh.items():
        if row.get("calls", 0) >= out.get(wk, {}).get("calls", 0):
            out[wk] = row
    return out


assert merge({"W1": {"calls": 9}}, {"W1": {"calls": 3}, "W2": {"calls": 1}}) == {"W1": {"calls": 9}, "W2": {"calls": 1}}
assert human_prompt({"type": "user", "message": {"content": "fix the build"}})
assert not human_prompt({"type": "user", "message": {"content": "<command-name>/model</command-name>"}})


def fmt(n):
    return f"{n/1e9:.2f}B" if n >= 1e9 else f"{n/1e6:.0f}M" if n >= 1e6 else f"{n/1e3:.0f}k"


def ext_runs(path=EXT):
    """Week -> {lane: runs} from the ext-worker log (work done outside the Claude quota)."""
    out = {}
    if not os.path.exists(path):
        return out
    for line in open(path):
        f = line.rstrip("\n").split("\t")
        if len(f) < 2 or len(f[0]) < 10:
            continue
        wk = dt.date.fromisoformat(f[0][:10]).strftime("%G-W%V")
        out.setdefault(wk, {}).setdefault(f[1], 0)
        out[wk][f[1]] += 1
    return out


_t = os.path.join(OUT, ".ext-selftest.tsv") if os.path.isdir(OUT) else None
if _t:
    open(_t, "w").write("2026-11-23T12:00:00\tgemini\ta\n2026-11-24T08:00:00\tgemini\tb\n2026-11-16T09:00:00\tcodex\tc\nbad\n")
    assert ext_runs(_t) == {"2026-W48": {"gemini": 2}, "2026-W47": {"codex": 1}}
    os.remove(_t)


def table(hist, markers, last):
    ext = ext_runs()
    rows = sorted(hist.items())[-last:]
    print("| Week | Sessions | Prompts | Calls | Tokens | Tokens/prompt | Subagent % | Fable % | Avg main ctx | Calls >300k | Advisor on % | Advisor tok | External runs | Setup changes |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for wk, r in rows:
        if not r.get("calls"):
            continue
        t = r.get("tokens", 0) or 1
        p = r.get("prompts", 0)
        mc = r.get("main_calls", 0) or 1
        ch = "; ".join(c for d, c in markers if dt.date.fromisoformat(d).strftime("%G-W%V") == wk)
        er = ", ".join(f"{k} {v}" for k, v in sorted(ext.get(wk, {}).items())) or "-"
        print(f"| {wk} | {r.get('sessions',0)} | {p} | {r.get('calls',0):,} | {fmt(r.get('tokens',0))} | "
              f"{fmt(r.get('tokens',0)/p) if p else '-'} | {100*r.get('sub_tokens',0)/t:.0f}% | {100*r.get('tok_fable',0)/t:.0f}% | "
              f"{fmt(r.get('main_ctx',0)/mc)} | {r.get('big_ctx_calls',0)} | {100*r.get('advisor_calls',0)/max(1,r.get('calls',0)):.0f}% | "
              f"{fmt(r.get('advisor_tokens',0)) if r.get('advisor_tokens') else '-'} | {er} | {ch} |")


EXP = os.path.join(OUT, "experiments.tsv")  # date, session id, experiment, arm, cwd (written by plugins at SessionStart)
RATE = os.path.join(OUT, "ratings.tsv")     # date, session id, score 1-5, note (/sculpt:rate)
CORRECTION = re.compile(r"^\s*(nein\b|no\b|nope|falsch|wrong|stop\b|stopp|halt\b|nicht so|das ist nicht|that's not|thats not|undo|revert|zurück|rückgängig|doch nicht|again\b|nochmal)", re.I)


def session_metrics(sid):
    """Tokens, prompts, interrupts and corrections of one session incl. its subagents (deduped by message id)."""
    files = glob.glob(os.path.join(CFG, "projects", "*", sid + ".jsonl")) + \
        glob.glob(os.path.join(CFG, "projects", "*", sid, "**", "*.jsonl"), recursive=True)
    m, seen = collections.Counter(), set()
    for f in files:
        sub = "/subagents/" in f
        for line in open(f, errors="ignore"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "user" and not sub:
                c = (d.get("message") or {}).get("content")
                text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if isinstance(b, dict)) if isinstance(c, list) else ""
                if "[Request interrupted" in text:
                    m["interrupts"] += 1
                elif human_prompt(d):
                    m["prompts"] += 1
                    m["corrections"] += bool(CORRECTION.match(text))
                continue
            if d.get("type") != "assistant":
                continue
            msg = d.get("message") or {}
            u = msg.get("usage") or {}
            key = msg.get("id") or (d.get("requestId"), d.get("uuid"))
            if not u or key in seen:
                continue
            seen.add(key)
            tot = sum(u.get(k, 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
            m["tokens"] += tot
            m["calls"] += 1
    return m


assert CORRECTION.match("Nein, anders") and CORRECTION.match("stop") and not CORRECTION.match("note this")


def median(xs):
    xs = sorted(xs)
    if not xs:
        return 0
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


assert median([3, 1, 2]) == 2 and median([1, 2, 3, 4]) == 2.5 and median([]) == 0


# Sessions that are not a person working: worktree workers, temp dirs, apps that run Claude Code themselves (Smithy).
WORKER = re.compile(r"/\.inception/wt/|^/private/tmp/|^/tmp/|/Library/Application Support/")


def project_of(cwd):
    m = re.search(r"/Projects/([^/]+)", cwd) or re.search(r"Application Support/([^/]+)", cwd) or re.search(r" Local/[^/]+/([^/]+)", cwd)
    return m.group(1) if m else (os.path.basename(cwd.rstrip("/")) or "?")


assert WORKER.search("/U/c/Library/Application Support/@smithy/x") and not WORKER.search("/U/c/Projects/x") and project_of("/U/P Local/Projects/Smithy/a") == "Smithy"


def arms(experiment):
    """session id -> (arm, cwd)"""
    out = {}
    if os.path.exists(EXP):
        for line in open(EXP):
            f = line.rstrip("\n").split("\t")
            if len(f) >= 4 and f[2] == experiment:
                out[f[1]] = (f[3], f[4] if len(f) > 4 else "")
    return out


def experiment_report(experiment, min_prompts=1, no_workers=False, by_project=False):
    sessions = arms(experiment)
    if not sessions:
        print(f"No sessions logged for experiment '{experiment}' yet ({EXP}).")
        return
    ratings = {}
    if os.path.exists(RATE):
        for line in open(RATE):
            f = line.rstrip("\n").split("\t")
            if len(f) >= 3 and f[2].isdigit():
                ratings[f[1]] = int(f[2])
    per, proj = collections.defaultdict(list), collections.defaultdict(collections.Counter)
    skipped = 0
    for sid, (arm, cwd) in sessions.items():
        if no_workers and WORKER.search(cwd):
            skipped += 1
            continue
        mt = session_metrics(sid)
        if mt["prompts"] >= max(1, min_prompts):  # skip sessions that never got a real prompt (e.g. headless one-offs)
            per[arm].append((sid, mt))
            proj[project_of(cwd)][arm] += 1
    print(f"Experiment '{experiment}': sessions with at least {max(1, min_prompts)} prompt(s)"
          + (f", {skipped} worker/app sessions left out" if no_workers else "") + ", per arm (medians; rates per prompt)\n")
    print("| Arm | Sessions | Tokens/session | Tokens/prompt | Prompts/session | Interrupts/prompt | Corrections/prompt | Rating (n) |")
    print("|---|---|---|---|---|---|---|---|")
    for arm in sorted(per):
        rows = per[arm]
        tps = [mt["tokens"] / mt["prompts"] for _, mt in rows]
        rs = [ratings[s] for s, _ in rows if s in ratings]
        ip = sum(mt["interrupts"] for _, mt in rows) / max(1, sum(mt["prompts"] for _, mt in rows))
        cp = sum(mt["corrections"] for _, mt in rows) / max(1, sum(mt["prompts"] for _, mt in rows))
        rtxt = f"{sum(rs) / len(rs):.1f} ({len(rs)})" if rs else "-"
        print(f"| {arm} | {len(rows)} | {fmt(median([mt['tokens'] for _, mt in rows]))} | {fmt(median(tps))} | "
              f"{median([mt['prompts'] for _, mt in rows]):.0f} | {ip:.2f} | {cp:.2f} | {rtxt} |")
    if by_project:
        print("\n| Project | " + " | ".join(sorted(per)) + " |\n|---|" + "---|" * len(per))
        for p, c in sorted(proj.items(), key=lambda x: -sum(x[1].values())):
            print(f"| {p} | " + " | ".join(str(c[a]) for a in sorted(per)) + " |")
    small = [a for a in per if len(per[a]) < 15]
    print("\nCorrections = your prompts starting with nein/no/falsch/stop/undo/nochmal and the like; interrupts = Esc mid-turn. "
          "Lower is better for both; a higher rating is better.")
    if small or len(per) < 2:
        print(f"Too few sessions to judge yet ({', '.join(f'{a}: {len(per[a])}' for a in sorted(per))}); aim for 15+ per arm. "
              "Sessions differ a lot by task, so trust only large, consistent gaps.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--weeks", type=int, default=8)
    ap.add_argument("--mark")
    ap.add_argument("--rate", nargs="+")
    ap.add_argument("--experiment")
    ap.add_argument("--min-prompts", type=int, default=1)
    ap.add_argument("--no-workers", action="store_true", help="leave out worktree workers, temp dirs and app-run sessions")
    ap.add_argument("--by-project", action="store_true")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    if a.rate:
        sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        if not sid or not a.rate[0].isdigit() or not 1 <= int(a.rate[0]) <= 5:
            sys.exit("usage: --rate 1-5 [note], from inside a Claude Code session")
        with open(RATE, "a") as fh:
            fh.write(f"{dt.date.today().isoformat()}\t{sid}\t{a.rate[0]}\t{' '.join(a.rate[1:])}\n")
        print(f"rated this session {a.rate[0]}/5")
        return
    if a.experiment:
        experiment_report(a.experiment, a.min_prompts, a.no_workers, a.by_project)
        return
    if a.mark:
        with open(MARK, "a") as fh:
            fh.write(f"{dt.date.today().isoformat()}\t{a.mark}\n")
        print("marked:", a.mark)
        return
    hist = json.load(open(HIST)) if os.path.exists(HIST) else {}
    hist = merge(hist, scan())
    json.dump(hist, open(HIST, "w"), indent=1, sort_keys=True)
    if a.quiet:
        return
    markers = [l.rstrip("\n").split("\t", 1) for l in open(MARK)] if os.path.exists(MARK) else []
    table(hist, [m for m in markers if len(m) == 2], a.weeks)
    print("\nTokens = input + cache writes + cache reads + output, every API call incl. subagents. "
          "Cache reads are cheap on rate limits but dominate the count; compare weeks, not absolutes.")


if __name__ == "__main__":
    main()
