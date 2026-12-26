"""Stream the Discogs releases dump (CC0) and keep only shellac releases as JSON lines.

Usage: python -m catalogue.harvest.discogs_extract <out.jsonl> <discogs_YYYYMMDD_releases.xml.gz>

Output: discogs_shellac_v2.jsonl with artist/label IDs, all identifiers with
descriptions, tracks with positions and per-track artists/credits. The dump is
read as a stream; nothing but the shellac releases is written.

Moved from D:/catalogue-data/scripts/discogs_stream_v2.py.
"""

import gzip
import json
import sys
import time
import xml.etree.ElementTree as ET

USAGE = "usage: python -m catalogue.harvest.discogs_extract <out.jsonl> <releases.xml.gz>"


def artists(parent, path):
    return [{"id": a.findtext("id"), "name": a.findtext("name"), "anv": a.findtext("anv") or None,
             "role": a.findtext("role") or None} for a in parent.findall(path)]


def release_extra_artists(el):
    """Extra artists of the release with the tracks they are credited on ("A2 to B1"), if stated."""
    path = "extraartists/artist"
    return [{**entry, "tracks": a.findtext("tracks") or None} for entry, a in zip(artists(el, path), el.findall(path))]


def release_json(el, formats):
    return {
        "id": el.get("id"), "status": el.get("status"),
        "title": el.findtext("title"),
        "artists": artists(el, "artists/artist"),
        "extraartists": release_extra_artists(el),
        "labels": [{"id": l.get("id"), "name": l.get("name"), "catno": l.get("catno")}
                   for l in el.findall("labels/label")],
        "formats": [{"name": f.get("name"), "qty": f.get("qty"), "text": f.get("text"),
                     "desc": [d.text for d in f.findall("descriptions/description")]} for f in formats],
        "country": el.findtext("country"), "released": el.findtext("released"),
        "notes": el.findtext("notes"),
        "master_id": el.findtext("master_id"),
        "identifiers": [{"type": i.get("type"), "desc": i.get("description"), "value": i.get("value")}
                        for i in el.findall("identifiers/identifier")],
        "tracks": [{"position": t.findtext("position"), "title": t.findtext("title"),
                    "duration": t.findtext("duration"),
                    "artists": artists(t, "artists/artist"), "extraartists": artists(t, "extraartists/artist")}
                   for t in el.findall("tracklist/track")],
    }


def main(argv):
    if len(argv) != 3:
        print(USAGE)
        return 2
    n = kept = 0
    t0 = time.time()
    with open(argv[1], "w", encoding="utf-8") as out, gzip.open(argv[2], "rb") as stream:
        ctx = ET.iterparse(stream, events=("start", "end"))
        _, root = next(ctx)
        for ev, el in ctx:
            if ev != "end" or el.tag != "release":
                continue
            n += 1
            formats = el.findall("formats/format")
            if any(f.get("name") == "Shellac" for f in formats):
                kept += 1
                out.write(json.dumps(release_json(el, formats), ensure_ascii=False) + "\n")
            root.clear()
            if n % 1000000 == 0:
                print(f"{n} releases, {kept} shellac, {time.time() - t0:.0f}s", flush=True)
                out.flush()
    print(f"done: {n} releases, {kept} shellac, {time.time() - t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
