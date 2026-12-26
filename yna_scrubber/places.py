"""Turn coordinates into place names without the internet. Data: GeoNames, CC BY 4.0."""
import functools
import lzma
import math
import os
import re
import unicodedata

from .i18n import language

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "places.tsv.xz")
FAR = 100  # km: further than this from any town, a place name would mislead

# GeoNames uses English names for the best known places.
ITALIAN = dict(pair.split("=") for pair in (
    "Rome=Roma|Milan=Milano|Naples=Napoli|Turin=Torino|Florence=Firenze|Venice=Venezia|Genoa=Genova|"
    "Padua=Padova|Mantua=Mantova|Reggio nell'Emilia=Reggio Emilia|"
    "Aosta Valley=Valle d'Aosta|Apulia=Puglia|Basilicate=Basilicata|Friuli Venezia Giulia=Friuli-Venezia Giulia|"
    "Lombardy=Lombardia|Piedmont=Piemonte|Sardinia=Sardegna|Sicily=Sicilia|The Marches=Marche|Tuscany=Toscana|"
    "Paris=Parigi|London=Londra|Berlin=Berlino|Munich=Monaco di Baviera|Barcelona=Barcellona|Lisbon=Lisbona|"
    "Athens=Atene|Prague=Praga|Brussels=Bruxelles|Geneva=Ginevra|Zürich=Zurigo|Nice=Nizza|Marseille=Marsiglia|"
    "Lyon=Lione|Hamburg=Amburgo|Frankfurt am Main=Francoforte|Seville=Siviglia|Copenhagen=Copenaghen|"
    "Stockholm=Stoccolma|Warsaw=Varsavia|Moscow=Mosca|Dublin=Dublino|Edinburgh=Edimburgo|Cairo=Il Cairo|"
    "Ljubljana=Lubiana|Zagreb=Zagabria|Split=Spalato|New York City=New York|Basel=Basilea|Bern=Berna|"
    "Kraków=Cracovia|Belgrade=Belgrado|Bucharest=Bucarest|Thessaloníki=Salonicco|Beijing=Pechino|"
    "Mexico City=Città del Messico"
).split("|"))

# Towns whose name is an ordinary word on signs, in Italian or English.
ORDINARY = set("cento prato potenza paese marino fondi nice reading bath mobile orange best split man of "
               "acqua aversa bra sale terni porto casa santa sole nola este sora villa corona mira media "
               "progresso victoria union central buy male most home date lima toledo salto vista bar "
               "san francesco santa maria san jose san giovanni garden grove same".split())


def in_language(name):
    return ITALIAN.get(name, name) if language() == "it" else name


@functools.lru_cache(1)
def _load():
    """(rows, grid): rows of [country, region, name, lat, lon, thousands of people]."""
    rows, grid = [], {}
    with lzma.open(DATA, "rt", encoding="utf-8", newline="\n") as f:
        for line in f:
            country, region, name, latitude, longitude, people = line.rstrip("\n").split("\t")
            row = (country, region, name, int(latitude) / 1000, int(longitude) / 1000, int(people))
            grid.setdefault((math.floor(row[3]), math.floor(row[4])), []).append(row)
            rows.append(row)
    return rows, grid


def distance(lat1, lon1, lat2, lon2):
    """Kilometres between two points."""
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(
        math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(a)))


def nearest(latitude, longitude):
    """{name, region, country, km} of the closest town, or None in the middle of nowhere."""
    _, grid = _load()
    # One degree of longitude shrinks towards the poles: look at more cells there.
    wide = min(180, math.ceil(FAR / 111 / max(0.01, math.cos(math.radians(latitude)))))
    y, x = math.floor(latitude), math.floor(longitude)
    near = (row for dy in (-1, 0, 1) for dx in range(-wide, wide + 1)
            for row in grid.get((y + dy, (x + dx + 180) % 360 - 180), ()))
    ranked = sorted(((distance(latitude, longitude, row[3], row[4]), row) for row in near), key=lambda pair: pair[0])
    if not ranked or ranked[0][0] > FAR:
        return None
    # Inside a big city the closest dot is often a quarter: there the city itself is the better answer.
    inside = [(km / reach, km, row) for km, row in ranked if km <= (reach := max(0.3, 0.25 * math.sqrt(row[5])))]
    km, row = min(inside, key=lambda item: item[0])[1:] if inside else ranked[0]
    return {"country": row[0], "region": row[1], "name": row[2], "km": round(km, 1)}


def _plain(text):
    text = unicodedata.normalize("NFD", text.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c))))


@functools.lru_cache(1)
def _known_towns():
    towns = {}
    for country, _, name, _, _, people in _load()[0]:
        if people < (15 if country == "IT" else 100):
            continue
        for spelling in {name, ITALIAN.get(name, name)}:
            key = _plain(spelling)
            if len(key) >= 4 and key not in ORDINARY and people > towns.get(key, ("", 0))[1]:
                towns[key] = (name, people)
    return towns


def mentioned(text):
    """Names of well known towns written in a text. A hint, not a location."""
    towns, found = _known_towns(), []
    for line in text.splitlines():
        words = re.findall(r"[^\W\d_]+", line)
        at = 0
        while at < len(words):
            for size in (3, 2, 1):
                group = words[at:at + size]
                key = _plain(" ".join(group))
                if len(group) == size and group[0][0].isupper() and key in towns:
                    if towns[key][0] not in found:
                        found.append(towns[key][0])
                    at += size - 1
                    break
            at += 1
    return found


def dots(points, columns=230):
    """The background of an offline map: at most one town for each small square of land."""
    if not points:
        return []
    south, north = min(p[0] for p in points), max(p[0] for p in points)
    west, east = min(p[1] for p in points), max(p[1] for p in points)
    squeeze = max(0.2, math.cos(math.radians((south + north) / 2)))
    # The page draws a wide box: about 2.7 times as wide as it is tall.
    tall = max(1.0, (north - south) * 0.65, (east - west) * squeeze / 2.7 * 0.65)
    wide = tall * 2.8 / squeeze
    middle, centre, side, found = (south + north) / 2, (west + east) / 2, 2 * wide / columns, {}
    for row in _load()[0]:
        if abs(row[3] - middle) <= tall and abs(row[4] - centre) <= wide:
            found.setdefault((round(row[3] / side / squeeze), round(row[4] / side)), [row[3], row[4]])
    return list(found.values())
