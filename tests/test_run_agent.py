import pytest

from scripts import run_agent as script


class Stop(Exception):
    """Raised by the fake agent, before the run is saved."""


@pytest.mark.parametrize(("args", "lps"), [
    ([], ["OPERF", "WSIB"]),
    (["--lp", "OPERF"], ["OPERF"]),
])
def test_command_line_ranks_both_lps_by_default(monkeypatch, args, lps):
    seen = []

    def fake_agent(text, client, conn, model, as_of, lps):
        seen.append(lps)
        raise Stop

    monkeypatch.setattr(script, "run_agent", fake_agent)
    monkeypatch.setattr(script, "make_client", lambda: None)
    monkeypatch.setattr(script, "connect_readonly", lambda path: None)
    monkeypatch.setattr("sys.argv", ["x", "mandate", *args])
    with pytest.raises(Stop):
        script.main()
    assert seen == [lps]
