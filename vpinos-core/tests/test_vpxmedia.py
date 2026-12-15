"""Tests for src/usr/libexec/vpinos/vpinos-vpxmedia, against a fake
VPXMedia server on 127.0.0.1. No network.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
import re
from urllib.parse import parse_qs, quote, unquote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "src", "usr", "libexec", "vpinos", "vpinos-vpxmedia")

KEY = "vpxm_testkey"
TYPES = ["Wheel", "Logo", "GameInfo", "GameHelp", "Audio", "AudioLaunch", "Topper",
         "RealDMD", "RealColorDMD", "Loading", "Other"]


class Fake:
    """The server's state, shared by the handler threads."""

    def __init__(self):
        self.files = {}          # url path -> bytes
        self.scans = {}          # id -> {"status", "scan", "plan", "report"}
        self.plan_items = []     # what the next selected plan holds
        self.key = KEY
        self.requests = []
        self.login_ok = ("bob", "secret")
        self.profiles = {}       # lower-case name -> {"profile", "client_id"}
        self.max_profiles = 10

    def add_file(self, name, data):
        path = "/media/B/" + quote(name)
        self.files[path] = data
        return path


def handler_for(fake, base):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, data, headers=None):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def body(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.headers.get("Content-Encoding") == "gzip":
                import gzip
                raw = gzip.decompress(raw)
            return json.loads(raw) if raw else {}

        def authed(self):
            if self.headers.get("Authorization") != "Bearer " + fake.key:
                self.reply(401, {"error": "bad key"})
                return False
            return True

        def do_GET(self):
            url = urlsplit(self.path)
            path = url.path
            query = parse_qs(url.query)
            fake.requests.append(("GET", path, dict(self.headers)))
            if path.startswith("/media/"):
                data = fake.files.get(path)
                if data is None:
                    self.reply(404, {"error": "no file"})
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/me/key":
                if self.headers.get("Cookie") != "session=ok":
                    self.reply(401, {"error": "not logged in"})
                else:
                    self.reply(200, {"key": fake.key})
                return
            if not self.authed():
                return
            if path == "/api/v1/me":
                self.reply(200, {"user": "bob", "role": "user", "server_version": "t",
                                 "spec_version": "1.3", "formats": [1], "standard_types": TYPES})
            elif path == "/api/v1/profiles":
                self.reply(200, {"profiles": [{"profile": p["profile"]} for p in fake.profiles.values()]})
            elif path == "/api/v1/scans":
                want = (query.get("profile") or [""])[0].lower()
                self.reply(200, {"scans": [{"id": i, "profile": s["profile"], "client_id": "",
                                            "created": 1, "updated": 1, "status": s["status"],
                                            "tables_n": len(s["scan"]["tables"])}
                                           for i, s in reversed(list(fake.scans.items()))
                                           if not want or s["profile"].lower() == want]})
            elif path.endswith("/plan"):
                s = fake.scans.get(path.split("/")[4])
                if not s:
                    self.reply(404, {"error": "no scan"})
                elif s["status"] == "matched":
                    self.reply(409, {"error": "not sent yet"})
                else:
                    self.reply(200, s["plan"])
            elif path.startswith("/api/v1/scans/"):
                sid = path.split("/")[4]
                s = fake.scans[sid]
                tables = [{"folder": "%s/%s" % (t["root"], t["folder"]), "root": t["root"],
                           "name": t["folder"],
                           "match": {"vps_id": "VPS" + t["folder"][:3], "how": "name", "confidence": "high"}}
                          for t in s["scan"]["tables"]]
                self.reply(200, {"scan_id": sid, "status": s["status"], "tables": tables})
            else:
                self.reply(404, {"error": "?"})

        def do_POST(self):
            path = urlsplit(self.path).path
            body = self.body()
            fake.requests.append(("POST", path, dict(self.headers), body))
            if path == "/api/login":
                if (body.get("username"), body.get("password")) == fake.login_ok:
                    self.reply(200, {"ok": True}, {"Set-Cookie": "session=ok; Path=/"})
                else:
                    self.reply(401, {"error": "wrong"})
                return
            if not self.authed():
                return
            if path == "/api/v1/scans":
                name = body.get("profile")
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}", name):
                    self.reply(400, {"error": "profile: required"})
                    return
                known = fake.profiles.get(name.lower())
                if not known and len(fake.profiles) >= fake.max_profiles:
                    self.reply(409, {"error": "this account has 10 profiles"})
                    return
                cid = (body.get("client") or {}).get("id") or ""
                other = bool(known) and known["client_id"] != cid
                known = known or {"profile": name}
                known["client_id"] = cid
                fake.profiles[name.lower()] = known
                sid = "s%d" % (len(fake.scans) + 1)
                fake.scans[sid] = {"status": "matched", "scan": body, "plan": None, "profile": known["profile"]}
                self.reply(200, {"scan_id": sid, "status": "matched", "review_url": base + "/review/" + sid,
                                 "profile": known["profile"], "other_client": other,
                                 "summary": {"tables": len(body["tables"]), "matched": 1,
                                             "need_check": 0, "unmatched": 0}})
            elif path.endswith("/report"):
                sid = path.split("/")[4]
                fake.scans[sid]["status"] = "done"
                fake.scans[sid]["report"] = body
                items = body["items"]
                self.reply(200, {"scan_id": sid, "status": "done", "counts": {
                    "added": sum(1 for i in items if i["result"] == "ok"), "replaced": 0,
                    "skipped": sum(1 for i in items if i["result"] == "skipped"),
                    "failed": sum(1 for i in items if i["result"] == "failed")}})
            elif path.endswith("/select"):
                sid = path.split("/")[4]
                fake.scans[sid]["status"] = "selected"
                fake.scans[sid]["plan"] = {"scan_id": sid, "time": 1, "items": fake.plan_items, "skipped": []}
                self.reply(200, fake.scans[sid]["plan"])
            else:
                self.reply(404, {"error": "?"})

    return H


def sha1(data):
    return hashlib.sha1(data).hexdigest()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = Fake()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.server.RequestHandlerClass = handler_for(cls.fake, cls.base)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        os.environ["VPXMEDIA_URL"] = cls.base
        loader = importlib.machinery.SourceFileLoader("vpxmedia", TOOL)
        spec = importlib.util.spec_from_loader("vpxmedia", loader)
        cls.m = importlib.util.module_from_spec(spec)
        sys.dont_write_bytecode = True
        loader.exec_module(cls.m)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vpxmedia-test-")
        m = self.m
        self.patches = [
            mock.patch.object(m, "CONFIG", os.path.join(self.tmp, "config")),
            mock.patch.object(m, "KEY_FILE", os.path.join(self.tmp, "config", "key")),
            mock.patch.object(m, "STATE_FILE", os.path.join(self.tmp, "config", "state.json")),
            mock.patch.object(m, "CACHE_FILE", os.path.join(self.tmp, "cache", "hashes.json")),
            mock.patch.object(m, "JOURNALS", os.path.join(self.tmp, "journals")),
            mock.patch.object(m, "MENU_LOG", os.path.join(self.tmp, "menu.log")),
            mock.patch.object(m.time, "sleep", lambda s: None),
        ]
        for p in self.patches:
            p.start()
        self.tables = os.path.join(self.tmp, "tables")
        os.makedirs(self.tables)
        self.fake.scans.clear()
        self.fake.files.clear()
        self.fake.requests.clear()
        self.fake.plan_items = []
        self.fake.key = KEY
        self.fake.profiles.clear()
        self.fake.max_profiles = 10
        # Most tests are about one cabinet that already has its profile.
        state = self.m.load_state()
        state["profile"] = "basement"
        self.m.save_state(state)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_table(self, folder, vpx=None, media=(), root=None, info=None):
        path = os.path.join(root or self.tables, folder)
        os.makedirs(os.path.join(path, "medias"), exist_ok=True)
        vpx = vpx or folder
        open(os.path.join(path, vpx + ".vpx"), "wb").close()
        for name, data in media:
            with open(os.path.join(path, "medias", name), "wb") as f:
                f.write(data)
        if info is not None:
            with open(os.path.join(path, folder + ".info"), "w") as f:
                json.dump(info, f)
        return path

    def run_cmd(self, *argv, stdin_tty=False, inputs=()):
        out = io.StringIO()
        answers = iter(inputs)
        with redirect_stdout(out), \
                mock.patch.object(self.m.sys.stdin, "isatty", lambda: stdin_tty), \
                mock.patch("builtins.input", lambda *a: next(answers)), \
                mock.patch.object(self.m.getpass, "getpass", lambda *a: next(answers)), \
                mock.patch.object(self.m, "table_folders_setting", lambda: self.tables):
            code = self.m.main(list(argv))
        return code, out.getvalue()

    def save_key(self):
        self.m.save_key(KEY)


class TestTables(Base):
    def test_finds_nested_tables_and_skips_the_rest(self):
        self.make_table("A (X 1990)")
        os.makedirs(os.path.join(self.tables, "Bally"))
        self.make_table("B (Bally 1991)", root=os.path.join(self.tables, "Bally"))
        self.make_table(".hidden")
        self.make_table("_old")
        os.makedirs(os.path.join(self.tables, "C", "autosave"))
        open(os.path.join(self.tables, "C", "autosave", "c.vpx"), "wb").close()
        os.makedirs(os.path.join(self.tables, "A (X 1990)", "pinmame", "x"))
        open(os.path.join(self.tables, "A (X 1990)", "pinmame", "x", "y.vpx"), "wb").close()
        open(os.path.join(self.tables, "loose.vpx"), "wb").close()
        folders, loose = self.m.find_table_folders([self.tables])
        self.assertEqual([os.path.basename(f) for f in folders], ["_old", "A (X 1990)", "B (Bally 1991)"])
        self.assertEqual(loose, [self.tables])

    def test_two_table_folders(self):
        # TableFolders = /home/vpinos/tables;/home/vpinos/spike-tables
        spike = os.path.join(self.tmp, "spike-tables")
        self.make_table("A (X 1990)")
        self.make_table("S (Stern 2020)", root=spike)
        with mock.patch.object(self.m, "table_folders_setting", lambda: "%s;%s" % (self.tables, spike)):
            roots = self.m.table_roots()
        scan, labels = self.m.build_scan(self.m.load_state(), TYPES, roots)
        self.assertEqual(labels, {"tables": os.path.realpath(self.tables),
                                  "spike-tables": os.path.realpath(spike)})
        self.assertEqual(sorted((t["root"], t["folder"]) for t in scan["tables"]),
                         [("spike-tables", "S (Stern 2020)"), ("tables", "A (X 1990)")])

    def test_tablefolders_not_set_means_home_tables(self):
        home = os.path.join(self.tmp, "home-tables")
        os.makedirs(home)
        with mock.patch.object(self.m, "DEFAULT_TABLES", home):
            for setting in ("", " ; "):
                with mock.patch.object(self.m, "table_folders_setting", lambda: setting):
                    self.assertEqual(self.m.table_roots(), [os.path.realpath(home)])
            # No VPinballX.ini, or no vpinos-vpx-prefdir: the same.
            with mock.patch.object(self.m, "prefdir", lambda: os.path.join(self.tmp, "nowhere")):
                self.assertEqual(self.m.table_roots(), [os.path.realpath(home)])

    def test_labels_unique_and_stable(self):
        labels = {}
        a, b = "/x/tables", "/y/tables"
        out = self.m.assign_labels([a, b], labels)
        self.assertEqual(out, {a: "tables", b: "tables-2"})
        out = self.m.assign_labels([b], labels)
        self.assertEqual(out, {b: "tables-2"})
        self.assertEqual(self.m.assign_labels(["/z/.dots"], labels), {"/z/.dots": "dots"})

    def test_scan_contents(self):
        info = {"vpinfe": {"game_id": "G", "alt_vpsid": "ALT", "manifest": {
                    "tables": [{"file": "A.vpx", "id": "FILEID", "version": "1.0", "rom": "afm",
                                "authors": ["x"], "file_hash": "secret"}],
                    "media": [{"file": "medias/wheel.png"}]}},
                "User": {"RunCount": 5}}
        path = self.make_table("A (X 1990)", vpx="A", info=info, media=[
            ("(Wheel) A.png", b"wheel"), ("(Backglass) A.png", b"bg"), ("wheel.png", b"w"),
            ("(logo) A.png", b"logo")])
        open(os.path.join(path, "A.directb2s"), "wb").close()
        os.makedirs(os.path.join(path, "pinmame", "roms"))
        open(os.path.join(path, "pinmame", "roms", "afm_113b.zip"), "wb").close()
        state = self.m.load_state()
        state["matches"]["tables/A (X 1990)"] = "REMEMBERED"
        scan, roots = self.m.build_scan(state, TYPES, [self.tables])
        self.assertEqual(roots, {"tables": os.path.realpath(self.tables)})
        self.assertEqual(scan["roots"], [{"label": "tables"}])
        t = scan["tables"][0]
        self.assertEqual(t["folder"], "A (X 1990)")
        self.assertEqual(t["root"], "tables")
        self.assertEqual(t["vpx"], ["A.vpx"])
        self.assertEqual(t["b2s"], ["A.directb2s"])
        self.assertEqual(t["roms"], ["afm_113b"])
        self.assertEqual(t["vps_id"], "REMEMBERED")
        self.assertEqual(t["info"], {"alt_vpsid": "ALT", "tables": [
            {"file": "A.vpx", "vps_file_id": "FILEID", "version": "1.0", "rom": "afm", "authors": ["x"]}]})
        self.assertEqual(sorted(x["file"] for x in t["media"]), ["(Wheel) A.png", "(logo) A.png"])
        w = [x for x in t["media"] if x["file"] == "(Wheel) A.png"][0]
        self.assertEqual((w["size"], w["sha1"]), (5, sha1(b"wheel")))
        text = json.dumps(scan)
        self.assertNotIn(self.tmp, text)
        self.assertNotIn("secret", text)
        self.assertNotIn("RunCount", text)

    def test_hash_cache_reused(self):
        self.make_table("A", media=[("(Wheel) A.png", b"wheel")])
        state = self.m.load_state()
        self.m.build_scan(state, TYPES, [self.tables])
        with mock.patch.object(self.m.hashlib, "sha1", side_effect=AssertionError("hashed again")):
            scan, _ = self.m.build_scan(state, TYPES, [self.tables])
        self.assertEqual(scan["tables"][0]["media"][0]["sha1"], sha1(b"wheel"))

    def test_media_tag(self):
        self.assertEqual(self.m.media_tag("(Wheel) x.png"), "Wheel")
        self.assertIsNone(self.m.media_tag("wheel.png"))
        self.assertIsNone(self.m.media_tag("(Wheel x.png"))


class TestValidate(Base):
    def item(self, **kw):
        os.makedirs(os.path.join(self.tables, "T", "medias"), exist_ok=True)
        it = {"n": 1, "root": "tables", "table": "T", "action": "add", "type": "Wheel",
              "url": self.base + "/media/B/x.webp", "size": 3, "sha1": "a" * 40,
              "name": "(Wheel) T.webp", "replaces": []}
        it.update(kw)
        return it

    def check(self, **kw):
        good, refused = self.m.validate({"items": [self.item(**kw)]}, {"tables": self.tables})
        return refused[0][1] if refused else None

    def test_good(self):
        self.assertIsNone(self.check())

    def test_refusals(self):
        for kw in ({"table": "../x"}, {"table": "a/b"}, {"table": ".."}, {"table": ".x"},
                   {"name": "a\\b"}, {"name": "."}, {"name": ".x.webp"}, {"name": "../../etc"},
                   {"replaces": ["../x"]}, {"replaces": [".x"]}, {"root": "other"}, {"root": ""},
                   {"table": "Missing"}, {"url": "https://evil.example/media/x"},
                   {"url": self.base + "/api/v1/me"}, {"url": "ftp://127.0.0.1/media/x"},
                   {"sha1": "x"}, {"size": "3"}):
            self.assertIsNotNone(self.check(**kw), kw)


class TestFlow(Base):
    def setup_table(self):
        self.save_key()
        old = b"old wheel"
        self.make_table("T (X 1990)", vpx="T", media=[("(Wheel) T.png", old)])
        wheel, info = b"new wheel", b"gameinfo!"
        self.fake.plan_items = [
            {"n": 1, "root": "tables", "table": "T (X 1990)", "action": "replace", "type": "Wheel",
             "url": self.base + self.fake.add_file("(Wheel) T.webp", wheel), "size": len(wheel),
             "sha1": sha1(wheel), "name": "(Wheel) T.webp", "replaces": ["(Wheel) T.png"]},
            {"n": 2, "root": "tables", "table": "T (X 1990)", "action": "add", "type": "GameInfo",
             "url": self.base + self.fake.add_file("(GameInfo) T.webp", info), "size": len(info),
             "sha1": sha1(info), "name": "(GameInfo) T.webp", "replaces": []},
        ]
        return old, wheel, info

    def medias(self):
        return sorted(os.listdir(os.path.join(self.tables, "T (X 1990)", "medias")))

    def test_send_download_undo(self):
        old, wheel, info = self.setup_table()
        code, out = self.run_cmd("send")
        self.assertEqual(code, 0, out)
        self.assertIn("/review/s1", out)
        sent = self.fake.scans["s1"]["scan"]
        self.assertEqual(sent["tables"][0]["media"][0]["sha1"], sha1(old))
        ua = [r[2].get("User-Agent") for r in self.fake.requests]
        self.assertTrue(all(u.startswith("vpinos-vpxmedia/") for u in ua))

        code, out = self.run_cmd("download", "--yes")
        self.assertEqual(code, 1, out)
        self.assertIn("Nothing has been sent", out)

        self.run_cmd("auto-missing", "s1")
        code, out = self.run_cmd("download", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("replaces (Wheel) T.png", out)
        self.assertEqual(self.medias(), ["(Wheel) T.png"])

        code, out = self.run_cmd("download", "--yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.medias(), ["(GameInfo) T.webp", "(Wheel) T.webp"])
        backup = os.path.join(self.tables, ".vpxmedia-backup", "s1", "T (X 1990)", "medias", "(Wheel) T.png")
        with open(backup, "rb") as f:
            self.assertEqual(f.read(), old)
        self.assertEqual(self.fake.scans["s1"]["report"],
                         {"items": [{"n": 1, "result": "ok"}, {"n": 2, "result": "ok"}]})
        # The media library is public: the key never goes there.
        media_gets = [r for r in self.fake.requests if r[1].startswith("/media/")]
        self.assertTrue(media_gets)
        self.assertTrue(all("Authorization" not in r[2] for r in media_gets))
        # Sure matches are remembered for the next scan.
        self.assertEqual(self.m.load_state()["matches"], {"tables/T (X 1990)": "VPST ("})

        code, out = self.run_cmd("undo")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.medias(), ["(Wheel) T.png"])
        self.assertFalse(os.path.exists(os.path.join(self.tables, ".vpxmedia-backup")))

    def test_bad_download_changes_nothing(self):
        old, wheel, info = self.setup_table()
        self.fake.plan_items[0]["sha1"] = "0" * 40
        self.run_cmd("send")
        self.run_cmd("auto-missing", "s1")
        code, out = self.run_cmd("download", "--yes")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.medias(), ["(GameInfo) T.webp", "(Wheel) T.png"])
        report = self.fake.scans["s1"]["report"]["items"]
        self.assertEqual(report[0]["result"], "failed")
        self.assertIn("SHA-1", report[0]["error"])
        self.assertEqual(report[1], {"n": 2, "result": "ok"})

    def test_resume_after_cut_off(self):
        self.setup_table()
        self.run_cmd("send")
        self.run_cmd("auto-missing", "s1")
        real = self.m.apply_item
        calls = []

        def cut(j, item, roots):
            calls.append(item["n"])
            if item["n"] == 2:
                raise KeyboardInterrupt
            return real(j, item, roots)

        with mock.patch.object(self.m, "apply_item", cut):
            code, _ = self.run_cmd("download", "--yes")
        self.assertEqual(code, 130)
        self.assertNotIn("report", self.fake.scans["s1"])
        self.assertEqual(self.medias(), ["(Wheel) T.webp"])
        code, out = self.run_cmd("download", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("cut off", out)
        self.assertEqual(self.medias(), ["(GameInfo) T.webp", "(Wheel) T.webp"])
        self.assertEqual([i["result"] for i in self.fake.scans["s1"]["report"]["items"]], ["ok", "ok"])

    def test_undo_leaves_changed_files(self):
        self.setup_table()
        self.run_cmd("send")
        self.run_cmd("auto-missing", "s1")
        self.run_cmd("download", "--yes")
        mine = os.path.join(self.tables, "T (X 1990)", "medias", "(Wheel) T.webp")
        with open(mine, "wb") as f:
            f.write(b"my own wheel")
        code, out = self.run_cmd("undo")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.medias(), ["(Wheel) T.webp"])
        with open(mine, "rb") as f:
            self.assertEqual(f.read(), b"my own wheel")
        self.assertTrue(os.path.isdir(os.path.join(self.tables, ".vpxmedia-backup", "s1")))

    def test_only_three_backups_kept(self):
        self.save_key()
        self.make_table("T", media=[])
        for i in range(1, 6):
            data = b"wheel %d" % i
            self.fake.plan_items = [
                {"n": 1, "root": "tables", "table": "T", "action": "replace", "type": "Wheel",
                 "url": self.base + self.fake.add_file("w%d.webp" % i, data), "size": len(data),
                 "sha1": sha1(data), "name": "(Wheel) T.webp", "replaces": []}]
            self.run_cmd("send")
            self.run_cmd("auto-missing", "s%d" % i)
            with mock.patch.object(self.m.time, "time", lambda i=i: 1000 + i):
                code, out = self.run_cmd("download", "--yes")
            self.assertEqual(code, 0, out)
        kept = sorted(os.listdir(os.path.join(self.tables, ".vpxmedia-backup")))
        self.assertEqual(kept, ["s3", "s4", "s5"])

    def test_scan_from_elsewhere_refused(self):
        self.setup_table()
        self.run_cmd("send")
        self.run_cmd("auto-missing", "s1")
        os.remove(self.m.STATE_FILE)
        code, out = self.run_cmd("download", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("wasn't made on this cabinet", out)


class TestProfile(Base):
    def forget_profile(self):
        state = self.m.load_state()
        del state["profile"]
        self.m.save_state(state)

    def test_every_scan_names_the_profile(self):
        self.save_key()
        self.make_table("T (X 1990)")
        code, out = self.run_cmd("send")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake.scans["s1"]["scan"]["profile"], "basement")
        self.assertIn("profile basement", out)

    def test_first_send_asks_and_keeps_it(self):
        self.save_key()
        self.forget_profile()
        self.make_table("T (X 1990)")
        with mock.patch.object(self.m.socket, "gethostname", lambda: "vpinos"):
            # Enter alone: the stock hostname isn't offered, so it's refused.
            code, out = self.run_cmd("send", stdin_tty=True, inputs=["", "bad/name", "Game Room"])
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("Use 1 to 40"), 2)
        self.assertEqual(self.m.load_state()["profile"], "Game Room")
        self.assertEqual(self.fake.scans["s1"]["scan"]["profile"], "Game Room")
        code, out = self.run_cmd("send")       # never asked again
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake.scans["s2"]["scan"]["profile"], "Game Room")

    def test_hostname_suggested(self):
        self.save_key()
        self.forget_profile()
        self.make_table("T (X 1990)")
        with mock.patch.object(self.m.socket, "gethostname", lambda: "garage.lan"):
            code, out = self.run_cmd("send", stdin_tty=True, inputs=[""])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.m.load_state()["profile"], "garage")   # Enter took the suggestion

    def test_no_profile_without_keyboard(self):
        self.save_key()
        self.forget_profile()
        self.make_table("T (X 1990)")
        code, out = self.run_cmd("send")
        self.assertEqual(code, 1)
        self.assertIn("vpinos-vpxmedia profile", out)
        self.assertEqual(self.fake.scans, {})

    def test_pick_existing_profile_by_number(self):
        self.save_key()
        self.fake.profiles["basement"] = {"profile": "Basement", "client_id": "old-install"}
        self.forget_profile()
        self.make_table("T (X 1990)")
        code, out = self.run_cmd("send", stdin_tty=True, inputs=["1", "y"])
        self.assertEqual(code, 0, out)
        self.assertIn("1) Basement", out)
        self.assertEqual(self.m.load_state()["profile"], "Basement")
        # The profile's last scan came from another install: say so.
        self.assertIn("came from another install", out)

    def test_existing_profile_needs_a_yes(self):
        self.save_key()
        self.fake.profiles["basement"] = {"profile": "Basement", "client_id": "other"}
        self.forget_profile()
        code, out = self.run_cmd("profile", stdin_tty=True, inputs=["basement", "n", "Garage"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.m.load_state()["profile"], "Garage")

    def test_stored_spelling_kept(self):
        self.save_key()
        self.fake.profiles["basement"] = {"profile": "BaseMent", "client_id": self.m.load_state()["client_id"]}
        self.make_table("T (X 1990)")
        code, out = self.run_cmd("send")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.m.load_state()["profile"], "BaseMent")
        self.assertNotIn("another install", out)

    def test_too_many_profiles(self):
        self.save_key()
        self.fake.max_profiles = 0
        self.make_table("T (X 1990)")
        code, out = self.run_cmd("send")
        self.assertEqual(code, 1)
        self.assertIn("up to 10", out)

    def test_profile_set_by_argument(self):
        code, out = self.run_cmd("profile", "Den")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.m.load_state()["profile"], "Den")
        code, out = self.run_cmd("profile", "-bad")
        self.assertEqual(code, 1)
        self.assertEqual(self.m.load_state()["profile"], "Den")

    def test_other_cabinets_scans_left_alone(self):
        # Another cabinet's plan on the same account isn't this cabinet's
        # business: no "wasn't made on this cabinet" for it.
        self.save_key()
        self.make_table("T (X 1990)")
        self.fake.scans["s9"] = {"status": "selected", "scan": {"tables": []}, "plan": None,
                                 "profile": "garage"}
        code, out = self.run_cmd("download", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("Choose Send table list first", out)
        self.assertNotIn("s9", out)

    def test_scan_from_before_profiles_still_downloads(self):
        # Sent under 1.1.46 (no profile); the cabinet then gets one.
        self.setup_table()
        self.run_cmd("send")
        self.fake.scans["s1"]["profile"] = "default"
        self.run_cmd("auto-missing", "s1")
        self.run_cmd("profile", "Den")
        code, out = self.run_cmd("download", "--yes")
        self.assertEqual(code, 0, out)

    setup_table = TestFlow.setup_table


class TestLogin(Base):
    def test_no_key_without_keyboard(self):
        code, out = self.run_cmd("list")
        self.assertEqual(code, 1)
        self.assertIn("vpinos-vpxmedia login", out)

    def test_login_when_no_key_then_saved(self):
        code, out = self.run_cmd("list", stdin_tty=True, inputs=["bob", "wrong", "bob", "secret"])
        self.assertEqual(code, 0, out)
        self.assertIn("Wrong username or password", out)
        self.assertEqual(self.m.read_key(), KEY)
        self.assertEqual(stat.S_IMODE(os.stat(self.m.KEY_FILE).st_mode), 0o600)
        with open(self.m.KEY_FILE) as f:
            self.assertNotIn("secret", f.read())
        code, out = self.run_cmd("list")
        self.assertEqual(code, 0, out)

    def test_replaced_key_logs_in_again(self):
        self.m.save_key("vpxm_old")
        code, out = self.run_cmd("list", stdin_tty=True, inputs=["bob", "secret"])
        self.assertEqual(code, 0, out)
        self.assertIn("didn't accept the saved key", out)
        self.assertEqual(self.m.read_key(), KEY)


if __name__ == "__main__":
    unittest.main()
