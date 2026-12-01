"""Run from ClipCascade_Desktop/src/:
    python3 -m unittest tests.test_request_manager -v
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.request_manager import RequestManager


def _manager():
    config = MagicMock()
    config.data = {
        "server_url": "http://retsomac-mini.invalid:8080",
        "username": "u",
        "password": "p",
        "ssl_ca_bundle": "",
    }
    return RequestManager(config)


class TestLoginUnreachable(unittest.TestCase):
    def test_unresolvable_server_marks_login_unreachable(self):
        manager = _manager()
        with patch("utils.request_manager.requests.Session") as session:
            session.return_value.get.side_effect = requests.exceptions.ConnectionError(
                "Failed to resolve 'retsomac-mini.invalid'"
            )
            ok, _, cookie = manager.login()
        self.assertFalse(ok)
        self.assertIsNone(cookie)
        self.assertTrue(manager.last_login_unreachable)

    def test_timeout_marks_login_unreachable(self):
        manager = _manager()
        with patch("utils.request_manager.requests.Session") as session:
            session.return_value.get.side_effect = requests.exceptions.ConnectTimeout()
            manager.login()
        self.assertTrue(manager.last_login_unreachable)

    def test_rejected_credentials_are_not_unreachable(self):
        manager = _manager()
        manager.last_login_unreachable = True
        page = MagicMock(status_code=200, text='<input name="_csrf" value="t">')
        rejected = MagicMock(status_code=200, text="Bad credentials")
        with patch("utils.request_manager.requests.Session") as session:
            session.return_value.get.return_value = page
            session.return_value.post.return_value = rejected
            ok, _, _ = manager.login()
        self.assertFalse(ok)
        self.assertFalse(manager.last_login_unreachable)


if __name__ == "__main__":
    unittest.main()
