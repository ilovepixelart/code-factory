"""Public ticket labels for registered repositories."""

from code_factory.board.rules.prefix import repository_prefix


def test_repository_prefix() -> None:
    assert repository_prefix("frontend") == "FE"
    assert repository_prefix("backend") == "BE"
    assert repository_prefix("code-factory") == "CF"
    assert repository_prefix("freight-audit") == "FA"
    assert repository_prefix("portal") == "POR"
    assert repository_prefix("123") == "CF"
