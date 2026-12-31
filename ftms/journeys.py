"""Turns recorded events into the map, the replay and the route of one file. Works on plain rows, without a database."""


def _parts(path):
    """Comparable form of a path. Handles Windows and Linux paths on either system."""
    p = path.replace("\\", "/").rstrip("/")
    return p.lower() if "\\" in path or path[1:2] == ":" else p


def place_of(path, places):
    """The most specific monitored location that holds this path, or None."""
    if not path:
        return None
    p, best = _parts(path), None
    for pl in places:
        q = _parts(pl["path"])
        if (p == q or p.startswith(q + "/")) and (best is None or len(q) > len(_parts(best["path"]))):
            best = pl
    return best


def ends(ev, places):
    """Where an event starts and stops on the map: a location id, 'internet', 'elsewhere' or None."""
    def spot(path, zone):
        if not path:
            return None
        if zone == "internet" or path.startswith(("http:", "https:")):
            return "internet"
        pl = place_of(path, places)
        return pl["id"] if pl else "elsewhere"
    a, b = spot(ev["src"], ev["zone_src"]), spot(ev["dst"], ev["zone_dst"])
    if ev["type"] == "DOWNLOAD" and a is None:
        a = "internet"
    return a, b


MARK = {"MODIFY": "changed", "DELETE": "deleted", "CREATE": "added"}


def build_map(events, places, alerts_of, steps=60):
    """events: oldest first. alerts_of: event id -> ids of the alerts that still need a look.

    flows: how many files went from one place to another. marks: what happened inside one place.
    story: the same events as steps, with a run of similar ones counted as a single step.
    """
    flows, marks, story, left = {}, {}, [], {}
    for e in events:
        if e["type"] == "ACCESS":
            continue
        a, b = ends(e, places)
        alerts = alerts_of.get(e["id"], [])
        if e["direction"] == "outbound":
            left[e["zone_dst"]] = left.get(e["zone_dst"], 0) + 1
        if e["type"] not in MARK and a is not None and b is not None and a != b:
            f = flows.setdefault((a, b), {"from": a, "to": b, "count": 0, "alerts": []})
            f["count"] += 1
            f["alerts"] = sorted({*f["alerts"], *alerts})
        else:
            at = b if b is not None else a
            m = marks.setdefault(str(at), {"changed": 0, "deleted": 0, "added": 0, "inside": 0, "alerts": []})
            m[MARK.get(e["type"], "inside")] += 1
            m["alerts"] = sorted({*m["alerts"], *alerts})
        last = story[-1] if story else None
        same = last and all(last[k] == v for k, v in (("type", e["type"]), ("from", a), ("to", b), ("sensitive", e["sensitive"]),
                                                      ("authorized", e["authorized"]), ("integrity", e["integrity"])))
        if same and not e["sensitive"] and e["ts"] - last["last_ts"] < 60:
            last["count"] += 1
            last["last_ts"] = e["ts"]
            last["last_id"] = e["id"]
            last["alerts"] = sorted({*last["alerts"], *alerts})
        else:
            story.append({"from": a, "to": b, "count": 1, "last_ts": e["ts"], "last_id": e["id"], "alerts": list(alerts),
                          **{k: e[k] for k in ("id", "ts", "type", "name", "src", "dst", "sensitive", "authorized", "integrity")}})
    return {"flows": sorted(flows.values(), key=lambda f: (not f["alerts"], -f["count"])), "marks": marks, "left": left,
            "total": sum(1 for e in events if e["type"] != "ACCESS"), "story": story[-steps:]}


def journey(event, lookup, limit=40):
    """Every recorded event about this file and its copies, oldest first.

    lookup(paths) returns the events that start or end at any of these paths.
    """
    found, seen = {event["id"]: event}, set()
    new = {p for p in (event["src"], event["dst"]) if p}
    while new and len(found) < limit:
        seen |= new
        rows = lookup(sorted(new))
        new = set()
        for e in rows:
            if e["id"] not in found and len(found) < limit:
                found[e["id"]] = e
                new |= {p for p in (e["src"], e["dst"]) if p}
        new -= seen
    return sorted(found.values(), key=lambda e: (e["ts"], e["id"]))
