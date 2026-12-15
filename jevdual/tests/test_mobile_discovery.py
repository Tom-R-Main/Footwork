"""Discover mobile workflows and parse the examples without opening a device."""
import json
import shlex
from pathlib import Path

from jevdual import agent_cli, cli


def test_mobile_is_visible_without_requesting_full_details(capsys):
    contract = agent_cli.catalog()["surfaces"]["mobile"]
    assert "scratch" in contract["route"]
    for args in (["tools"], ["schema"], ["tools", "--detail", "full"]):
        assert agent_cli.route(args, cli._legacy_main) == 0
        data = json.loads(capsys.readouterr().out)
        catalog = data["catalog"] if args[0] == "schema" else data
        assert catalog["surfaces"]["mobile"] == contract
    assert agent_cli.route(["--help"], cli._legacy_main) == 0
    assert "mobile capabilities" in capsys.readouterr().out
    assert agent_cli.route(["--json", "mobile", "capabilities"], cli._legacy_main) == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply["effect_verification"] == "not_asserted"
    assert reply["data"]["qualification"] == "unverified"


def test_scratch_guide_uses_bounded_directions_and_explicit_grants():
    source = Path(__file__).resolve().parents[1] / "docs" / "mobile.md"
    example = source.read_text().split("## Evidence and recovery", 1)[0].replace("\\\n", " ")
    parser = cli.build_parser()
    for prefix in ("", "org.footwork.Scratch:id/"):
        commands = []
        for line in example.replace("${P}", prefix).splitlines():
            if "footwork --json mobile " in line:
                args = shlex.split(line.split("footwork --json ", 1)[1])
                commands.append(parser.parse_args(args))
        start, = (cmd for cmd in commands if cmd.mobile_cmd == "start")
        actions = [cmd for cmd in commands if cmd.mobile_cmd == "do"]
        assert {cmd.action for cmd in actions} == {"tap", "text", "swipe", "scroll"}
        assert len({cmd.operation_id for cmd in actions}) == len(actions)
        for cmd in actions:
            assert f"{cmd.action}={cmd.target}" in start.allow
            if cmd.action in ("scroll", "swipe"):
                assert cmd.direction == ("up" if cmd.action == "swipe" else "down")
                assert cmd.wait_ms == 10000 and cmd.distance_percent == 15
                assert cmd.target == cmd.expect_id == prefix + "scroll_panel"
        paced, = (cmd for cmd in actions if cmd.operation_id == "board-paced-1")
        assert (paced.action, paced.lane, paced.pan_duration_ms) == ("scroll", "right", 1800)
        assert all(cmd.lane is None and cmd.pan_duration_ms is None for cmd in actions if cmd is not paced)


def test_pan_information_and_deadline_are_discoverable(capsys):
    assert agent_cli.route(["--json", "mobile", "capabilities"], cli._legacy_main) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    assert data["pan_duration_ms"] == {"minimum": 100, "maximum": 5000, "default": 450,
                                      "actions": ["scroll"], "basis": "requested_not_measured"}
    assert data["lanes"]["vertical"] == ["left", "center", "right"]
    assert data["lanes"]["horizontal"] == ["top", "center", "bottom"]
    assert agent_cli.route(["mobile", "do", "--help"], cli._legacy_main) == 0
    help_text = " ".join(capsys.readouterr().out.split())
    for phrase in ("--lane", "--pan-duration-ms", "total readback budget", "the first observation"):
        assert phrase in help_text
