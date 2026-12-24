"""Phase 7 on the server: presence (who has which page open, shown only for pages on main) and
the conditional writes the offline queue sends (only onto the version they were made from)."""

import time
import unittest
from unittest import mock
from urllib.parse import quote

from app.server import presence as presence_mod
from app.server.events import encode
from app.server.site import blob_id
from app.tests import test_gitcore
from app.tests.test_gitcore import EventReader, put


def pres(c, path, pid="page0000ann1", **kw):
    return c.post("/api/presence", {"pid": pid, "path": path, **kw})


class PresenceRateTest(unittest.TestCase):
    """Broadcasts are grouped: their number doesn't grow with the number of people."""

    def setUp(self):
        self.sent = []  # (account, what it shows after each event)
        self.events = {}
        self.lookups = 0

        def publish(account, kind, data):
            """As presence.js does it: each event is one more than the last, and changes what is shown."""
            was = self.events.setdefault(account, [])
            if was:
                self.assertEqual(data["n"], was[-1]["n"] + 1)
            was.append(data)
            people = next((v for a, v in reversed(self.sent) if a == account), [])[:]
            for g in data["gone"]:
                if g in people:  # not when it came before this account's first event
                    people.remove(g)
            self.sent.append((account, sorted(people + data["add"], key=lambda p: (p["path"], p["name"]))))

        class Events:
            pass
        Events.publish = staticmethod(publish)

        def on_main():
            self.lookups += 1
            return {"a.md", "b.md"}

        self.p = presence_mod.Presence(Events, on_main, 0)

    def wait_for(self, account, people):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            last = [v for a, v in list(self.sent) if a == account][-1:]
            if last == [people]:
                return
            time.sleep(0.01)
        self.fail(f"{account} was never told {people}: {self.sent}")

    def test_a_crowd_arriving(self):
        with mock.patch.object(self.p, "every", 0.3), mock.patch.object(self.p, "_broadcast", wraps=self.p._broadcast) as b:
            t = time.monotonic()
            for i in range(200):
                self.p.update(f"u{i:03}", f"U{i:03}", "page00000001", "a.md")
            took = time.monotonic() - t
            self.wait_for("u000", [{"name": f"U{i:03}", "path": "a.md"} for i in range(1, 200)])
            self.assertLessEqual(b.call_count, 2 + took / 0.3)
            self.assertLessEqual(self.lookups, 2 + took / 0.3)

    def test_the_last_change_always_arrives(self):
        with mock.patch.object(self.p, "every", 0.2):
            self.p.update("ann", "Ann", "page00000001", None)
            self.p.update("bo", "Bo", "page00000002", "a.md")
            self.assertEqual(self.p.update("ann", "Ann", "page00000001", "b.md").keys(), {"n", "people"}, "the answer never waits")
            self.wait_for("ann", [{"name": "Bo", "path": "a.md"}])
            self.p.update("bo", "Bo", "page00000002", "b.md")
            self.wait_for("ann", [{"name": "Bo", "path": "b.md"}])
            self.p.leave("bo")
            self.wait_for("ann", [])

    def test_heartbeats_without_news_are_quiet(self):
        with mock.patch.object(self.p, "every", 0):
            self.p.update("ann", "Ann", "page00000001", "a.md")
            with mock.patch.object(self.p, "_broadcast") as b:
                self.p.update("ann", "Ann", "page00000001", "a.md")
                b.assert_not_called()
                with mock.patch.object(presence_mod, "RECHECK", 0):  # now and then main is looked at again
                    self.p.update("ann", "Ann", "page00000001", "a.md")
                b.assert_called_once()

    def test_a_change_goes_out_as_the_change_alone(self):
        with mock.patch.object(self.p, "every", 0):
            for i in range(20):
                self.p.update(f"u{i:02}", f"U{i:02}", "page00000001", "a.md")
            full = self.p.update("u00", "U00", "page00000001", "a.md")
            self.assertEqual([p["name"] for p in full["people"]], [f"U{i:02}" for i in range(1, 20)])
            self.assertEqual(self.p.update("u00", "U00", "page00000001", "a.md", full["n"]), {"n": full["n"]}, "nothing new")
            self.events.clear()
            self.p.update("u07", "U07", "page00000001", "b.md")
            self.assertEqual(len(self.events), 20)
            self.assertEqual(self.events["u00"], [{"n": full["n"] + 1, "add": [{"name": "U07", "path": "b.md"}], "gone": [{"name": "U07", "path": "a.md"}]}])
            self.assertEqual(self.events["u07"], [{"n": full["n"] + 1, "add": [], "gone": []}], "your own page is not shown, but counts")
            missed = self.p.update("u00", "U00", "page00000001", "a.md", full["n"])
            self.assertIn({"name": "U07", "path": "b.md"}, missed["people"], "one behind: the whole list")
            self.assertNotIn("account", str(missed))

    def test_many_are_told_a_few_at_a_time(self):
        for i in range(60):
            self.p.update(f"u{i:02}", f"U{i:02}", "page00000001", "a.md")
        self.wait_for("u00", [{"name": f"U{i:02}", "path": "a.md"} for i in range(1, 60)])
        time.sleep(0.2)
        self.first_events = {a: sent[-1] for a, sent in self.events.items()}
        self.events.clear()
        with mock.patch.object(presence_mod, "PAUSE", 0.2):
            t = time.monotonic()
            self.p.update("u07", "U07", "page00000001", "b.md")
            self.assertLess(time.monotonic() - t, 0.15, "whoever brings the change does not wait")
            time.sleep(0.1)
            self.assertLessEqual(len(self.events), 20)
            time.sleep(0.6)
        self.assertEqual(len(self.events), 60)
        shared = self.events["u00"][0]
        self.assertIs(shared, self.events["u01"][0])
        self.assertEqual(encode("presence", shared), encode("presence", dict(shared)), "written once, and the same")
        self.assertEqual(self.events["u07"][0]["add"], [])
        for sent in (self.events["u07"][0], self.first_events["u33"]):  # without themselves
            self.assertEqual(encode("presence", sent), encode("presence", dict(sent)))

    def test_a_failed_broadcast_does_not_stop_the_next(self):
        with mock.patch.object(self.p, "every", 0.05):
            self.p.update("ann", "Ann", "page00000001", None)
            with mock.patch.object(self.p, "_broadcast_now", side_effect=OSError), self.assertLogs("docs-editor", "WARNING"):
                self.p.leave("nobody")
                time.sleep(0.3)
            self.p.update("bo", "Bo", "page00000002", "a.md")
            self.wait_for("ann", [{"name": "Bo", "path": "a.md"}])


class PresenceTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.publish_upstream

    def test_others_see_name_and_path_only_for_pages_on_main(self):
        self.publish_upstream({"guide.md": b"# Guide\n"})
        a, b = self.register("ann"), self.register("bo")
        put(a, "secret-plan.md", b"# Not published\n")
        st, _, body = pres(a, "guide.md")
        self.assertEqual((st, body["people"]), (200, []), "nobody else yet; your own page is not listed")
        ev = EventReader(self.run_.port, b.cookie)
        st, _, body = pres(b, "guide.md", "page0000bo01")
        ann = [{"name": "Ann", "path": "guide.md"}]
        self.assertEqual(body["people"], ann)

        def until(**want):
            while True:  # Bo's own arrival is an event too, without his page
                _, data = ev.next("presence")
                self.assertNotIn("secret", str(data))
                if {k: data[k] for k in want} == want:
                    return
        pres(a, "secret-plan.md")
        until(add=[], gone=ann)
        self.assertEqual(pres(b, "guide.md", "page0000bo01")[2]["people"], [], "a page only in Ann's draft is not announced")
        pres(a, "guide.md")
        until(add=ann, gone=[])
        pres(a, None, gone=True)
        until(add=[], gone=ann)
        ev.close()

    def test_pages_not_heard_from_expire(self):
        self.publish_upstream({"guide.md": b"# Guide\n"})
        a, b = self.register("ann"), self.register("bo")
        pres(a, "guide.md")
        self.assertEqual(len(pres(b, "guide.md", "page0000bo01")[2]["people"]), 1)
        later = presence_mod.time.monotonic() + presence_mod.EXPIRE + 1
        with mock.patch.object(presence_mod.time, "monotonic", return_value=later):
            self.app.presence.prune()
            self.app.presence._broadcast()
            self.assertEqual(pres(b, "guide.md", "page0000bo01")[2]["people"], [])

    def test_requests_are_checked(self):
        a = self.register("ann")
        self.assertEqual(pres(a, "guide.md", pid="x")[0], 400)
        self.assertEqual(pres(a, 5)[0], 400)
        self.assertEqual(pres(a, "a" * 600)[0], 400)
        c = self.run_.client()
        self.assertIn(c.post("/api/presence", {"pid": "page0000ann1", "path": "guide.md"})[0], (401, 403))


class ConditionalWriteTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register = test_gitcore.HostedGitTest.register

    def put_on(self, c, path, data, base):
        return c.request("PUT", f"/api/fs/file?path={quote(path)}&base={base}", data, headers={"Content-Type": "application/octet-stream"})

    def test_written_only_onto_its_base(self):
        a = self.register("ann")
        st, _, w = put(a, "page.md", b"# One\n")
        self.assertEqual(w["blob"], blob_id(b"# One\n"))
        st, hdrs, _ = a.get("/api/fs/file?path=page.md", raw=True)
        self.assertEqual(hdrs["x-blob"], w["blob"], "reads say which version they are")
        st, _, w2 = self.put_on(a, "page.md", b"# One\n\nOffline.\n", w["blob"])
        self.assertEqual(st, 200, w2)
        # Another window saved meanwhile: the queued write is refused, with the page as it is now.
        put(a, "page.md", b"# One, renamed\n\nOffline.\n")
        st, _, body = self.put_on(a, "page.md", b"# One\n\nOffline, more.\n", w2["blob"])
        self.assertEqual(st, 409)
        self.assertEqual((body["text"], body["blob"]), ("# One, renamed\n\nOffline.\n", blob_id(b"# One, renamed\n\nOffline.\n")))
        self.assertEqual(a.get("/api/fs/file?path=page.md", raw=True)[2], b"# One, renamed\n\nOffline.\n", "nothing written")

    def test_new_files(self):
        a = self.register("ann")
        self.assertEqual(self.put_on(a, "new.md", b"# New\n", "none")[0], 200, "created where there was none")
        st, _, body = self.put_on(a, "new.md", b"# Other\n", "none")
        self.assertEqual((st, body["text"]), (409, "# New\n"), "someone made it meanwhile")
        self.assertEqual(self.put_on(a, "x.md", b"x", "nothex")[0], 400)
        self.assertEqual(self.put_on(a, "../x.md", b"x", "none")[0], 400)


class TemplatesFolderTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register = test_gitcore.HostedGitTest.register

    def test_no_readme_in_the_templates_folder(self):
        a = self.register("ann")
        self.assertEqual(a.get("/api/config")[2]["templates"], "templates")
        self.assertEqual(a.post("/api/fs/mkdir", {"path": "templates"})[2], {"ok": True, "readme": False})
        self.assertEqual(a.post("/api/fs/mkdir", {"path": "daily"})[2], {"ok": True, "readme": True})
