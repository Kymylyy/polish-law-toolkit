from polish_law_toolkit.web.rendering import OUTLINE_LIMIT, _outline


def _row(id, parent_id):
    return {"id": id, "parent_id": parent_id}


def test_an_oversized_container_is_outlined_by_its_children_with_the_size_of_each():
    # 1 -> (2 -> (4, 5 -> 6), 3)
    rows = [_row(1, None), _row(2, 1), _row(4, 2), _row(5, 2), _row(6, 5), _row(3, 1)]
    outline = _outline(rows, 1)
    assert [(c["row"]["id"], c["parts"]) for c in outline["children"]] == [(2, 3), (3, 0)]
    assert outline["more"] == 0


def test_the_outline_maps_every_unit_to_the_child_it_lies_under_so_the_card_can_mark_it():
    rows = [_row(1, None), _row(2, 1), _row(4, 2), _row(5, 4), _row(3, 1)]
    parent_of = _outline(rows, 1)["parent_of"]
    assert parent_of == {2: 2, 4: 2, 5: 2, 3: 3}


def test_an_outline_past_the_limit_says_how_many_children_it_left_out():
    rows = [_row(1, None)] + [_row(i, 1) for i in range(2, 2 + OUTLINE_LIMIT + 5)]
    outline = _outline(rows, 1)
    assert len(outline["children"]) == OUTLINE_LIMIT and outline["more"] == 5
