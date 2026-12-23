import os
import tempfile
import unittest
from unittest import mock

from app.server import util
from app.server.accounts import AccountError, Accounts
from app.server.sessions import SessionStore
from app.server.tokenstore import TokenStore, load_server_key


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        key = load_server_key(self.tmp.name)
        self.tokens = TokenStore(self.tmp.name, key)
        self.store = SessionStore(self.tmp.name, key, idle_s=3600, max_s=86400)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_lookup_delete(self):
        cookie, s = self.store.create("server-ab12", "editor", {"login": "ann"})
        got = self.store.lookup(cookie)
        self.assertEqual((got.account, got.role, got.info["login"]), ("server-ab12", "editor", "ann"))
        self.store.delete(s.id)
        self.assertIsNone(self.store.lookup(cookie))

    def test_disk_names_are_hashes_not_session_ids(self):
        cookie, s = self.store.create("server-ab12", "editor", {})
        sid = util.b64d(cookie)[:32]
        names = os.listdir(os.path.join(self.tmp.name, "sessions"))
        self.assertEqual(names, [s.id + ".json"])
        self.assertNotIn(sid.hex(), names[0])

    def test_role_tampering_is_rejected(self):
        cookie, s = self.store.create("github-7", "viewer", {})
        path = os.path.join(self.tmp.name, "sessions", s.id + ".json")
        rec = util.read_json(path)
        rec["role"] = "editor"
        util.write_json(path, rec)
        self.assertIsNone(self.store.lookup(cookie))

    def test_account_swap_is_rejected(self):
        cookie, s = self.store.create("github-7", "editor", {})
        path = os.path.join(self.tmp.name, "sessions", s.id + ".json")
        rec = util.read_json(path)
        rec["account"] = "github-8"
        util.write_json(path, rec)
        self.assertIsNone(self.store.lookup(cookie))

    def test_garbage_cookies(self):
        for c in (None, "", "x", "!!!", "a" * 2000, util.b64e(b"\0" * 32), util.b64e(b"\0" * 40)):
            self.assertIsNone(self.store.lookup(c))

    def test_token_session_needs_its_pad(self):
        uk, _ = self.tokens.put("github-7", "tok_abcdefghijkl")
        cookie, s = self.store.create("github-7", "editor", {}, self.tokens.share(uk))
        raw = util.b64d(cookie)
        self.assertIsNone(self.store.lookup(util.b64e(raw[:32])), "a token session without its pad is invalid")
        got = self.store.lookup(cookie)
        self.assertEqual(self.tokens.token("github-7", got.s, got.p), "tok_abcdefghijkl")

    def test_pads_do_not_cross_users(self):
        uk_a, _ = self.tokens.put("github-1", "token_of_user_a_123")
        uk_b, _ = self.tokens.put("github-2", "token_of_user_b_456")
        ca, _ = self.store.create("github-1", "editor", {}, self.tokens.share(uk_a))
        cb, _ = self.store.create("github-2", "editor", {}, self.tokens.share(uk_b))
        sa, sb = self.store.lookup(ca), self.store.lookup(cb)
        self.assertIsNone(self.tokens.token("github-1", sa.s, sb.p))
        self.assertIsNone(self.tokens.token("github-2", sb.s, sa.p))
        self.assertIsNone(self.tokens.token("github-2", sa.s, sa.p))

    def test_idle_and_absolute_expiry(self):
        cookie, _ = self.store.create("server-ab12", "editor", {})
        t = util.now()
        with mock.patch("app.server.util.now", return_value=t + 3601):
            self.assertIsNone(self.store.lookup(cookie))
        cookie, _ = self.store.create("server-ab12", "editor", {})
        with mock.patch("app.server.util.now", return_value=t + 86401):
            self.assertIsNone(self.store.lookup(cookie))

    def test_delete_account_keeps_others(self):
        c1, s1 = self.store.create("server-a1", "editor", {})
        c2, _ = self.store.create("server-a1", "editor", {})
        c3, _ = self.store.create("server-b2", "editor", {})
        self.assertEqual(self.store.delete_account("server-a1", keep=s1.id), 1)
        self.assertIsNotNone(self.store.lookup(c1))
        self.assertIsNone(self.store.lookup(c2))
        self.assertIsNotNone(self.store.lookup(c3))


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.acc = Accounts(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_invite_is_single_use(self):
        code = self.acc.create_invite()
        claim = self.acc.claim_invite(code.lower())
        self.assertIsNotNone(claim)
        self.assertIsNone(self.acc.claim_invite(code))
        self.acc.release_invite(claim, used=False)
        claim = self.acc.claim_invite(code)
        self.assertIsNotNone(claim)
        self.acc.release_invite(claim, used=True)
        self.assertIsNone(self.acc.claim_invite(code))

    def test_expired_invite(self):
        code = self.acc.create_invite(hours=0)
        with mock.patch("app.server.util.now", return_value=util.now() + 10):
            self.assertIsNone(self.acc.claim_invite(code))

    def test_invite_not_stored_in_plain(self):
        code = self.acc.create_invite()
        for name in os.listdir(os.path.join(self.tmp.name, "invites")):
            self.assertNotIn(code, name)

    def test_access_key(self):
        key = self.acc.issue_key("server-ab12")
        self.assertEqual(self.acc.login_key(key), "server-ab12")
        self.assertIsNone(self.acc.login_key(key[:-1] + ("A" if key[-1] != "A" else "B")))
        self.acc.delete("server-ab12")
        self.assertIsNone(self.acc.login_key(key))

    def test_secret(self):
        with self.assertRaises(AccountError):
            self.acc.set_secret("server-ab12", "too short")
        self.acc.set_secret("server-ab12", "correct horse battery staple")
        self.assertTrue(self.acc.login_secret("server-ab12", "correct horse battery staple"))
        self.assertFalse(self.acc.login_secret("server-ab12", "correct horse battery stapler"))
        self.assertFalse(self.acc.login_secret("server-zz99", "correct horse battery staple"))
        self.assertFalse(self.acc.login_secret(None, "correct horse battery staple"))


if __name__ == "__main__":
    unittest.main()
