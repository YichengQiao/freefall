import asyncio
from test_brain import _clicks, _live, _screen_moves_after_each_action


def test_repeated_focus_click_still_runs_before_changed_text():
    script = ['click 400 300\ntype "same"\n'] * 2 + ['click 400 300\ntype "different"\n']
    brain, _, backend, _ = _live(script, max_turns=3)
    _screen_moves_after_each_action(brain)
    result = asyncio.run(brain.run("fill each field"))
    assert result.status == "max_turns"
    assert _clicks(backend) == 3
    assert [e.text for e in backend.posted if e.kind == "unicode"] == ["same", "same", "different"]
