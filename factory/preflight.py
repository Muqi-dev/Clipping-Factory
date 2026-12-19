"""Dry-run preflight: show which Tier A campaigns are usable right now.

Usage: python -m factory.preflight [--telegram]
Posts nothing, clips nothing. Exit 0 if at least one campaign is usable,
2 if none is (so Actions shows the roster needs attention).
"""
import datetime
import json
import os
import sys

from factory import campaigns


def usable(c, today):
    if c.get("status") != "accepting":
        return f"status={c.get('status')}"
    if not c.get("joined"):
        return "not joined yet (Muqeet: join on Content Rewards, link accounts, set joined: true)"
    if c.get("end_date") and today > datetime.date.fromisoformat(str(c["end_date"])):
        return f"ended {c['end_date']}"
    budget = c.get("budget_remaining_usd")
    if budget is not None and float(budget) <= 0:
        return "budget exhausted"
    return None


def main():
    roster = campaigns.load_roster()
    today = datetime.datetime.now(datetime.timezone.utc).date()
    lines, ok_count = [], 0
    for c in roster["campaigns"]:
        why = usable(c, today)
        if why is None:
            ok_count += 1
            lines.append(f"USABLE  {c['creator']} ({c['id']}) allowed: {c.get('allowed_footage')}")
        else:
            lines.append(f"BLOCKED {c['creator']} ({c['id']}): {why}")
    pending = 0
    try:
        sched = json.load(open("state/schedule.json"))
        posted = json.load(open("state/posted.json")) if os.path.exists("state/posted.json") else {}
        pending = sum(1 for i in sched if not posted.get(i["file"], {}).get("done"))
    except Exception as ex:
        lines.append(f"queue check error: {ex}")
    lines.append(f"Queue: {pending} unposted clips (low threshold "
                 f"{roster.get('settings', {}).get('low_queue_threshold', 3)})")
    report = "\n".join(lines)
    print(report)
    if "--telegram" in sys.argv:
        from factory import publish
        if ok_count == 0 or pending < int(roster.get("settings", {}).get("low_queue_threshold", 3)):
            publish.send_text("NovaClip Tier A preflight:\n" + report)
    return 0 if ok_count else 2


if __name__ == "__main__":
    sys.exit(main())
