from realcount.bios import analyze


def test_overlapping_near_matches_do_not_supply_a_transitive_match():
    raw = {"a": "morning bird count near water", "b": "morning bird count near water today",
           "c": "morning bird count near water today again", "d": "maps for an old railway bridge"}
    _, templates = analyze(raw)
    assert {t.members: (t.intersection, t.union) for t in templates} == {("a", "b"): (4, 5), ("b", "c"): (5, 6)}
    assert analyze(dict(reversed(raw.items()))) == analyze(raw)


def test_existing_exact_template_remains_supported_when_a_near_variant_joins():
    raw = dict.fromkeys(("a", "b"), "morning bird count near water")
    exact, = analyze(raw)[1]
    raw["c"] = "morning bird count near water today"
    templates = analyze(raw)[1]
    assert exact in templates
    assert {t.members for t in templates} == {("a", "b"), ("a", "b", "c")}
