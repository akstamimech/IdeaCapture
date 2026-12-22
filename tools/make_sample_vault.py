"""Writes tests/samples/vault: a small made-up vault for the phone bridge tests and the phone's
self-test. No real notes. Run from the repo root: python tools/make_sample_vault.py"""
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from checkins import Commitment, DailyRecord, WeeklyRecord, iso_week, write_daily, write_weekly  # noqa: E402
from vault import dump_document, ensure_vault, load_thought, parse_document, save_thought, update_thought  # noqa: E402

TZ = timezone(timedelta(hours=1))
OUT = ROOT / "tests" / "samples" / "vault"


def at(y, m, d, hh=12, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=TZ)


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    ensure_vault(OUT)
    notes = [
        ("learn dutch", at(2026, 12, 1)),
        ("take dutch lessons twice a week", at(2026, 12, 15)),
        ("build a drone that follows me on runs", at(2026, 12, 10)),
        ("stop all side projects until spring", at(2026, 12, 16)),
        ("write a blog post about geometric control", at(2026, 12, 18)),
        ("run a geometric control spike", at(2026, 12, 19)),
    ]
    paths = [save_thought(OUT, text, now=when) for text, when in notes]
    spike = update_thought(load_thought(paths[5]), today=date(2026, 12, 19), status="started")
    personal = save_thought(OUT, "call mum about the trip", private=True, now=at(2026, 12, 21, 9))
    for p in paths + [personal]:  # no real machine names in a public repo
        meta, body = parse_document(p.read_text(encoding="utf-8"))
        meta["device"] = "sample"
        p.write_text(dump_document(meta, body), encoding="utf-8")
    write_daily(OUT, DailyRecord(date(2026, 12, 18), at(2026, 12, 18, 18, 5), None,
                                 Commitment("Outline the blog post", "Write five headings", None, date(2026, 12, 18)), []))
    write_weekly(OUT, WeeklyRecord(iso_week(date(2026, 12, 20)), date(2026, 12, 20), at(2026, 12, 20, 18, 5), None,
                                   "Mostly geometric control, some Dutch.",
                                   Commitment("Run the spike", "Run the geometric control spike for 30 minutes",
                                              spike.id, date(2026, 12, 20)), []))
    write_daily(OUT, DailyRecord(date(2026, 12, 21), at(2026, 12, 21, 18, 5), None,
                                 Commitment("Run the spike", "Run the geometric control spike for 30 minutes",
                                            spike.id, date(2026, 12, 21)), []))
    print(f"wrote {sum(1 for _ in OUT.rglob('*') if _.is_file())} files to {OUT}")


if __name__ == "__main__":
    main()
