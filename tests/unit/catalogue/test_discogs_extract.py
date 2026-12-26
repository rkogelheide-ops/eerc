# Discogs dump extract: what is kept of a release.

import xml.etree.ElementTree as ET

from catalogue.harvest.discogs_extract import release_json


def test_release_extra_artists_keep_their_tracks():
    el = ET.fromstring(
        '<release id="1"><artists><artist><id>1</id><name>X</name></artist></artists><extraartists>'
        "<artist><id>2</id><name>Y</name><role>Guitar</role><tracks>A2 to B1</tracks></artist>"
        "<artist><id>3</id><name>Z</name><role>Piano</role><tracks></tracks></artist></extraartists>"
        "<tracklist><track><position>A</position><extraartists><artist><id>4</id><name>W</name></artist>"
        "</extraartists></track></tracklist></release>")
    r = release_json(el, [])
    assert [e["tracks"] for e in r["extraartists"]] == ["A2 to B1", None]
    assert "tracks" not in r["artists"][0] and "tracks" not in r["tracks"][0]["extraartists"][0]
