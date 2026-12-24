"""pagecheck's choice of the plan node that reads most (#161), on hand-made EXPLAIN plans."""

from catalogue.web.pagecheck import _top_node


def _node(kind, buffers, plans=(), **extra):
    return {"Node Type": kind, "Shared Hit Blocks": buffers, "Shared Read Blocks": 0,
            "Actual Rows": 1, "Actual Loops": 1, "Plans": list(plans), **extra}


def test_top_node_of_a_join_is_the_scan_that_reads_most():
    plan = _node("Hash Join", 100, [_node("Seq Scan", 90, **{"Relation Name": "big"}),
                                    _node("Index Scan", 10, **{"Relation Name": "small"})])
    assert _top_node(plan)["relation"] == "big" and _top_node(plan)["exclusive_buffers"] == 90


def test_a_materialized_cte_counts_for_its_body_not_its_scan():
    # EXPLAIN puts the CTE body under the node it belongs to (InitPlan "CTE pm"), and the CTE
    # Scan that pulls from it shows the body's buffers again
    body = _node("Seq Scan", 80, **{"Relation Name": "big", "Parent Relationship": "InitPlan",
                                    "Subplan Name": "CTE pm"})
    scan = _node("CTE Scan", 82, **{"CTE Name": "pm"})
    plan = _node("Subquery Scan", 100, [body, _node("Hash Join", 97, [scan, _node("Index Scan", 15)])])
    top = _top_node(plan)
    assert (top["type"], top["relation"], top["exclusive_buffers"]) == ("Seq Scan", "big", 80)
