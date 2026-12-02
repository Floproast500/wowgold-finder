"""Your own gathering node spots (optional): data/node_spots.json, if you have one, replaces the
community spots for the node types it covers, zone by zone. Format:
    {"fetched_at": time, "items": [{"profession": "Mining", "item": gathered item id,
                                    "spots": [[continent, x north, y west, zone name], ...]}]}
Nothing here downloads anything; private/nodes.py (not part of the app) can write the file.
"""
import importlib.util
import json
import os
import traceback

from . import config, gathering

PRIVATE_HOOK = config.ROOT / "private" / "nodes.py"


def path():
    return config.DATA_DIR / "node_spots.json"


def stamp():
    try:
        return os.path.getmtime(path())
    except OSError:
        return None


def load():
    try:
        return json.loads(path().read_text())
    except (OSError, ValueError):
        return None


def node_for_item(geo):
    """Gathered item -> the node object it comes from (the base kind: lowest skill, not Ooze)."""
    best = {}
    by_name = {}
    for oid, node in geo["nodes"].items():
        by_name.setdefault(node["name"], oid)
    for name, oid in by_name.items():
        fam = gathering.family(name)
        if not fam or name.startswith("Ooze"):
            continue
        item = fam[0][0]
        node = geo["nodes"][oid]
        if item not in best or node["skill"] < geo["nodes"][best[item]]["skill"]:
            best[item] = oid
    return best


def overlay(geo, data, maps):
    """A copy of geo whose spawns use your spots for the (zone, profession) pairs they cover.
    maps: {uiMap: [continent, min x, min y, max x, max y]} (the route network's)."""
    if not data or not data.get("items"):
        return geo
    item_node = node_for_item(geo)
    by_name = geo.get("zone_by_name") or {}
    add = {}
    for it in data["items"]:
        oid = item_node.get(it.get("item"))
        if not oid:
            continue
        prof = geo["nodes"][oid]["profession"]
        for cont, x, y, zone in it.get("spots") or []:
            mid = by_name.get(zone)
            m = maps.get(str(mid)) if mid else None
            if not m or str(m[0]) != str(cont):
                continue
            _c, x0, y0, x1, y1 = m
            mx, my = (y1 - y) / (y1 - y0) * 1000, (x1 - x) / (x1 - x0) * 1000
            if 0 <= mx <= 1000 and 0 <= my <= 1000:
                add.setdefault((mid, prof), []).append((oid, round(mx), round(my)))
    if not add:
        return geo
    spawns = {mid: list(pts) for mid, pts in geo["spawns"].items()}
    for (mid, prof), pts in add.items():
        keep = [p for p in spawns.get(mid, []) if geo["nodes"].get(p[0], {}).get("profession") != prof]
        spawns[mid] = keep + pts
    return dict(geo, spawns=spawns, local_spots=sum(len(v) for v in add.values()))


def refresh_private(log=print):
    """Run private/nodes.py (yours only, never part of the app) when it's due: at most weekly."""
    if not PRIVATE_HOOK.exists() or os.environ.get("WOWGOLD_TESTING"):
        return False
    try:
        spec = importlib.util.spec_from_file_location("wowgold_private_nodes", PRIVATE_HOOK)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if mod.due(path()):
            mod.fetch(path(), log=lambda *_a: None)
            return True
    except Exception:  # noqa: BLE001 - optional
        traceback.print_exc()
    return False
