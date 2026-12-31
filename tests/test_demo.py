"""The public demo in docs/ must match the real dashboard and the recorded evidence."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import build_demo  # noqa: E402


def test_demo_is_up_to_date():
    for name, text in build_demo.build().items():
        assert (build_demo.OUT / name).read_text(encoding="utf-8") == text, f"{name} is old. Run: python tools/build_demo.py"


def test_demo_numbers_match_the_report():
    d = build_demo.recorded()
    assert len(d["events"]) == 209 and len(d["alerts"]) == 8 and len(d["checks"]) == 207
    assert d["map"]["total"] == 209 and d["map"]["left"] == {"usb": 201, "network": 1, "cloud": 1}
    assert sum(p["indexed"] for p in d["locations"]) == 410
