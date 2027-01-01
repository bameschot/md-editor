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
        # And with P, but without the server key (server.key_file), still nothing; with it, the token.
        masked = xor(xor(util.b64d(rec["C"]), s), p)
        self.assertNotIn(TOKEN.encode(), bytes(masked))
        self.assertEqual(decode(xor(masked, self.store._mask("github-1", util.b64d(rec["salt"])))), TOKEN)

    def test_another_server_key_opens_nothing(self):
        uk, _ = self.store.put("github-1", TOKEN)
        p, s = self.store.share(uk)
        other = TokenStore(self.tmp.name, os.urandom(32))
        self.assertIsNone(other.token("github-1", s, p))
        path = os.path.join(self.tmp.name, "tokens", "github-1.json")
        rec = util.read_json(path)
        # Not only because the HMAC is checked: one who leaves that out gets nothing readable.
        opened = bytes(xor(xor(util.b64d(rec["C"]), other._mask("github-1", util.b64d(rec["salt"]))), uk))
        self.assertNotIn(TOKEN[:8].encode(), opened)

    def test_every_record_has_a_salt_of_its_own(self):
        salts = set()
        for i in range(20):
            self.store.put("github-1", TOKEN + str(i))
            salts.add(util.read_json(os.path.join(self.tmp.name, "tokens", "github-1.json"))["salt"])
        self.assertEqual(len(salts), 20)

    def test_hkdf_expand(self):
        """RFC 5869, test cases 1 and 2."""
        prk = bytes.fromhex("077709362c2e32df0ddc3f0dc47bba6390b6c73bb50f9c3122ec844ad7c2b3e5")
        okm = "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"
        self.assertEqual(tokenstore.expand(prk, bytes(range(0xf0, 0xfa)), 42).hex(), okm)
        prk = bytes.fromhex("06a6b88c5853361a06104c9ceb35b45cef760014904671014a193f40c15fc244")
        okm = ("b11e398dc80327a1c8e7f78c596a49344f012eda2d4efad8a050cc4c19afa97c59045a99cac7827271cb41c65e590e09da3275600c2f09b8367793a9aca3db71"
               "cc30c58179ec3e87c14c01d5c1f3434f1d87")
        self.assertEqual(tokenstore.expand(prk, bytes(range(0xb0, 0x100)), 82).hex(), okm)

    def test_records_of_version_1_go_on(self):
        """As an older server wrote them: the sessions from then still open the token after upgrade()."""
        uk = os.urandom(PAD)
        c, tag = bytes(xor(encode(TOKEN), uk)), tokenstore.mac(self.key, "uk", 1, "github-1", uk)
        path = os.path.join(self.tmp.name, "tokens", "github-1.json")
        old = {"v": 1, "C": util.b64e(c), "tag": tag, "mac": tokenstore.mac(self.key, "C", 1, "github-1", c, tag)}
        util.write_json(path, old)
        util.write_json(path.replace("github-1", "github-2"), old)  # copied there by someone: not upgraded
        p, s = self.store.share(uk)
        self.assertIsNone(self.store.token("github-1", s, p))
        self.assertEqual(self.store.upgrade(), 1)
        self.assertEqual(self.store.token("github-1", s, p), TOKEN)
        self.assertFalse(self.store.has("github-2"))
        self.assertEqual(self.store.put("github-1", TOKEN)[1], False, "logging in with the same token keeps the sessions")
        self.assertEqual(self.store.upgrade(), 0)

    def test_a_key_file_of_its_own(self):
        path = os.path.join(self.tmp.name, "elsewhere.key")
        for data in (self.key, self.key.hex().encode(), self.key.hex().encode() + b"\n"):
            with open(path, "wb") as f:
                f.write(data)
            self.assertEqual(load_server_key(self.tmp.name, path), self.key)
        for data in (b"", b"short", self.key + b"\n", b"z" * 64, b"\xff" * 64):
            with open(path, "wb") as f:
                f.write(data)
            with self.assertRaisesRegex(TokenError, "32 random bytes"):
                load_server_key(self.tmp.name, path)
        for bad, said in ((os.path.join(self.tmp.name, "none"), "no file at"), (self.tmp.name, "cannot read")):
            with self.assertRaisesRegex(TokenError, said):
                load_server_key(self.tmp.name, bad)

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
        c = xor(encode("tok"), uk)  # K goes on top of this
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
