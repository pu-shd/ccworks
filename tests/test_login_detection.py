"""`session login` without a terminal detects sign-in instead of reading ENTER.

Run from an agent's shell or Claude Code's `!` prefix, stdin is not a TTY and
reads EOF at once. The login prompt took that EOF as "cancelled" and closed the
browser before anyone could sign in. These tests drive the wait with fake
pages, so no browser or network is involved.
"""

import os
import time
import unittest
from contextlib import contextmanager, redirect_stderr
from io import StringIO
from unittest.mock import MagicMock, patch

from ccworks import browser_client
from ccworks.browser_client import ConcurBrowserClient, login_timeout_seconds

BASE = "https://us2.concursolutions.com"
JWT = {"name": "JWT", "domain": ".concursolutions.com", "expires": -1}


class FakeBrowser:
    """A page/context pair that steps through (url, cookies) states.

    Each page.wait_for_timeout advances one state and the fake clock, which
    stands in for the user moving through SSO and MFA. ``probe_urls`` gives,
    per state, where a newly opened tab on the expense dashboard ends up;
    by default it lands on the dashboard itself.
    """

    def __init__(self, states, closes_at=None, probe_urls=None):
        self.states = states
        self.probe_urls = probe_urls
        self.step = 0
        self.now = 0.0
        self.closes_at = closes_at
        self.page = MagicMock()
        self.probe = MagicMock()
        self.context = MagicMock()
        type(self.page).url = property(lambda _: self._state()[0])
        type(self.probe).url = property(lambda _: self._probe_url())
        self.page.wait_for_timeout.side_effect = self._advance
        self.context.cookies.side_effect = self._cookies
        self.context.new_page.return_value = self.probe

    def _state(self):
        return self.states[min(self.step, len(self.states) - 1)]

    def _probe_url(self):
        if self.probe_urls is None:
            return f"{BASE}/nui/expense"
        return self.probe_urls[min(self.step, len(self.probe_urls) - 1)]

    def _advance(self, ms):
        self.now += ms / 1000
        self.step += 1

    def _cookies(self):
        if self.closes_at is not None and self.step >= self.closes_at:
            raise RuntimeError("Target page, context or browser has been closed")
        return self._state()[1]

    def clock(self):
        return self.now


def _client():
    client = ConcurBrowserClient.__new__(ConcurBrowserClient)
    client.base_url = BASE
    return client


class TestSignInDetection(unittest.TestCase):
    def wait(self, fake, timeout=60.0):
        with redirect_stderr(StringIO()):
            return _client()._wait_for_signed_in(
                fake.page, fake.context, timeout, clock=fake.clock
            )

    def test_waits_through_sso_and_for_the_jwt_before_confirming(self):
        """Confirming on the SSO page, or before the JWT landed, failed verification."""
        fake = FakeBrowser(
            [
                ("https://idp.example.edu/login", [JWT]),
                (f"{BASE}/nui/signin", [JWT]),
                (f"{BASE}/home", []),
                (f"{BASE}/home", [JWT]),
            ]
        )
        self.assertTrue(self.wait(fake))
        self.assertEqual(4, fake.step)  # three polls, then the settle pause

    def test_a_regional_concur_host_counts_as_concur(self):
        """Live Concur lands on us2.concursolutions.com, not the www base URL.

        An exact host match never fired, so the login waited out its timeout
        on an account that had signed in.
        """
        fake = FakeBrowser(
            [
                ("https://idp.example.edu/login", []),
                ("https://us2.concursolutions.com/nui/expense", [JWT]),
            ]
        )
        with redirect_stderr(StringIO()):
            client = _client()
            client.base_url = "https://www.concursolutions.com"
            self.assertTrue(
                client._wait_for_signed_in(
                    fake.page, fake.context, 60.0, clock=fake.clock
                )
            )

    def test_a_lookalike_host_is_not_concur(self):
        fake = FakeBrowser([("https://concursolutions.com.example.net/home", [JWT])])
        with redirect_stderr(StringIO()):
            client = _client()
            client.base_url = "https://www.concursolutions.com"
            self.assertFalse(
                client._wait_for_signed_in(
                    fake.page, fake.context, 10.0, clock=fake.clock
                )
            )

    def test_waits_until_the_dashboard_loads_with_the_session(self):
        """A JWT on a Concur page came too early: the captured session was
        then sent to the login page by the headless verification."""
        fake = FakeBrowser(
            [(f"{BASE}/home", [JWT])] * 3,
            probe_urls=[
                f"{BASE}/nui/signin",
                f"{BASE}/nui/signin",
                f"{BASE}/nui/expense",
            ],
        )
        self.assertTrue(self.wait(fake))
        self.assertEqual(3, fake.context.new_page.call_count)
        self.assertEqual(3, fake.probe.close.call_count)

    def test_an_expired_jwt_is_not_a_sign_in(self):
        stale = dict(JWT, expires=time.time() - 60)
        fake = FakeBrowser([(f"{BASE}/home", [stale])])
        self.assertFalse(self.wait(fake, timeout=10))

    def test_timeout_returns_false(self):
        fake = FakeBrowser([("https://idp.example.edu/login", [])])
        self.assertFalse(self.wait(fake, timeout=10))
        self.assertGreaterEqual(fake.now, 10)

    def test_closing_the_browser_cancels(self):
        fake = FakeBrowser([("https://idp.example.edu/login", [])], closes_at=2)
        self.assertFalse(self.wait(fake))


class TestHeadedLoginWithoutTerminal(unittest.TestCase):
    def _run(self, fake, stdin, env=None):
        client = _client()
        client.session_file = os.devnull
        launch = MagicMock()
        browser = launch.launch.return_value
        browser.new_context.return_value = fake.context
        pages = iter([fake.page])
        fake.context.new_page.side_effect = lambda: next(pages, fake.probe)
        fake.context.storage_state.return_value = {"cookies": [JWT]}
        client.browser_launch = launch

        @contextmanager
        def driver():
            yield MagicMock()

        @contextmanager
        def lock():
            yield

        client._driver = driver
        client._session_lock = lock
        real_wait = client._wait_for_signed_in
        client._wait_for_signed_in = lambda page, context, timeout: real_wait(
            page, context, timeout, clock=fake.clock
        )
        with (
            patch("sys.stdin", stdin),
            patch.dict(os.environ, env or {}, clear=False),
            patch("ccworks.safari_login._require_auth_state"),
            patch.object(browser_client, "save_state_atomically") as save,
            redirect_stderr(StringIO()),
        ):
            client.run_headed_login()
        return launch, save

    def test_eof_stdin_no_longer_cancels_the_login(self):
        """The reported failure: `! ccworks session login` closed at once."""
        fake = FakeBrowser(
            [("https://idp.example.edu/login", []), (f"{BASE}/home", [JWT])]
        )
        _, save = self._run(fake, StringIO(""))
        save.assert_called_once()
        fake.page.wait_for_timeout.assert_called()

    def test_invalid_timeout_fails_before_a_browser_opens(self):
        fake = FakeBrowser([(f"{BASE}/home", [JWT])])
        with self.assertRaises(ValueError):
            self._run(fake, StringIO(""), env={"CCWORKS_LOGIN_TIMEOUT_SECONDS": "soon"})

    def test_terminal_users_still_confirm_with_enter(self):
        tty = MagicMock()
        tty.isatty.return_value = True
        tty.readline.return_value = "\n"
        fake = FakeBrowser([(f"{BASE}/home", [JWT])])
        with patch.object(ConcurBrowserClient, "_saved_jwt_expiry", return_value=None):
            _, save = self._run(fake, tty)
        tty.readline.assert_called_once()
        save.assert_called_once()
        fake.page.wait_for_timeout.assert_not_called()


class TestLoginTimeoutSetting(unittest.TestCase):
    def test_default_and_override(self):
        with patch.dict(os.environ, {"CCWORKS_LOGIN_TIMEOUT_SECONDS": ""}):
            self.assertEqual(900.0, login_timeout_seconds())
        with patch.dict(os.environ, {"CCWORKS_LOGIN_TIMEOUT_SECONDS": "120"}):
            self.assertEqual(120.0, login_timeout_seconds())

    def test_invalid_values_are_rejected(self):
        for raw in ("soon", "0", "-5", "nan", "inf"):
            with (
                self.subTest(raw=raw),
                patch.dict(os.environ, {"CCWORKS_LOGIN_TIMEOUT_SECONDS": raw}),
            ):
                with self.assertRaises(ValueError):
                    login_timeout_seconds()


class TestHeadlessFailureWording(unittest.TestCase):
    def test_the_failed_check_is_named_in_fixed_words(self):
        """The failure used to hide which check failed, so a too-early
        confirmation looked the same as a network fault."""
        from ccworks.safari_login import HEADLESS_FAILURE, headless_failure_message

        self.assertEqual(
            f"{HEADLESS_FAILURE}: Concur redirected to its login page",
            headless_failure_message(
                "Session has expired or credentials have been invalidated "
                "(redirected to login page)."
            ),
        )
        self.assertEqual(
            f"{HEADLESS_FAILURE}: a browser or network error",
            headless_failure_message(
                "Network or browser error while checking status: "
                "net::ERR at https://x/?token=secret"
            ),
        )
        self.assertNotIn("secret", headless_failure_message("token=secret"))
        self.assertEqual(HEADLESS_FAILURE, headless_failure_message(None))


if __name__ == "__main__":
    unittest.main()
