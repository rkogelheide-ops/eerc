"""Pure helpers of the read-only database report (catalogue.db_health)."""

from catalogue.db_health import CONNECT_OPTIONS, mask_literals, strip_credentials


def test_query_text_literals_are_masked():
    q = "select * from mention where title ilike '%caruso%' and id = 42"
    assert mask_literals(q) == "select * from mention where title ilike ? and id = ?"


def test_dollar_quotes_and_escapes_are_masked():
    assert mask_literals("select $$secret$$, E'a\\'b'") == "select ?, ?"


def test_doubled_quotes_inside_a_literal_are_masked():
    assert mask_literals("select 'it''s'") == "select ?"


def test_identifiers_with_digits_stay():
    assert mask_literals("select n_live_tup from t1 where x = $1") == "select n_live_tup from t1 where x = $1"


def test_whitespace_is_collapsed():
    assert mask_literals("select\n   1") == "select ?"


def test_long_queries_are_cut():
    assert len(mask_literals("select " + "x, " * 200)) <= 201


def test_credentials_are_removed_from_messages():
    msg = 'connection to "postgresql://eerc_admin:s3cr3t@psql-x.postgres.database.azure.com:5432/catalogue" failed'
    clean = strip_credentials(msg)
    assert "s3cr3t" not in clean and "eerc_admin" not in clean
    assert "psql-x.postgres.database.azure.com" in clean


def test_password_keyword_is_removed():
    assert "hunter2" not in strip_credentials("dsn: host=x password=hunter2 user=u")


def test_connection_is_read_only_and_bounded():
    assert "default_transaction_read_only=on" in CONNECT_OPTIONS
    assert "statement_timeout=" in CONNECT_OPTIONS and "lock_timeout=" in CONNECT_OPTIONS


def test_truncated_literal_is_never_shown():
    # pg_stat_activity cuts long queries, so the closing quote may be missing
    assert mask_literals("select * from mention where title = 'Caruso sings and so") == \
        "select * from mention where title = ?…"


def test_quote_inside_a_comment_does_not_shift_the_masking():
    q = "select 1 -- don't\nfrom t where name = 'Tauber'"
    assert "Tauber" not in mask_literals(q)


def test_other_number_forms_are_masked():
    assert mask_literals("select 0x1F, 1e5, 1_000, .5, 2.5E-3") == "select ?, ?, ?, ?, ?"
