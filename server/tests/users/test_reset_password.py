"""Keep command-line recovery inputs and errors safe without a database."""

from getpass import GetPassWarning
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.core.security import verify_password
from app.users.model import User
from scripts.reset_password import main, reset_password


@pytest.mark.parametrize(
    "password",
    [
        "short",
        "a" * 12,
        "A" * 12,
        "NoDigitsHere!",
        "NoSymbols1234",
        "Valid-Password9!" * 9,
    ],
)
def test_invalid_password_never_queries_or_exposes_secret(password, capsys):
    # Password policy failures from hidden input must not reveal the attempted secret.
    with (
        patch("scripts.reset_password.SessionLocal") as sessions,
        patch("scripts.reset_password.getpass", side_effect=[password] * 2),
    ):
        with pytest.raises(SystemExit) as exc:
            main(["admin"])
    assert exc.value.code == 1
    sessions.return_value.__enter__.return_value.scalar.assert_not_called()
    output = capsys.readouterr()
    assert password not in output.err
    assert "12 to 128 characters" in output.err
    assert not output.out


@pytest.mark.parametrize(
    ("user", "message"),
    [
        (None, "No account found"),
        (User(identity_provider="google"), "uses SSO"),
        (User(is_disabled=True), "disabled"),
    ],
)
def test_ineligible_account_is_unchanged(user, message):
    db = MagicMock()
    db.scalar.return_value = user
    with pytest.raises(ValueError, match=message):
        reset_password(db, "admin", "New-Password9!")
    if user is not None:
        assert user.password is None


def test_hidden_prompt_confirms_and_resets_password(capsys):
    user = User(username="admin", role="admin", session_version=3)
    with (
        patch("scripts.reset_password.SessionLocal") as sessions,
        patch("scripts.reset_password.getpass", side_effect=["New-Password9!"] * 2),
    ):
        sessions.return_value.__enter__.return_value.scalar.return_value = user
        assert main(["admin"]) == 0
    assert verify_password("New-Password9!", user.password)
    assert user.session_version == 4
    assert user.role == "admin"
    output = capsys.readouterr()
    assert "successfully" in output.out
    assert "New-Password9!" not in output.out + output.err


def test_mismatched_confirmation_never_opens_database(capsys):
    with (
        patch("scripts.reset_password.SessionLocal") as sessions,
        patch("scripts.reset_password.getpass", side_effect=["first", "second"]),
        pytest.raises(SystemExit) as exc,
    ):
        main(["admin"])
    assert exc.value.code == 1
    sessions.assert_not_called()
    assert "Passwords do not match" in capsys.readouterr().err


def test_database_failure_is_sanitized_and_never_reports_success(capsys):
    with (
        patch("scripts.reset_password.getpass", side_effect=["New-Password9!"] * 2),
        patch(
            "scripts.reset_password.SessionLocal",
            side_effect=SQLAlchemyError("private connection details"),
        ),
        pytest.raises(SystemExit) as exc,
    ):
        main(["admin"])
    assert exc.value.code == 1
    output = capsys.readouterr()
    assert "Check database" in output.err
    assert "private connection details" not in output.err
    assert not output.out


@pytest.mark.parametrize(
    "extra",
    [["New-Password9!"], ["--password=New-Password9!"], ["--", "New-Password9!"]],
)
def test_password_arguments_are_rejected_without_echoing_them(extra, capsys):
    # Rejected legacy invocation cannot leak its secret through argparse diagnostics.
    with (
        patch("scripts.reset_password.SessionLocal") as sessions,
        patch("scripts.reset_password.getpass") as prompt,
        pytest.raises(SystemExit) as error,
    ):
        main(["admin", *extra])
    assert error.value.code == 2
    sessions.assert_not_called()
    prompt.assert_not_called()
    output = capsys.readouterr()
    assert "New-Password9!" not in output.out + output.err
    assert "hidden prompt" in output.err


def test_recovery_refuses_visible_password_input(capsys):
    # Non-terminal fallback must fail before reading or saving any credential.
    import warnings

    def unprotected_prompt(_message):
        warnings.warn("Cannot control echo", GetPassWarning, stacklevel=2)
        pytest.fail("Unsafe input was read")

    with (
        patch("scripts.reset_password.getpass", side_effect=unprotected_prompt),
        patch("scripts.reset_password.SessionLocal") as sessions,
        pytest.raises(SystemExit) as error,
    ):
        main(["admin"])
    assert error.value.code == 1
    sessions.assert_not_called()
    assert "terminal with hidden" in capsys.readouterr().err
