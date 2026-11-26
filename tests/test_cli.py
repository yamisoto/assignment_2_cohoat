import pytest

from counselbot.retrieval import build_parser


def _subcommands(parser):
    return next(
        action.choices
        for action in parser._actions
        if getattr(action, "choices", None)
    )


def test_cli_exposes_only_build_subcommand():
    assert set(_subcommands(build_parser())) == {"build"}


def test_cli_has_no_identity_or_session_selectors():
    parser = build_parser()
    option_strings = {
        option
        for action in parser._actions
        for option in action.option_strings
    }
    for child in _subcommands(parser).values():
        option_strings.update(
            option
            for action in child._actions
            for option in action.option_strings
        )

    assert option_strings.isdisjoint(
        {"--users", "--username", "--password", "--session-token"}
    )


@pytest.mark.parametrize("removed_command", ["login", "query"])
def test_removed_external_commands_are_rejected(removed_command):
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args([removed_command])
