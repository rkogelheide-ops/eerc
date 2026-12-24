"""Cases from the agent review of 200 parsed entries (#71): real raw texts, expected fields."""

from tests.unit.catalogue.cce.test_cce_fields import parse_text, roles


def test_name_stops_at_place_and_publisher():
    e = parse_text("HOPE YOU’RE HAVING A REAL GOOD TIME; words by J. E. Renn, music by Jack Stanley. Washington, "
                   "H. Kirkus Dugdale co., inc. © Mar. 29, 1913; 2c. Apr. 8, 1913; E 308972; J. E. Renn, "
                   "Jefferson City, Mo.", 1913)
    assert roles(e) == [("J. E. Renn", "words"), ("Jack Stanley", "music")]


def test_name_stops_before_publisher_before_1909():
    e = parse_text("Dawn (THE) OF JUDGMENT MORN; Sacred song, words by Donald Smedt, music by Geo. L. Spaulding. "
                   "Hatch music co., Philadelphia, Pa. C 140917, Jan. 24, 1907.", 1907)
    assert roles(e) == [("Donald Smedt", "words"), ("Geo. L. Spaulding", "music")]


def test_abbreviated_given_name_is_kept():
    e = parse_text("Benj. song; words by Benj. Hapgood Burt. © Nov. 30, 1909; E 220518; J. H. Remick & co.", 1910)
    assert roles(e) == [("Benj. Hapgood Burt", "words")]


def test_nationality_and_junk_are_no_persons():
    e = parse_text("Army camp harmony blues; w Ma Rainey [i. e. Gertrude Rainey], m ’ Hooks, Tilford, of U. SS. "
                   "© 1 c.. July 22, 1925; E 619877; Chicago music pub. co., inc., Chicago.", 1925)
    assert [n for n, _ in roles(e)] == ["Ma Rainey", "Hooks", "Tilford"]
    e = parse_text("Out for no good; w Al Dubin, m Harry Warren; pf. and ukulele arr. Sept. 18, 19383; "
                   "E pub. 37844; M. Witmark & sons.", 1933)
    assert roles(e) == [("Al Dubin", "words"), ("Harry Warren", "music")]
    e = parse_text("Miss America; w and m H. W. Gambill oe as. | OAD 93. 7192552. ‘Apr. 16; E 613265; "
                   "Henry W. Gambill, Oak Park, Il.", 1925)
    assert roles(e) == [("H. W. Gambill", "words_and_music")]


def test_and_prefix_and_arr_prefix_dropped():
    e = parse_text("Midnight eyes; words by Al. Bryan, music by George B. McConnell, and Frank Magini; pf. acc., "
                   "with ukulele arr. by Anthony J. Franchini. Jan. 4, 1928; 2 c. Jan. 4; E 679833; Lew's.", 1928)
    assert roles(e) == [("Al. Bryan", "words"), ("George B. McConnell", "music"), ("Frank Magini", "music"),
                        ("Anthony J. Franchini", "arranger")]
    e = parse_text("Yuletide reverie; w Bissell Palmer, m &arr. Paul Weiner. 1. Mixed voices. © Dec. 29, 1941; "
                   "E pub. 100371-100373; Irving Berlin, inc., New York.", 1942)
    assert ("Paul Weiner", "music") in roles(e)


def test_french_and_italian_credits():
    e = parse_text("Démente (La) ; poéme lyrique, paroles Alfred Lallemand, musique Louis Cazin, of France. "
                   "© May 10, 1924; 1c. June 2; E 592307; Jean C. Vincent, Lyon, France.", 1924)
    assert roles(e) == [("Alfred Lallemand", "words"), ("Louis Cazin", "music")]
    e = parse_text("Oiseau (Une)... une onde... une ame...; poésie de Maurice Dufresne, musique de Maurice Pesse, "
                   "of France. © Aug. 6, 1926; 1 c.. Aug. 23; E 646698; Alph. Schotte et cie.", 1926)
    assert roles(e) == [("Maurice Dufresne", "words"), ("Maurice Pesse", "music")]
    e = parse_text("Mah-jong; fox-trot, versi Cip, musica Max Kreutzler [pseud. of Corinna Ginami], of Italy. "
                   "© Sept. 28, 1924; 1 c. Jan. 5, 1925; E 599755; Saporetti & Cappelli.", 1925)
    assert roles(e) == [("Cip", "words"), ("Max Kreutzler", "music")]
    e = parse_text("Belle bimbe tirolesi; valzer tirolese, parole Gianna Colombi, m Gian Mario Guarino; "
                   "orch. pti. © Jan. 1, 1985; E for. 40480; Mario Aromando, Milan.", 1935)
    assert roles(e) == [("Gianna Colombi", "words"), ("Gian Mario Guarino", "music")]
    assert e.reg_date == "1935-01-01"
    e = parse_text("EINFANTILLAGES PITTORESQUES; paroles et musique par Erik Satie, of France; piano chant. "
                   "© July 8, 1916; 1 c. July 25, 1916; E 381110; HE. Demets, Paris.", 1916)
    assert roles(e) == [("Erik Satie", "words_and_music")]


def test_bracketed_and_other_english_credits():
    e = parse_text("HALF WAS NEVER TOLD; [words by] Johnson Oatman, jr., [music by] E. D. Curry. ; "
                   "The Showalter-Patton co., Midlothian, Tex. C 174005, Feb. 10, 1908.", 1908)
    assert roles(e) == [("Johnson Oatman, jr.", "words"), ("E. D. Curry", "music")]
    e = parse_text("Two guitars; transcribed Ferde Grofé. © 1 c. July 1, 1936; E unp. 127529; Robbins.", 1936)
    assert roles(e) == [("Ferde Grofé", "arranger")]
    e = parse_text("Dawn melody; operetta, melodies John De Beuris. © 1c. Nov. 18, 1934; I 28779; "
                   "Clarence Vredenburgh, Larchmont, N. Y.", 1934)
    assert roles(e) == [("John De Beuris", "music")]
    e = parse_text("Blackout and kisses ; song, arr, Jacques Cahan. © 1c. June 4, 1941; E unp. 260459; "
                   "Olga Mallory, New York.", 1941)
    assert ("Jacques Cahan", "arranger") in roles(e)


def test_bare_name_after_form_word():
    e = parse_text("Fairy bells; waltz, Arnoldo Sartorio, of Germany ; pf., six hands. © Feb. 18, 1925; "
                   "2 c« Feb. 20; E 607408; Arthur P. Schmidt co., Boston.", 1925)
    assert roles(e) == [("Arnoldo Sartorio", "music")]
    assert e.persons[0].country == "Germany"
    e = parse_text("no. 8, 1939 At the woodchopper’s ball; fox trot, Joe Bishop & Herman Woody, arr. J. Bishop; "
                   "orch. pts. © July 1, 1939; E pub. 78097 ; Leeds music corp., New York.", 1939)
    assert e.title == "At the woodchopper’s ball"
    assert roles(e) == [("Joe Bishop", "music"), ("Herman Woody", "music"), ("J. Bishop", "arranger")]


def test_title_stops_at_credit_phrase():
    e = parse_text("Why did you kiss me last night? words and music by Al Sherman, Al Lewis and Abe Lyman. "
                   "© 1c. Oct. 26, 1928; E unp. 994; Leo Feist, inc. New York.", 1928)
    assert e.title == "Why did you kiss me last night?"
    assert [n for n, _ in roles(e)] == ["Al Sherman", "Al Lewis", "Abe Lyman"]


def test_title_fragments_are_rejected():
    assert parse_text("1910; E 241833; C. W. Thompson & co., Boston, Mass.", 1910) is None
    assert parse_text("© Dec. 28, 1913; 1 c. May 28,1914; | E 337582; Fr. Portius, Leipzig.", 1914) is None
    assert parse_text("orch. 4to. © May 26, 1917; 2 c. May 28, 1917; E 405562; Leo Feist inc.", 1917) is None


def test_title_junk_prefixes_removed():
    e = parse_text("CATALOG OF Dream in technicolor; w Billy Cavanaugh, melody Florence Burdine Lacy. "
                   "© 1c May 27, 1939; E unp. 196791; Davis & Schwegler, inc., Los Angeles.", 1939)
    assert e.title == "Dream in technicolor"
    e = parse_text("| Prosperity is just around which corner; words and melody by C. J. Robison. @© 1c. Jan. 9, "
                   "1932; E unp. 49918 ; Carson J. Robison, New York.", 1932)
    assert e.title == "Prosperity is just around which corner"
    assert roles(e) == [("C. J. Robison", "words_and_music")]


def test_same_person_twice_is_merged():
    e = parse_text("Strauss (Richard) Agyptische Helena; oper in zwei aufzügen von Hugo von Hofmannsthal, "
                   "musik von R. Strauss, of Germany, op. 75. © June 6, 1928; 1 c. June 15; D 27337; "
                   "Adolph Fürstner, Berlin.", 1928)
    assert [(p.name, p.full_name) for p in e.persons if p.role == "music"] == [("R. Strauss", "Richard Strauss")]


def test_1946_takes_the_entry_of_its_key():
    e = parse_text("Ballad no. 2. © 4-14-46; J. R. Kamrar, Hollywood, Calif.; EU16375. : —— Ballad no. 3. "
                   "© 4-19-46; J. R. Kamrar, Holly wood, Calif.; EU17217.", 1946, heading="KAMRAR, J. R.",
                   reg_key="EU17217")
    assert e.title == "Ballad no. 3" and e.reg_date == "1946-04-19"
    e = parse_text("NEER, WILLIAM F. The right girl; words by W. F. Neer. © 1-3-46; W. F. Neer, Milwaukee; EU- "
                   "27574. ——What a wonderful night in the rain; words by W. F. Neer. © 6-17-46; W. F. Neer, "
                   "Milwaukee; EU26075.", 1946, heading="NEER, WILLIAM F.", reg_key="EU26075")
    assert e.title == "What a wonderful night in the rain"
    assert [n for n, _ in roles(e)] == ["W. F. Neer"]
    assert e.persons[0].full_name == "William F. Neer"


def test_1946_heading_with_birth_year():
    e = parse_text("—— I always look for you; words by Stella Pusso. _© 9-1-46; S. Pusso, Uniontown, Pa.; "
                   "EU35833.", 1946, heading="THOMPSON, CATHERINE RUTH REGAL, 1911-", reg_key="EU35833")
    assert e.title == "I always look for you"
    assert roles(e) == [("Catherine Ruth Regal Thompson", "music"), ("Stella Pusso", "words")]


def test_1946_form_line_removed():
    e = parse_text("For voice and piano. AURELLI. Ding, ding, dong; paroles de Jacques Horly, musique de Aurelli "
                   "et Keyne. Paris, Salabert. © 30Jun46; Salabert inc., New York; EF3056.", 1946,
                   reg_key="EF3056")
    assert e.title == "Ding, ding, dong"
    assert roles(e) == [("Jacques Horly", "words"), ("Aurelli", "music"), ("Keyne", "music")]


def test_issue_header_is_no_first_word_case():
    e = parse_text("no. 7, 1926 What’ll we do tonight; words by Benee Russell, melody by H. Smith. © May 1, 1926; "
                   "E 640001; Leo Feist, inc.", 1926, heading="Whatll")
    assert e.title == "What’ll we do tonight"
