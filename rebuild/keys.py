"""Natural keys: the same record, mention and credit get the same key in every database.

    record   "<source code>:<external_id>"
    mention  "<record key>#<n>"   n: 0-based position of the mention in its record, by mention.id
    credit   "<mention key>/<position>"   mention_person.position

Internal ids differ between today's catalogue and a build; these keys do not, as long as a
build inserts a record's mentions in derive order (as the old incremental chain did, removed in #195/#236).
"""

RECORD_KEY_SQL = "s.code || ':' || r.external_id"
MENTION_N_SQL = "(row_number() over (partition by m.source_record_id order by m.id) - 1)"


def record_key(source_code: str, external_id: str) -> str:
    return f"{source_code}:{external_id}"


def mention_key(record: str, n: int) -> str:
    return f"{record}#{n}"


def credit_key(mention: str, position: int) -> str:
    return f"{mention}/{position}"
