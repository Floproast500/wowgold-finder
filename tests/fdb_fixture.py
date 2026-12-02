"""A tiny stand-in for forever-db's forever.json.gz (same table shapes as the real file)."""
import gzip
import json

# uiMap ids: 1429 Elwynn Forest (3470 x 2314 yards), 1436 Westfall, 1418 Badlands
DATA = {
    "abord": {"2": {"c": 0}},
    "item": {
        "2770": ["Copper Ore", 1, None, 10, 7, 7, 0, 1, None],
        "2771": ["Tin Ore", 1, None, 15, 7, 7, 0, 1, None],
        "2775": ["Silver Ore", 2, None, 20, 7, 7, 0, 1, None],
        "2772": ["Iron Ore", 1, None, 25, 7, 7, 0, 1, None],
        "2447": ["Peacebloom", 1, None, 5, 7, 9, 0, 1, None],
        "2318": ["Light Leather", 1, None, 10, 7, 6, 0, 1, None],
        "900001": ["Felbloom Sprig", 2, 10, 20, 7, 9, 0, 1, None],
        "900002": [None, None, None, None, 4, 4, 1, 1, None],
    },
    # the same key names appear nested elsewhere in the real file: must not be picked up
    "meta": {"build": "2026-12-01", "counts": {"spz": 3, "item": 2, "oskill": 1}},
    "npc": {"1000": ["Young Wolf", None, 5, 6, 0], "1001": ["Coyote", None, 12, 13, 0],
            "5": ["Not Skinnable", None, 9, 9, 0]},
    "obj": {"1731": ["Copper Vein"], "1732": ["Tin Vein"], "1733": ["Silver Vein"], "1735": ["Iron Deposit"],
            "1618": ["Peacebloom"], "35253": ["Mining Node Point Check"]},
    "oskill": {"1731": ["Mining", 1], "1732": ["Mining", 65], "1733": ["Mining", 75], "1735": ["Mining", 125],
               "1618": ["Herbalism", 1], "35253": ["Mining", 1]},
    "skin": {"2318": [[1000, 5000], [1001, 4000]]},
    "spz": {
        "c1000": {"1429": [400, 400, 420, 410, 440, 430]},
        "c1001": {"1436": [300, 300, 310, 320]},
        "c5": {"1429": [1, 1]},
        "o1731": {"1429": [100, 100, 120, 110, 140, 130, 600, 600, 620, 610], "1436": [500, 500]},
        "o1732": {"1436": [200, 200, 220, 210, 240, 230, 700, 700]},
        "o1733": {"1436": [800, 800]},
        "o1735": {"1418": [300, 300, 320, 310, 340, 330, 360, 350, 380, 370]},
        "o1618": {"1429": [500, 500, 520, 510]},
    },
    "umap": {"1415": ["Eastern Kingdoms", 947, 2, 0], "1418": ["Badlands", 1415, 3, 2],
             "1429": ["Elwynn Forest", 1415, 3, 2], "1436": ["Westfall", 1415, 3, 2]},
    "zbord": {
        "12": {"c": 0, "ui": 1429, "m": [[0, 0, 1000, 0, 1000, 1000, 0, 1000]],
               "w": [[0, 0, 0, -3470, -2314, -3470, -2314, 0]]},
        "40": {"c": 0, "ui": 1436, "m": [[0, 0, 1000, 0, 1000, 1000, 0, 1000]],
               "w": [[0, 0, 0, -3500, -2333, -3500, -2333, 0]]},
        "3": {"c": 0, "ui": 1418, "m": [[0, 0, 1000, 0, 1000, 1000, 0, 1000]],
              "w": [[0, 0, 0, -2489, -1660, -2489, -1660, 0]]},
        "99": {"c": 0},
    },
}


def raw():
    return json.dumps(DATA, separators=(",", ":"), sort_keys=True).encode()


def gz():
    return gzip.compress(raw())
