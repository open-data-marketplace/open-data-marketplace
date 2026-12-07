from unittest.mock import Mock

import pytest

from scripts import progress


def test_progress_reports_elapsed_time_after_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Stage completion describes finished work, not merely a launched process.
    clock = Mock(side_effect=[100.0, 112.5])
    monkeypatch.setattr(progress, "perf_counter", clock)
    with progress.seed_stage("Users and Data Domains"):
        print("work")
    output = capsys.readouterr().out
    assert output.index("START Users and Data Domains") < output.index("work")
    assert output.index("work") < output.index("DONE Users and Data Domains (12.5s)")
    assert "FAILED" not in output


@pytest.mark.parametrize("exception", [RuntimeError, KeyboardInterrupt])
def test_failed_progress_propagates_without_exposing_exception_text(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    exception: type[BaseException],
) -> None:
    # A failed or interrupted phase cannot look successful or log private error payloads.
    monkeypatch.setattr(progress, "perf_counter", Mock(side_effect=[0.0, 3.0]))
    with pytest.raises(exception, match="private exception payload"):
        with progress.seed_stage("MySQL discovery"):
            raise exception("private exception payload")
    output = capsys.readouterr().out
    assert "FAILED MySQL discovery (3.0s)" in output
    assert "DONE" not in output
    assert "private exception payload" not in output


def test_progress_flushes_immediately(monkeypatch: pytest.MonkeyPatch) -> None:
    # SSH users receive messages even when Python output is redirected or buffered.
    output = Mock()
    monkeypatch.setattr("builtins.print", output)
    progress.announce("Business Terms")
    output.assert_called_once()
    assert output.call_args.kwargs == {"flush": True}
    assert "[seed] Business Terms" in output.call_args.args[0]
