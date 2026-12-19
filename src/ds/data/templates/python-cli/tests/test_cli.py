from {{pkg}}.cli import main


def test_greeting(capsys):
    main(["hello", "--name", "Team"])
    assert capsys.readouterr().out == "Hello, Team.\n"
