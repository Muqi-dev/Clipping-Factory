import json, os, datetime
from zoneinfo import ZoneInfo

PATH = "state/schedule.json"
FMT = "%Y-%m-%dT%H:%MZ"


def load():
    return json.load(open(PATH)) if os.path.exists(PATH) else []


def save(items):
    tmp = PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(items, f, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o))
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, PATH)


def prune(items, days=3):
    cut = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime(FMT)
    return [i for i in items if i["due"] >= cut]


def assign(cfg, items, count=1, now=None):
    """Agle khaali US-time slots (cfg['post_hours'], cfg['timezone']) UTC string me."""
    tz = ZoneInfo(cfg["timezone"])
    now = now or datetime.datetime.now(datetime.timezone.utc)
    taken = {i["due"] for i in items}
    out, day = [], now.astimezone(tz).date()
    while len(out) < count:
        for hhmm in cfg["post_hours"]:
            h, m = map(int, hhmm.split(":"))
            dt = datetime.datetime(day.year, day.month, day.day, h, m, tzinfo=tz).astimezone(datetime.timezone.utc)
            iso = dt.strftime(FMT)
            if dt > now + datetime.timedelta(minutes=30) and iso not in taken:
                out.append(iso)
                taken.add(iso)
                if len(out) == count:
                    break
        day += datetime.timedelta(days=1)
    return out
