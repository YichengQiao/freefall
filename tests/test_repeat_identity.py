from freefall.commands import action_key, parse_line
from freefall.elements import ElementTable


def test_repeat_key_keeps_target_and_text_but_excludes_volatile_values():
    def key(row=1, text="sample", **changes):
        item = dict(role="field", x=10, y=10, w=100, h=20, title="Search", id="input", value="private")
        item.update(changes)
        table = ElementTable(f"t{row}", row, 800, 600, {row: item})
        cmd = parse_line(f'type #{row} "{text}"', elements=table)
        result = action_key(cmd)
        assert cmd.args["el"] == row and cmd.args["table"] == table.table
        assert cmd.args["element"] == item
        assert "private" not in result
        return result

    assert key() == key(2, value="private sample")
    assert key() != key(2, text="different")
    for change in (dict(title="City"), dict(id="other"), dict(x=200), dict(dialog="Other")):
        assert key() != key(2, **change)
    assert key(title="", id="") != key(2, title="", id="")
