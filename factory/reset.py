"""Manual queue reset (workflow 'Reset Queue').
--flush : jo clips abhi tak kisi platform par post nahi hui unhe queue + Releases se hata do (purani look wali clips)
--clear-all : poori queue saaf (schedule, Releases ke saare clips, posted record)
--redo  : saari videos ko "nayi" mark karo aur plans mita do, taake Drive me jo videos abhi maujood hain wo naye code se dobara process hon
"""
import sys, os, json, glob, subprocess
from factory import schedule


def gh(*a):
    r = subprocess.run(["gh", *a], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-200:])
    return r.stdout


def main(flush, redo, clear_all=False):
    if clear_all:
        try:
            for n in gh("release", "view", "queue", "--json", "assets", "-q", ".assets[].name").split():
                gh("release", "delete-asset", "queue", n, "-y")
        except Exception as ex:
            print("asset clear skip:", str(ex)[:100])
        schedule.save([])
        with open("state/posted.json", "w") as f:
            f.write("{}")
        print("CLEAR ALL: poori queue (schedule + Releases clips + posted record) saaf")
    if flush:
        items = schedule.load()
        posted = json.load(open("state/posted.json")) if os.path.exists("state/posted.json") else {}
        keep = [i for i in items if posted.get(i["file"], {}).get("done")]
        drop = [i for i in items if not posted.get(i["file"], {}).get("done")]
        keep_files = {i["file"] for i in keep}
        for f in sorted({i["file"] for i in drop} - keep_files):
            try:
                gh("release", "delete-asset", "queue", f, "-y")
            except Exception as ex:
                print("asset delete skip:", f, str(ex)[:80])
        schedule.save(keep)
        print(f"FLUSH: {len(drop)} unposted clips hata di, {len(keep)} (jo kisi platform par ja chuki thin) rakhi")
    if redo:
        st = json.load(open("state/processed.json"))
        n = len(st.get("videos", {}))
        st["videos"], st["fails"], st["daily"] = {}, {}, {}
        with open("state/processed.json", "w") as f:
            json.dump(st, f, indent=1)
        for p in glob.glob("state/plans/*.json"):
            os.remove(p)
        print(f"REDO: {n} videos dobara process hongi (jo Drive me maujood hain)")
    if not flush and not redo and not clear_all:
        print("Kuch nahi kiya: flush_unposted ya redo_videos me se kam az kam ek tick karo.")


if __name__ == "__main__":
    main("--flush" in sys.argv, "--redo" in sys.argv, "--clear-all" in sys.argv)
