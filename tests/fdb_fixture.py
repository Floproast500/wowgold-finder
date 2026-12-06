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
        "900004": ["Golem Plating Belt", 2, 8, 12, 4, 3, 6, 1, None],   # the golem's own green
        "900005": ["Red Burlap Bandana", 1, None, 10, 12, 0, 0, 1, None],  # a quest item (class 12)
        "2835": ["Rough Stone", 1, None, 10, 7, 7, 0, 1, None],
        "249427": ["Pristine Leather", None, None, None, 7, 6, 0, 1, None],
    },
    # the same key names appear nested elsewhere in the real file: must not be picked up
    "meta": {"build": "2026-12-01", "hash": "0123456789abcdef", "counts": {"spz": 3, "item": 2, "oskill": 1}},
    "npc": {"1000": ["Young Wolf", None, 5, 6, 0], "1001": ["Coyote", None, 12, 13, 0],
            "5": ["Not Skinnable", None, 9, 9, 0],
            "2000": ["Defias Thug", None, 9, 10, 0], "2001": ["Harvest Golem", None, 10, 11, 0],
            "2002": ["Stormwind Guard", None, 10, 10, 0], "2003": ["Hogger", None, 11, 11, 1],
            "2004": ["Few Records", None, 10, 10, 0],
            "2006": ["Orgrimmar Grunt", None, 10, 10, 0], "2007": ["Pip Quickwit", "Innkeeper", 10, 10, 0],
            "2008": ["Brant Ironhand", "Mining Trainer", 30, 30, 0], "2009": ["Gorak", "Mining Trainer", 30, 30, 0]},
    # recorded kills (WoW Forever loot counts): {item: [times dropped, kills]}, money per kill
    "seen": {"c2000": {"2589": [12, 20], "900003": [1, 20], "5000": [1, 20]},
             "c2001": {"2589": [2, 30], "2770": [9, 30], "900004": [3, 30]},
             "c2002": {"2589": [5, 10]}, "c2003": {"2589": [10, 10]}, "c2004": {"2589": [3, 3]},
             "c2005": {},
             # containers opened in game: {item: [times found, openings]}
             "i900020": {"2835": [1, 3]},                          # 3 openings: too few, the 1.12 rates count
             "i900030": {"2589": [25, 25], "900004": [5, 25]}},    # 25 openings: the recordings count
    "gold": {"2000": [40, 10, 80, 20]},
    # 1.12 drop rates (chance x 10000): quest items come with no quest condition
    "drop": {"900005": [[2000, 8000]], "2589": [[2000, 6000]]},
    # world drops (items in loot tables many creatures share): {item: lowest creature level}
    "world": {"900003": 8},
    "nfac": {"2002": "A", "2001": "AH", "2006": "H", "2007": "AH", "2008": "A", "2009": "H"},
    # quests: [name, level, min level]; rewards [money, xp]; measured [seconds, runs]; givers
    "quest": {"3000": ["The Defias Brotherhood", 12, 9], "3001": ["Wolves Across the Border", 6, 4],
              "3002": ["For the Horde", 10, 8], "3003": ["Much Later", 30, 25], "3004": ["The Coastal Menace", 11, 10],
              "3005": ["Wild Fires", 60, 1],
              # who can take them (qx below): a neutral innkeeper gives them all
              "3006": ["Salve via Hunting", 10, 8], "3007": ["Call of Fire", 10, 8], "3008": ["Night Elf Errand", 10, 8],
              "3009": ["Second Step", 10, 8], "3010": ["Far Away First Step", 18, 15], "3011": ["After the Defias", 10, 8],
              "3012": ["Never Implemented", 10, 8], "3013": ["After the Unimplemented", 10, 8],
              "3014": ["Breadcrumb to the Defias", 10, 8]},
    # [money, xp, choice of items, items you always get]
    "qrw": {"3000": [600, 1200, [2589, 2592, 12584], [2770]], "3001": [50, 400], "3002": [100, 900], "3003": [5000, 3000], "3004": [0, 1000], "3005": [0, 33000],
            "3006": [0, 700], "3007": [0, 690], "3008": [0, 680], "3009": [0, 670], "3010": [0, 1500], "3011": [0, 660],
            "3012": [0, 650], "3013": [0, 640], "3014": [0, 630]},
    "qwk": {"3000": [900, 4]},
    # reward items recorded in game (item -> quests), who you hand quests in to, the quest text
    "rew": {"2318": [3000]},
    "qe": {"3000": ["c2002"], "3002": ["c2006"]},
    "qtext": {"3000": {"o": "Kill 15 Defias Thugs for $N the $C.$B$BThen   come back.", "d": "A long story."},
              "3001": {"d": "No objective here."}},
    # what containers hold: {item inside: [[container, chance x 10000], ...]} (0 = rate unknown)
    "idrop": {"2589": [[900020, 4000], [900030, 10000]], "2770": [[900020, 0]], "2835": [[900020, 10000]],
              "900004": [[900030, 300]]},
    # the game's area table: [.., .., .., .., faction group (2 Alliance, 4 Horde, 0 contested)]
    "area": {"12": ["Elwynn Forest", 0, 0, 0, 2], "40": ["Westfall", 0, 0, 0, 2], "3": ["Badlands", 0, 0, 0, 0]},
    # uiMap -> [ui, continent, area, .., world min x, min y, .., max x, max y]
    "umaa": {"1": [1429, 0, 12, 0, 0, 0, 0, -2314, -3470, 0, 0, 0],
             "2": [1436, 0, 40, 0, 0, 0, 0, -2333, -3500, 0, 0, 0],
             "3": [1418, 0, 3, 0, 0, 0, 0, -1660, -2489, 0, 0, 0]},
    # places creatures were seen that the spawn table lacks: one on a known spawn, one new
    "spm": {"c2004": {"1436": [801, 801, 700, 700]}},
    "qg": {"3000": ["c2007"], "3001": ["c2002"], "3002": ["c2006"], "3003": ["c2007"], "3004": ["o1618"], "3005": ["c2007"],
           "3006": ["c2007"], "3007": ["c2007"], "3008": ["c2007"], "3009": ["c2007"], "3010": ["c2007"], "3011": ["c2007"],
           "3012": ["c2007"], "3013": ["c2007"], "3014": ["c2007"]},
    # QuestieDB details: [races, classes, any-of earlier quests, all-of, shut out by, breadcrumb for, ...]
    "qx": {"3000": [0, None], "3001": [4294967373, None],
           "3006": [8589934770, None],          # Horde races + Forever's Horde bit
           "3007": [0, 64],                     # Shamans only
           "3008": [8, None],                   # Night Elves only
           "3009": [0, None, [3010]],           # after a quest you can't pick up before level 15
           "3011": [0, None, [3000], None, [3001]],  # after the Defias; not once you've done 3001
           "3013": [0, None, [3012]],           # after a quest Forever never had
           "3014": [0, None, None, None, None, 3000]},
    "nyi": {"q3012": 1, "i12584": 1},
    # spf: forever-db's travel and service tables (trainers, zone levels and mailboxes are read)
    "spf": {"Zones": {"1429": {"low": 1, "high": 10, "map": 0}, "1436": {"low": 10, "high": 20, "map": 0},
                      "1418": {"low": 35, "high": 45, "map": 0}},
            "ZoneCells": {}, "ProfessionTrainers": {"2008": 186, "2009": 186},
            # world yards: one in Elwynn, one at Westfall's far edge, one in Badlands
            # (at the map spots 865/864, 994/994 and 40/60 of the real-sized bounds in umaa below)
            "Mailboxes": {"1": {"id": 1, "map": 0, "x": -9940.09, "y": -1465.31},
                          "2": {"id": 2, "map": 0, "x": -11720.33, "y": -463.33},
                          "3": {"id": 3, "map": 0, "x": -5989.48, "y": -2179.11}}},
    # the game's holiday calendar: [name, ..., [hours], [packed start times]] (year 31 = every year)
    "hol": {"141": ["Feast of Winter Veil", 0, 0, 75, 3, 1, [432], [531872128]],
            "263": ["Darkmoon Faire", 0, 0, 1, 1, 1, [168], [419526912]],
            "1": [None, 0, 0, 0, 3, 0, [], [527546368]]},
    "ctype": {"2000": ["Humanoid"], "2001": ["Mechanical"], "1000": ["Beast", "Wolf"], "1001": ["Beast", "Wolf"]},
    "obj": {"1731": ["Copper Vein"], "1732": ["Tin Vein"], "1733": ["Silver Vein"], "1735": ["Iron Deposit"],
            "1618": ["Peacebloom"], "35253": ["Mining Node Point Check"]},
    "oskill": {"1731": ["Mining", 1], "1732": ["Mining", 65], "1733": ["Mining", 75], "1735": ["Mining", 125],
               "1618": ["Herbalism", 1], "35253": ["Mining", 1]},
    "skin": {"2318": [[1000, 5000], [1001, 4000]], "249427": [[1000, 300]]},  # Pristine Leather measured on wolves
    # node loot (chance x 10000; 0 = rate unknown): Copper Vein's stone and gems, and a quest item
    "odrop": {"2770": [[1731, 10000]], "2835": [[1731, 4500], [1732, 0]], "774": [[1731, 100]],
              "249391": [[1731, 0]], "5075": [[1731, 200]]},
    "spz": {
        "c1000": {"1429": [400, 400, 420, 410, 440, 430]},
        "c1001": {"1436": [300, 300, 310, 320]},
        "c5": {"1429": [1, 1]},
        "o1731": {"1429": [100, 100, 120, 110, 140, 130, 600, 600, 620, 610], "1436": [500, 500]},
        "o1732": {"1436": [200, 200, 220, 210, 240, 230, 700, 700]},
        "o1733": {"1436": [800, 800]},
        "o1735": {"1418": [300, 300, 320, 310, 340, 330, 360, 350, 380, 370]},
        "o1618": {"1429": [500, 500, 520, 510]},
        "c2000": {"1436": [400, 400, 410, 405, 420, 400, 430, 410, 415, 420, 405, 430]},
        "c2001": {"1436": [600, 600, 610, 605, 620, 600, 630, 610]},
        "c2002": {"1429": [300, 300, 310, 305, 320, 300, 330, 310]},
        "c2003": {"1436": [100, 100, 110, 105, 120, 100, 130, 110]},
        "c2004": {"1436": [800, 800, 810, 805, 820, 800, 830, 810]},
        "c2006": {"1436": [500, 500, 510, 505, 520, 500, 530, 510]},
        "c2007": {"1436": [550, 550]},
        "c2008": {"1429": [450, 650]},
        "c2009": {"1436": [900, 900]},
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

# ---- D2: quest objectives, fishing pools, travel ------------------------------------------
# quest objectives: counts (qcount), enders (qe), where players progressed (qsp); QuestieDB qx
# fields 8-10 list creature / object / item objectives, 16 exploration spots, 18 the item the
# giver hands you
DATA["qcount"] = {"3000": [["c", 2000, 10], ["i", 900005, 5]],     # 10 Defias Thugs, 5 bandanas
                  "3001": [["c", 1000, 6]],                         # 6 Young Wolves in Elwynn
                  "3002": [["i", 900006, 1]],                       # orders from a strongbox
                  "3006": [["i", 900007, 1]]}                       # a letter the giver hands you
DATA["qe"].update({"3001": ["c2002"], "3004": ["o1618"], "3006": ["c2007"], "3011": ["c2002"]})  # 3000, 3002: as above
DATA["qsp"] = {"3001": {"1429": [400, 410, 420, 420]}}
DATA["qx"]["3000"] = [0, None, None, None, None, None, None, [2000], None, [900005]]
DATA["qx"]["3006"] = [8589934770, None, None, None, None, None, None, None, None, None, None, None, None, None, None,
                      None, None, 900007]
DATA["qx"]["3011"] = [0, None, [3000], None, [3001], None, None, None, None, None, None, None, None, None, None,
                      {"1436": [700, 300]}]  # explore a spot in Westfall
DATA["item"].update({"900006": ["Defias Orders", 1, None, 10, 12, 0, 0, 1, None],
                     "900007": ["Sealed Letter", 1, None, 10, 12, 0, 0, 1, None],
                     "6358": ["Oily Blackmouth", 1, None, 15, 7, 8, 0, 1, None],
                     "3820": ["Stranglekelp", 1, None, 20, 7, 9, 0, 1, None],
                     "20708": ["Tightly Sealed Trunk", 1, None, 20, 15, 0, 0, 1, None],
                     "1018": ["Chows Blade of DOOM! (Test)", 1, None, 1, 2, 7, 0, 1, None],
                     "15843": ["Filled Dreadmist Peak Sampler", 1, None, 1, 12, 0, 0, 1, None]})
DATA["obj"].update({"1619": ["Defias Strongbox"], "180582": ["Oily Blackmouth School"],
                    "19464": ["Dreadmist Peak Pool"]})
# a fishing pool (and its catch), and a one-spot quest pool that isn't one
DATA["odrop"].update({"900006": [[1619, 10000]], "6358": [[180582, 8500]], "3820": [[180582, 500]],
                      "20708": [[180582, 500]], "1018": [[180582, 1000]], "15843": [[19464, 0]]})
DATA["spz"].update({"o1619": {"1436": [450, 450, 460, 455]},
                    "o180582": {"1436": [100, 900, 150, 905, 200, 900, 250, 910, 300, 900]},
                    "o19464": {"1436": [600, 900]}})
DATA["drop"]["900005"] = [[2000, 8000]]
# a pattern found in chests (forever-db's recipe sources): two chests, one in two zones, as likely as
# each other (Drops in: a row a zone, its map the first chest's); one also in a small map that shares
# Westfall's name, and another object of the same name and rate in Elwynn (a chest once a zone, every
# spot counted)
DATA["item"]["900010"] = ["Pattern: Chest-Found Boots", 1, None, 20, 9, 1, 0, 1, None]
DATA["obj"].update({"2843": ["Battered Chest"], "2844": ["Solid Chest"], "2845": ["Battered Chest"]})
DATA["odrop"]["900010"] = [[2843, 300], [2844, 300], [2845, 300]]
DATA["spz"].update({"o2843": {"1436": [100, 100, 200, 200], "1429": [300, 300], "1999": [400, 400]},
                    "o2844": {"1429": [500, 500, 510, 510, 520, 520]},
                    "o2845": {"1429": [600, 600]}})
DATA["umap"]["1999"] = ["Westfall", 1436, 5, 2]
# ...and a rare drop of it, under the drop table's 0.5% floor (only the 1.12 tables list it): Sources, Drops
# in and the learn note name it
DATA["drop"]["900010"] = [[2000, 30]]
# a second pool of the same name and catch in Westfall (Drops in: one line, its spots added up)
DATA["obj"]["180583"] = ["Oily Blackmouth School"]
DATA["odrop"]["6358"] = DATA["odrop"]["6358"] + [[180583, 8500]]
DATA["spz"]["o180583"] = {"1436": [400, 900, 450, 905, 500, 900]}
# travel: world bounds of each map (client UiMapAssignment) and Shortest Path Forever's flight
# masters, flight paths (measured seconds), docks and a zeppelin timetable (milliseconds)
DATA["umap"].update({"1411": ["Durotar", 1414, 3, 2], "1446": ["Tanaris", 1414, 3, 2],
                     "1434": ["Stranglethorn Vale", 1415, 3, 2]})
DATA["umaa"] = {
    "1": [1429, 0, 12, 0, 0, 1, 1, -10254.17, -1935.42, -1e6, -7939.58, 1535.42, 1e6],
    "2": [1436, 0, 40, 0, 0, 1, 1, -11733.33, -483.33, -1e6, -9400, 3016.67, 1e6],
    "3": [1418, 0, 3, 0, 0, 1, 1, -7547.92, -4566.67, -1e6, -5889.58, -2079.17, 1e6],
    "4": [1411, 1, 14, 0, 0, 1, 1, -1716.67, -7250.0, -1e6, 1808.33, -1962.5, 1e6],
    "5": [1446, 1, 440, 0, 0, 1, 1, -10475, -7118.75, -1e6, -5875, -218.75, 1e6],
    "6": [1434, 0, 33, 0, 0, 1, 1, -15422.92, -4160.42, -1e6, -11168.75, 2220.83, 1e6],
}
DATA["spf"].update({
    "TaxiNodes": {
        "23": {"faction": "Horde", "map": 1, "name": "Orgrimmar, Durotar", "x": 1678, "y": -4316, "z": 0},
        "25": {"faction": "Horde", "map": 1, "name": "Crossroads, The Barrens", "x": -442, "y": -2596, "z": 0},
        "40": {"faction": "Horde", "map": 1, "name": "Gadgetzan, Tanaris", "x": -7049, "y": -3780, "z": 0},
        "39": {"faction": "Alliance", "map": 1, "name": "Gadgetzan, Tanaris", "x": -7224, "y": -3735, "z": 0},
        "32": {"faction": "Alliance", "map": 1, "name": "Theramore, Dustwallow Marsh", "x": -3825, "y": -4517, "z": 0},
        "20": {"faction": "Horde", "map": 0, "name": "Grom'gol, Stranglethorn", "x": -12414, "y": 146, "z": 0},
        "21": {"faction": "Horde", "map": 0, "name": "Kargath, Badlands", "x": -6634, "y": -2180, "z": 0},
        "4": {"faction": "Alliance", "map": 0, "name": "Sentinel Hill, Westfall", "x": -10629, "y": 1037, "z": 0},
        "63": {"faction": "Horde", "map": 1, "class": "DRUID", "name": "Nighthaven, Moonglade", "x": 7788, "y": -2404, "z": 0},
    },
    "TaxiPaths": {
        "1": {"from": 23, "to": 25, "seconds": 120, "points": {}},
        "2": {"from": 25, "to": 23, "seconds": 118, "points": {}},
        "3": {"from": 25, "to": 40, "seconds": 200, "points": {}},
        "4": {"from": 40, "to": 25, "seconds": 205, "points": {}, "estimated": True},
        "5": {"from": 32, "to": 39, "seconds": 150, "points": {}},
        "6": {"from": 39, "to": 32, "seconds": 150, "points": {}},
        "7": {"from": 25, "to": 32, "seconds": 90, "points": {}},   # to the other faction's: never for the Horde
        "8": {"from": 20, "to": 21, "seconds": 300, "points": {}},
        "9": {"from": 21, "to": 20, "seconds": 300, "points": {}},
        "10": {"from": 4, "to": 20, "seconds": 100, "points": {}},
        "11": {"from": 23, "to": 63, "seconds": 400, "points": {}},
    },
    "Docks": {"3": {"map": 0, "x": -12464, "y": 231.6, "z": 49.5},
              "4": {"map": 1, "walk": {"map": 1, "x": 1405, "y": -4605, "z": 68}, "x": 1360.9, "y": -4631.3, "z": 71.9},
              "5": {"map": 0, "walk": {"map": 0, "x": -10500, "y": 1100, "z": 6}, "x": -10510, "y": 1110, "z": 0},
              "6": {"map": 1, "walk": {"map": 1, "x": -4008, "y": -4732.3, "z": 6}, "x": -4016.4, "y": -4740.6, "z": 0}},
    "Routes": {
        "285": {"faction": "Horde", "kind": "zeppelin", "period": 300000, "frames": {},
                "stops": {"1": {"arrive": 40000, "depart": 100000, "dock": 3}, "2": {"arrive": 200000, "depart": 260000, "dock": 4}}},
        "292": {"faction": "Alliance", "kind": "boat", "period": 300000, "frames": {},
                "stops": {"1": {"arrive": 0, "depart": 60000, "dock": 5}, "2": {"arrive": 150000, "depart": 210000, "dock": 6}}},
        "118981": {"kind": "lift", "period": 30000, "frames": {},
                   "stops": {"1": {"arrive": 0, "depart": 5000, "dock": 3}, "2": {"arrive": 15000, "depart": 20000, "dock": 4}}},
    },
})


def raw():
    return json.dumps(DATA, separators=(",", ":"), sort_keys=True).encode()


def gz():
    return gzip.compress(raw())
