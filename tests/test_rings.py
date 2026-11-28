from realcount import rings


def community(members, tag):
    return [rings.Neighborhood(rings.Feature(relation, tag), tuple(members))
            for relation in ("ARRIVED_IN", "CREATED_IN")]


def test_shared_values_are_evidence_and_each_family_counts_once():
    members = ("a", "b")
    inputs = community(members, "block")
    wave = rings.Neighborhood(rings.Feature("ARRIVED_IN", "another"), ("b", "a", "a"))
    result = rings.analyze(["b", "a"], [wave, wave, *inputs])
    assert len(result.pairs) == 1
    pair = result.pairs[0]
    assert (pair.left, pair.right, pair.family_count) == ("a", "b", 2)
    assert {(f.relation, f.value) for f in pair.shared} == {
        ("ARRIVED_IN", "block"), ("ARRIVED_IN", "another"), ("CREATED_IN", "block")}
    assert not rings.analyze(members, [wave, inputs[0]]).pairs


def test_articulations_bridge_edges_and_small_blocks():
    left, right, remote = "abcde", "efghi", "jklmn"
    inputs = [*community(left, "left"), *community(right, "right"),
              *community(remote, "remote"), *community("ij", "bridge"),
              *community("opqr", "small")]
    followers = list("abcdefghijklmnopqr")
    result = rings.analyze(followers, inputs)
    assert {r.members for r in result.rings} == {tuple(left), tuple(right), tuple(remote)}
    assert len({m for r in result.rings for m in r.members}) == 14
    assert all(r.strength == 2 and r.pair_count == 10 for r in result.rings)
    assert ("i", "j") in {(p.left, p.right) for p in result.pairs}
    assert len(result.pairs) == 37
    reordered = [rings.Neighborhood(n.feature, tuple(reversed(n.members))) for n in reversed(inputs)]
    assert result == rings.analyze(reversed(followers), reordered)


def test_large_chain_preserves_pairs_without_a_ring():
    followers = [str(i) for i in range(2000)]
    neighborhoods = [n for i in range(1999) for n in community(followers[i:i + 2], str(i))]
    result = rings.analyze(followers, neighborhoods)
    assert not result.rings
    assert len(result.pairs) == 1999


def test_a_cycle_is_one_supported_block_with_the_actual_internal_edges():
    members = "abcde"
    inputs = [n for i in range(5) for n in community([members[i], members[(i+1) % 5]], str(i))]
    result = rings.analyze(members, inputs)
    assert len(result.rings) == 1
    assert result.rings[0].members == tuple(members)
    assert result.rings[0].pair_count == 5
