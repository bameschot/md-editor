import json
import os
import tempfile
import unittest

from app.server import tokenstore, util
from app.server.tokenstore import PAD, TokenError, TokenStore, decode, encode, load_server_key, xor

TOKEN = "github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789ab"


class TokenStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.key = load_server_key(self.tmp.name)
        self.store = TokenStore(self.tmp.name, self.key)

    def tearDown(self):
        self.tmp.cleanup()

    def test_server_key_is_stable_and_private(self):
        self.assertEqual(load_server_key(self.tmp.name), self.key)
        mode = os.stat(os.path.join(self.tmp.name, "server.key")).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_encode_decode(self):
        self.assertEqual(decode(encode(TOKEN)), TOKEN)
        self.assertEqual(len(encode("x")), PAD)
        for bad in ("", "a b", "x" * 255, None):
            with self.assertRaises(TokenError):
                encode(bad)

    def test_round_trip_through_session_shares(self):
        uk, changed = self.store.put("github-1", TOKEN)
        self.assertTrue(changed)
        p, s = self.store.share(uk)
        self.assertEqual(self.store.token("github-1", s, p), TOKEN)

    def test_no_raw_token_on_disk(self):
        uk, _ = self.store.put("github-1", TOKEN)
        p, s = self.store.share(uk)
        for dirpath, _, files in os.walk(self.tmp.name):
            for f in files:
                with open(os.path.join(dirpath, f), "rb") as fh:
                    data = fh.read()
                self.assertNotIn(TOKEN.encode(), data)
                self.assertNotIn(TOKEN[:20].encode(), data)
        # The disk record and a session share together without P reveal nothing either.
        rec = util.read_json(os.path.join(self.tmp.name, "tokens", "github-1.json"))
        self.assertNotIn(TOKEN.encode(), bytes(xor(util.b64d(rec["C"]), s)))

    def test_same_token_keeps_sessions_new_token_ends_them(self):
        uk1, _ = self.store.put("github-1", TOKEN)
        p, s = self.store.share(uk1)
        uk2, changed = self.store.put("github-1", TOKEN)
        self.assertFalse(changed)
        self.assertEqual(uk1, uk2)
        self.assertEqual(self.store.token("github-1", s, p), TOKEN)
        _, changed = self.store.put("github-1", TOKEN + "x")
        self.assertTrue(changed)
        self.assertIsNone(self.store.token("github-1", s, p), "an old session must not unlock the new token")

    def test_one_record_per_account(self):
        self.store.put("github-1", TOKEN)
        self.store.put("github-1", TOKEN + "y")
        self.assertEqual(self.store.accounts(), ["github-1"])

    def test_tampering_is_detected(self):
        uk, _ = self.store.put("github-1", TOKEN)
        p, s = self.store.share(uk)
        path = os.path.join(self.tmp.name, "tokens", "github-1.json")
        rec = util.read_json(path)
        c = bytearray(util.b64d(rec["C"]))
        c[5] ^= 1
        rec["C"] = util.b64e(bytes(c))
        util.write_json(path, rec)
        self.assertIsNone(self.store.token("github-1", s, p))

    def test_record_bound_to_account(self):
        uk, _ = self.store.put("github-1", TOKEN)
        p, s = self.store.share(uk)
        src = os.path.join(self.tmp.name, "tokens", "github-1.json")
        with open(src, "rb") as f:
            data = f.read()
        util.atomic_write(os.path.join(self.tmp.name, "tokens", "github-2.json"), data)
        self.assertIsNone(self.store.token("github-2", s, p), "a record copied to another account must not open")

    def test_wrong_pad_gives_nothing(self):
        uk, _ = self.store.put("github-1", TOKEN)
        p, s = self.store.share(uk)
        p2, _ = self.store.share(uk)
        self.assertIsNone(self.store.token("github-1", s, p2))
        self.assertIsNone(self.store.token("github-1", s, p[:-1]))

    def test_pads_are_never_reused(self):
        uk, _ = self.store.put("github-1", TOKEN)
        pads = {self.store.share(uk)[0] for _ in range(50)}
        self.assertEqual(len(pads), 50)

    def test_vector(self):
        """The worked example in app/docs/security/token-store.md."""
        uk = bytes(range(256))
        c = xor(encode("tok"), uk)
        self.assertEqual(bytes(c[:8]).hex(), "0002766c6f050607")
        p = bytes(255 - i for i in range(256))
        s = xor(uk, p)
        self.assertEqual(bytes(s), b"\xff" * 256)
        self.assertEqual(decode(xor(c, xor(s, p))), "tok")

    def test_bad_account_names(self):
        with self.assertRaises(TokenError):
            self.store.put("../x", TOKEN)

    def test_mac_parts_are_unambiguous(self):
        self.assertNotEqual(tokenstore.mac(self.key, "l", "ab", "c"), tokenstore.mac(self.key, "l", "a", "bc"))


if __name__ == "__main__":
    unittest.main()
