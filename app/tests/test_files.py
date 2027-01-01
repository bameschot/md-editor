import os
import unittest
from unittest import mock

from app.server.files import TRASH_NAME, FileError, Tree, blob_id, check_path, image_type
from app.server.locks import FileLock
from app.tests.support import tempdir

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


class PathTest(unittest.TestCase):
    def test_good_paths(self):
        for p in ("a.md", "Guide/Setup notes.md", "assets/x.png", ".trash/a.md", "ünïcode/文档.md", "Note: git.md", "a:b/c.md", "a\u200db.md"):
            self.assertTrue(check_path(p))

    def test_refused_paths(self):
        bad = ["", "/etc/passwd", "../x.md", "a/../../x.md", "a//b.md", "./a.md", "a\\b.md", "a\0.md", "-rf.md", "a/-x/b.md",
               ".git/config", "x/.git/config", ".GIT/config", ".git./config", ".git /config", "GIT~1/config",
               ".g\u200cit/x.md", "\ufeff.git", "a/.GIT\u206a /x.md", ".git::$INDEX_ALLOCATION/x.md", ".git:x.md", ".docs-editor:x/a.md",
               ".docs-editor/users.json", ".Docs-Editor/users.json", "a\nb.md", "x" * 1100]
        for p in bad:
            with self.assertRaises(FileError, msg=repr(p)):
                check_path(p)

    def test_image_magic(self):
        self.assertEqual(image_type(PNG), "image/png")
        self.assertIsNone(image_type(b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"))


class TreeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.root = os.path.join(self.tmp.name, "work")
        os.makedirs(os.path.join(self.root, ".git"))
        self.outside = os.path.join(self.tmp.name, "secret.md")
        with open(self.outside, "w") as f:
            f.write("outside")
        self.t = Tree(self.root, FileLock(None, reentrant=True))

    def tearDown(self):
        self.tmp.cleanup()

    def paths(self):
        return {e["p"]: e["d"] for e in self.t.tree()}

    def test_write_read_list(self):
        m = self.t.write("Guide/Intro.md", "# Hi\n".encode())
        data, mtime, ctype = self.t.read("Guide/Intro.md")
        self.assertEqual((data, mtime, ctype), (b"# Hi\n", m, "text/markdown; charset=utf-8"))
        self.assertEqual(self.paths(), {"Guide": True, "Guide/Intro.md": False, ".trash": True})

    def test_a_listing_with_the_texts(self):
        self.t.write("Guide/Intro.md", "# Hé\r\n".encode())
        self.t.write("assets/x.png", PNG)
        for name, data in (("bom.md", b"\xef\xbb\xbf# B\n"), ("bad.md", b"\xff\n")):
            with open(os.path.join(self.root, name), "wb") as f:
                f.write(data)
        os.symlink(self.outside, os.path.join(self.root, "link.md"))
        plain, full = self.t.tree(), {e["p"]: e for e in self.t.tree(texts=True)}
        self.assertFalse([e for e in plain if "t" in e])
        self.assertEqual([{k: v for k, v in e.items() if k not in "tb"} for e in full.values()], plain)
        self.assertEqual({p: e["t"] for p, e in full.items() if "t" in e}, {"Guide/Intro.md": "# Hé\r\n"})
        self.assertEqual(full["Guide/Intro.md"]["b"], blob_id("# Hé\r\n".encode()))
        # Past the limit a page comes without its text; smaller ones after it still fit.
        self.t.write("a.md", b"x" * 40)
        with mock.patch("app.server.files.MAX_TEXTS", 20):
            self.assertEqual([e["p"] for e in self.t.tree(texts=True) if "t" in e], ["Guide/Intro.md"])

    def test_content_rules(self):
        with self.assertRaises(FileError):
            self.t.write("x.svg", b"<svg/>")
        with self.assertRaises(FileError):
            self.t.write("x.html", b"<b>")
        with self.assertRaises(FileError):
            self.t.write("x.png", b"<svg/>")
        with self.assertRaises(FileError):
            self.t.write("x.md", b"\xff\xfe bad utf8")
        self.t.write("assets/x.png", PNG)
        self.assertEqual(self.t.read("assets/x.png")[2], "image/png")

    def test_disguised_picture_is_not_served_as_one(self):
        # A file committed with a .png name but other content comes back as plain bytes.
        with open(os.path.join(self.root, "fake.png"), "wb") as f:
            f.write(b"<svg onload=alert(1)>")
        self.assertEqual(self.t.read("fake.png")[2], "application/octet-stream")

    def test_symlinks_never_followed(self):
        os.symlink(self.outside, os.path.join(self.root, "link.md"))
        os.symlink(self.tmp.name, os.path.join(self.root, "linkdir"))
        self.assertNotIn("link.md", self.paths())
        self.assertNotIn("linkdir", self.paths())
        for p in ("link.md", "linkdir/secret.md"):
            with self.assertRaises(FileError):
                self.t.read(p)
        with self.assertRaises(FileError):
            self.t.write("linkdir/new.md", b"x")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "new.md")))
        with self.assertRaises(FileError):
            self.t.write("link.md", b"overwrite")
        with open(self.outside) as f:
            self.assertEqual(f.read(), "outside")
        self.t.remove("link.md")  # removing the link itself is fine and leaves its target alone
        self.assertTrue(os.path.exists(self.outside))

    def test_git_and_hidden_folders_are_off_limits(self):
        with open(os.path.join(self.root, ".git", "config"), "w") as f:
            f.write("[core]")
        os.makedirs(os.path.join(self.root, ".docs-editor"))
        with open(os.path.join(self.root, ".docs-editor", "users.json"), "w") as f:
            f.write("{}")
        self.assertEqual(self.paths(), {".trash": True})
        for p in (".git/config", ".docs-editor/users.json"):
            for op in (lambda: self.t.read(p), lambda: self.t.write(p, b"x"), lambda: self.t.remove(p)):
                with self.assertRaises(FileError):
                    op()
        with self.assertRaises(FileError):
            self.t.move("a.md", ".docs-editor/users.json")

    def test_trash_lives_outside_the_tracked_files(self):
        self.t.write("a.md", b"text")
        self.t.move("a.md", ".trash/a.md")
        self.assertTrue(os.path.exists(os.path.join(self.root, ".git", TRASH_NAME, "a.md")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "a.md")))
        self.assertIn(".trash/a.md", self.paths())
        self.t.move(".trash/a.md", "back.md")
        self.assertEqual(self.t.read("back.md")[0], b"text")

    def test_move_never_overwrites(self):
        self.t.write("a.md", b"a")
        self.t.write("b.md", b"b")
        with self.assertRaises(FileError):
            self.t.move("a.md", "b.md")
        self.t.move("a.md", "A.md")  # a case-only rename is allowed
        self.assertIn("A.md", self.paths())

    def test_folders(self):
        self.t.mkdir("x/y")
        self.t.write("x/y/z.md", b"z")
        with self.assertRaises(FileError):
            self.t.remove("x")
        self.t.move("x", "w")
        self.assertIn("w/y/z.md", self.paths())
        self.t.remove("w", recursive=True)
        self.assertEqual(self.paths(), {".trash": True})

    def test_write_into_a_file_path_fails(self):
        self.t.write("a.md", b"a")
        with self.assertRaises(FileError):
            self.t.write("a.md/b.md", b"b")


if __name__ == "__main__":
    unittest.main()
