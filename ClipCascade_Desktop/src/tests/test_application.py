"""Unit tests for the saved-credential headless-recovery branch in
Application.authenticate_and_connect (tasks 9.1-9.2).

Run from ClipCascade_Desktop/src/:
    python3 -m unittest tests.test_application -v
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.application import Application
from core.constants import APP_VERSION, RECONNECT_WS_TIMER
from utils.cipher_manager import CipherManager


class TestSavedCredentialLoginWithCipherEnabled(unittest.TestCase):
    """Task 9.2: with cipher_enabled True, a saved-credential re-login must
    reuse the persisted hashed_password cipher key instead of re-deriving it
    from a raw password the client no longer holds."""

    def setUp(self):
        self.app = Application.__new__(Application)
        self.app.config = MagicMock()
        self.app.config.data = {
            "cookie": "stale-cookie",
            "save_password": True,
            "cipher_enabled": True,
            "password": "storeddigest",
            "hashed_password": b"existing-cipher-key",
            "server_mode": "P2S",
            "server_url": "http://127.0.0.1:8080",
        }
        self.app.stomp_manager = MagicMock()
        # First connect (existing-cookie fast path) fails; second connect
        # (after login()) succeeds — driving the saved-credential branch.
        self.app.stomp_manager.connect.side_effect = [
            (False, "invalid cookie"),
            (True, "ok"),
        ]
        self.app.p2p_manager = MagicMock()
        self.app.request_manager = MagicMock()
        self.app.request_manager.login.return_value = (True, "", "new-cookie")
        self.app.request_manager.get_csrf_token.return_value = "csrf"
        self.app.request_manager.get_server_mode.return_value = "P2S"
        self.app.request_manager.maxsize.return_value = 100
        self.app.cipher_manager = MagicMock()

    def test_login_called_with_stored_digest(self):
        self.app.authenticate_and_connect()
        self.app.request_manager.login.assert_called_once()
        self.assertEqual(self.app.config.data["password"], "storeddigest")

    def test_hashed_password_not_re_derived(self):
        self.app.authenticate_and_connect()
        self.app.cipher_manager.hash_password.assert_not_called()
        self.assertEqual(self.app.config.data["hashed_password"], b"existing-cipher-key")


class TestFreshLoginDigestPersistence(unittest.TestCase):
    """Task 9.1: with save_password True, the value persisted to the client
    config's 'password' field is the SHA3-512 hex digest, never the raw
    password — it is hashed in authenticate_and_connect before
    RequestManager.login() sends it."""

    RAW_PASSWORD = "correct horse battery staple"

    def setUp(self):
        self.app = Application.__new__(Application)
        self.app.config = MagicMock()
        self.app.config.data = {
            "cookie": None,
            "save_password": True,
            "cipher_enabled": False,
            "password": "",
            "hashed_password": None,
            "server_mode": "P2S",
            "server_url": "http://127.0.0.1:8080",
        }
        self.app.stomp_manager = MagicMock()
        self.app.stomp_manager.connect.return_value = (True, "ok")
        self.app.p2p_manager = MagicMock()
        self.app.request_manager = MagicMock()
        self.app.request_manager.login.return_value = (True, "", "new-cookie")
        self.app.request_manager.get_csrf_token.return_value = "csrf"
        self.app.request_manager.get_server_mode.return_value = "P2S"
        self.app.request_manager.maxsize.return_value = 100
        self.app.cipher_manager = MagicMock()

    def test_persisted_password_is_sha3_512_digest(self):
        with patch("core.application.LoginForm") as MockLoginForm:
            MockLoginForm.return_value.mainloop.side_effect = (
                lambda: self.app.config.data.__setitem__("password", self.RAW_PASSWORD)
            )
            self.app.authenticate_and_connect()

        expected_digest = CipherManager.string_to_sha3_512_lowercase_hex(self.RAW_PASSWORD)
        self.assertEqual(self.app.config.data["password"], expected_digest)
        self.assertNotEqual(self.app.config.data["password"], self.RAW_PASSWORD)


def _saved_credential_app():
    app = Application.__new__(Application)
    app.config = MagicMock()
    app.config.data = {
        "cookie": {"JSESSIONID": "saved"},
        "save_password": True,
        "cipher_enabled": False,
        "password": "storeddigest",
        "hashed_password": None,
        "server_mode": "P2S",
        "server_url": "http://127.0.0.1:8080",
    }
    app.stomp_manager = MagicMock()
    app.p2p_manager = MagicMock()
    app.request_manager = MagicMock()
    app.request_manager.get_csrf_token.return_value = "csrf"
    app.request_manager.get_server_mode.return_value = "P2S"
    app.request_manager.maxsize.return_value = 100
    app.cipher_manager = MagicMock()
    return app


class TestSavedCredentialLoginWhileServerUnreachable(unittest.TestCase):
    """At boot the server name may not resolve yet. A saved-credential login
    that cannot reach the server is retried every RECONNECT_WS_TIMER seconds,
    with no dialog, because nobody is there to dismiss one."""

    def test_retries_without_dialog_until_server_is_reachable(self):
        app = _saved_credential_app()
        app.stomp_manager.connect.side_effect = [
            (False, "timed out"),
            (True, "ok"),
        ]
        unreachable = []

        def login():
            if len(unreachable) < 2:
                unreachable.append(True)
                app.request_manager.last_login_unreachable = True
                return False, "Failed to resolve", None
            app.request_manager.last_login_unreachable = False
            return True, "", {"JSESSIONID": "new"}

        app.request_manager.login.side_effect = login
        with patch("core.application.CustomDialog") as dialog, patch(
            "core.application.LoginForm"
        ) as form, patch("core.application.time.sleep") as sleep:
            app.authenticate_and_connect()

        dialog.assert_not_called()
        form.assert_not_called()
        self.assertEqual(app.request_manager.login.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(RECONNECT_WS_TIMER)
        self.assertEqual(app.config.data["cookie"], {"JSESSIONID": "new"})

    def test_rejected_saved_credentials_still_show_the_dialog(self):
        app = _saved_credential_app()
        app.stomp_manager.connect.return_value = (False, "rejected")
        app.request_manager.last_login_unreachable = False
        app.request_manager.login.return_value = (False, "Login failed: 401", None)
        with patch("core.application.CustomDialog") as dialog, patch(
            "core.application.LoginForm"
        ) as form, patch("core.application.time.sleep"):
            form.return_value.mainloop.side_effect = SystemExit
            with self.assertRaises(SystemExit):
                app.authenticate_and_connect()

        dialog.assert_called_once()
        self.assertIn("Login failed: 401", dialog.call_args.args[0])


class TestVersionUpdateStatus(unittest.TestCase):
    def test_makes_no_request_and_reports_no_update(self):
        app = Application.__new__(Application)
        with patch("core.application.RequestManager.get") as mock_get:
            result = app.get_version_update_status()

        self.assertEqual(mock_get.call_count, 0)
        self.assertFalse(result[0])
        self.assertEqual(result[2], APP_VERSION)


if __name__ == "__main__":
    unittest.main()
