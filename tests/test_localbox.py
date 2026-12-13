"""
LocalBox v8.1 自动化回归测试套件（纯标准库 unittest，零额外依赖）：
运行方式: python -X utf8 -m unittest discover -s tests -v
"""
import ast
import functools
import http.client
import io
import json
import os
import pathlib
import py_compile
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "pipeline"))
sys.path.insert(0, str(ROOT_DIR))

import local_docs
import mcp_server
import media_engine
import search_engine
import storage
import server as srv


class TestStaticAndIntegrity(unittest.TestCase):
    def test_python_ast_and_compile(self):
        py_files = [p for p in ROOT_DIR.rglob("*.py") if ".venv" not in p.parts and "venv" not in p.parts]
        self.assertGreaterEqual(len(py_files), 15)
        for pf in py_files:
            ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
            py_compile.compile(str(pf), doraise=True)

    def test_html_dom_ids_and_js_refs(self):
        html = (ROOT_DIR / "public/index.html").read_text(encoding="utf-8")
        js = (ROOT_DIR / "public/app.js").read_text(encoding="utf-8")
        ids = re.findall(r'id="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)), "Duplicate HTML IDs found")
        refs = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", js))
        self.assertEqual(refs - set(ids), set(), f"Missing DOM IDs: {refs - set(ids)}")
        focuses = set(re.findall(r"focus:\s*'([^']+)'", js))
        self.assertEqual(focuses - set(ids), set(), f"Missing CMD focus IDs: {focuses - set(ids)}")
        self.assertNotIn("alert(", js)

    def test_android_xml_and_java_balance(self):
        for xf in (ROOT_DIR / "android").rglob("*.xml"):
            ET.parse(xf)
        java = (ROOT_DIR / "android/app/src/main/java/com/localbox/app/MainActivity.java").read_text(encoding="utf-8")
        self.assertEqual(java.count("{"), java.count("}"))
        self.assertEqual(java.count("("), java.count(")"))
        for i, ln in enumerate(java.splitlines(), 1):
            s = re.sub(r"\\.", "", ln)
            s = re.sub(r"'[^']*'", "", s)
            self.assertEqual(s.count('"') % 2, 0, f"Unbalanced quotes on Java line {i}: {ln}")

    def test_json_and_line_endings(self):
        for jf in (ROOT_DIR / "public").rglob("*.json"):
            json.loads(jf.read_text(encoding="utf-8"))
        for bat in ROOT_DIR.glob("*.bat"):
            raw = bat.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
            self.assertEqual(raw.count(b"\n") - raw.count(b"\r\n"), 0, f"{bat.name} must use CRLF")


class TestSecurityAndEngines(unittest.TestCase):
    def test_ssrf_and_proxy_bypass(self):
        for bad in (
            "http://127.0.0.1/",
            "http://localhost/",
            "http://localhost./",
            "http://sub.localhost/",
            "http://svc.internal/",
            "http://100.64.0.1/",
            "http://192.168.1.1/",
            "http://169.254.169.254/",
            "file:///etc/passwd",
        ):
            with self.assertRaises(ValueError):
                search_engine._validate_public_url(bad)
        gbk_html = b"<html><head><meta charset=gbk></head><body>" + "中文编码测试".encode("gbk") + b"</body></html>"
        self.assertIn("中文编码测试", search_engine._decode_web_bytes(gbk_html))
        os.environ["HTTP_PROXY"] = "http://127.0.0.1:7890"
        try:
            op = search_engine._build_public_opener()
            self.assertFalse(any(isinstance(h, urllib.request.ProxyHandler) for h in op.process_request.get("http", [])))
        finally:
            os.environ.pop("HTTP_PROXY", None)

    def test_media_engine_commands_and_guards(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            mp4 = tdp / "demo.mp4"
            mp3 = tdp / "song.mp3"
            mp4.write_bytes(b"0")
            mp3.write_bytes(b"0")

            cmd, _, oname, mime = media_engine.build_ffmpeg_command("/ff", "trim", mp4, tdp, "demo", {"start": "5", "end": "20"})
            self.assertLess(cmd.index("-ss"), cmd.index("-i"))
            self.assertLess(cmd.index("-to"), cmd.index("-i"))
            self.assertIn("-movflags", cmd)
            self.assertEqual((oname, mime), ("demo_trim.mp4", "video/mp4"))

            cmd_mp3, _, _, _ = media_engine.build_ffmpeg_command("/ff", "trim", mp3, tdp, "song", {"start": "1", "end": "9"})
            self.assertNotIn("-movflags", cmd_mp3)

            cmd_cmp, _, _, _ = media_engine.build_ffmpeg_command("/ff", "compress", mp4, tdp, "demo", {"crf": "28", "width": "720"})
            self.assertIn("yuv420p", cmd_cmp)
            self.assertIn("trunc(", " ".join(cmd_cmp))

            _, _, con_name, _ = media_engine.build_ffmpeg_command("/ff", "audio", mp4, tdp, "CON", {"fmt": "mp3"})
            self.assertEqual(con_name, "media_CON.mp3")

            for op, params in [
                ("evil", {}),
                ("trim", {"start": "20", "end": "10"}),
                ("trim", {"start": "00:00;id"}),
                ("audio", {"fmt": "exe"}),
                ("gif", {"fps": "999"}),
                ("compress", {"crf": "5"}),
            ]:
                with self.assertRaises(ValueError):
                    media_engine.build_ffmpeg_command("/ff", op, mp4, tdp, "demo", params)

    def test_storage_dedup_and_like_escape(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            orig_db, orig_j, orig_m = storage.DB_PATH, storage.EXPORT_JSON_PATH, storage.EXPORT_MD_PATH
            storage.DB_PATH = tdp / "intel.db"
            storage.EXPORT_JSON_PATH = tdp / "briefs.json"
            storage.EXPORT_MD_PATH = tdp / "latest.md"
            try:
                c = storage.init_db()
                storage.insert_item(c, {"source": "S", "category": "开源", "title": "100% 免费", "url": "https://a.test/1", "summary": "ok"})
                storage.insert_item(c, {"source": "S", "category": "开源", "title": "1000 付费", "url": "https://a.test/2", "summary": "no"})
                c.commit()
                self.assertTrue(storage.is_duplicate(c, "https://a.test/1/", "diff"))
                hits = storage.search_items(c, "100%")
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0]["title"], "100% 免费")
                c.close()
            finally:
                storage.DB_PATH, storage.EXPORT_JSON_PATH, storage.EXPORT_MD_PATH = orig_db, orig_j, orig_m


    def test_filename_sanitization_guards(self):
        self.assertNotEqual(srv.sanitize_filename("clipboard.txt").lower(), "clipboard.txt")
        self.assertNotEqual(srv.sanitize_filename("clip_history.json").lower(), "clip_history.json")
        long_pdf = srv.sanitize_filename("a" * 140 + ".pdf")
        self.assertLessEqual(len(long_pdf), 120)
        self.assertTrue(long_pdf.endswith(".pdf"))
        self.assertEqual(srv.sanitize_filename("100%25.md", unquote=False), "100%25.md")


class TestMcpAndHttpServer(unittest.TestCase):
    def test_mcp_stdio_protocol_and_clipboard(self):
        rpc = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "resources/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "localbox_scrape_url", "arguments": {"url": "http://127.0.0.1:8080"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "initialize", "params": []}),
        ]) + "\n"
        res = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT_DIR / "pipeline/mcp_server.py")],
            input=rpc,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        by_id = {r["id"]: r for r in (json.loads(l) for l in res.stdout.splitlines() if l.strip())}
        self.assertEqual(by_id[1]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(len(by_id[2]["result"]["tools"]), 8)
        self.assertEqual(by_id[3]["result"], {"resources": []})
        self.assertTrue(by_id[4]["result"]["isError"])
        self.assertIn("protocolVersion", by_id[5]["result"])
        direct = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 6, "method": "tools/list", "params": "bad"})
        self.assertEqual(len(direct["result"]["tools"]), 8)

    def test_live_http_server_endpoints(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            (tdp / "data").mkdir()
            orig_attrs = (
                srv.LAN_SHARE_DIR, srv.CLIPS_DIR, srv.CLIPBOARD_FILE, srv.CLIP_HISTORY_FILE,
                local_docs.ROOT_DIR, local_docs.DOCS_DB_PATH,
            )
            srv.LAN_SHARE_DIR = tdp / "lan_share"
            srv.CLIPS_DIR = tdp / "data" / "clips"
            srv.CLIPBOARD_FILE = srv.LAN_SHARE_DIR / "clipboard.txt"
            srv.CLIP_HISTORY_FILE = srv.LAN_SHARE_DIR / "clip_history.json"
            local_docs.ROOT_DIR = tdp
            local_docs.DOCS_DB_PATH = tdp / "data" / "docs_index.db"
            local_docs._BG_BUILD_EVENT = None
            srv._AUTH_STATE_BY_IP.clear()
            srv._PAIR_CODES.clear()
            srv._SHUTDOWN_EVENT.clear()

            class TestHandler(srv.LocalBoxHandler):
                auth_token = "12345678"
                lan_mode = True
                allowed_hosts = {"127.0.0.1", "localhost", "192.168.1.9"}
                def _is_loopback_client(self) -> bool:
                    return False

            httpd = srv.LocalBoxHTTPServer(("127.0.0.1", 0), functools.partial(TestHandler, directory=str(ROOT_DIR / "public")))
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                def req(method, path, body=None, headers=None):
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    h = {"Host": f"192.168.1.9:{port}", **(headers or {})}
                    c.request(method, path, body=body, headers=h)
                    r = c.getresponse()
                    data = r.read()
                    c.close()
                    return r.status, data

                h_ok = {"X-LocalBox-Token": "12345678"}

                # Pair single-use + replay blocked
                st, raw = req("POST", "/api/pair/issue", headers={**h_ok, "X-LocalBox-Action": "pair_issue"})
                self.assertEqual(st, 200)
                code = json.loads(raw)["code"]
                st, raw = req("POST", "/api/pair/exchange", body=json.dumps({"code": code}).encode(), headers={"X-LocalBox-Action": "pair_exchange", "Content-Type": "application/json"})
                self.assertEqual(st, 200)
                self.assertEqual(json.loads(raw)["pin"], "12345678")
                st, _ = req("POST", "/api/pair/exchange", body=json.dumps({"code": code}).encode(), headers={"X-LocalBox-Action": "pair_exchange", "Content-Type": "application/json"})
                self.assertEqual(st, 401)
                srv._AUTH_STATE_BY_IP.clear()

                # Clipboard history ring buffer & clear
                for txt in ("first clip", "second clip"):
                    st, _ = req("POST", "/api/clip", body=json.dumps({"text": txt}).encode(), headers={**h_ok, "X-LocalBox-Action": "clip", "Content-Type": "application/json"})
                    self.assertEqual(st, 200)
                st, raw = req("GET", "/api/clip", headers=h_ok)
                d_clip = json.loads(raw)
                self.assertEqual(d_clip["text"], "second clip")
                self.assertEqual([x["text"] for x in d_clip["history"]], ["second clip", "first clip"])
                # File upload + /api/files & /api/files-zip MUST hide clipboard.txt and clip_history.json while history exists
                st, _ = req("POST", "/api/files", body=b"payload", headers={**h_ok, "X-LocalBox-Action": "upload", "X-Filename": "ok.txt"})
                self.assertEqual(st, 201)
                st, raw = req("GET", "/api/files", headers=h_ok)
                self.assertEqual([f["name"] for f in json.loads(raw)["files"]], ["ok.txt"])
                st, raw = req("GET", "/api/files-zip", headers=h_ok)
                self.assertEqual(st, 200)
                with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                    self.assertEqual(zf.namelist(), ["ok.txt"])

                st, _ = req("DELETE", "/api/clip/history", headers={**h_ok, "X-LocalBox-Action": "clip_clear"})
                self.assertEqual(st, 200)
                st, raw = req("GET", "/api/clip", headers=h_ok)
                self.assertEqual(json.loads(raw)["history"], [])
            finally:
                srv._SHUTDOWN_EVENT.set()
                with srv._SSE_COND:
                    srv._SSE_COND.notify_all()
                httpd.shutdown()
                httpd.server_close()
                (
                    srv.LAN_SHARE_DIR, srv.CLIPS_DIR, srv.CLIPBOARD_FILE, srv.CLIP_HISTORY_FILE,
                    local_docs.ROOT_DIR, local_docs.DOCS_DB_PATH,
                ) = orig_attrs


if __name__ == "__main__":
    unittest.main()
