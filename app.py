"""Paper Library desktop app: a small local web server on 127.0.0.1 that serves web/ and a JSON API over paperdb.
Standard library only. Started by "Paper Library.app" (see macos/build_app.sh) or directly:

    python3 app.py                 # start (or, if already running, just open the page)
    python3 app.py --no-browser --port 8765 --no-idle-exit    # for development

Only one copy runs at a time: the port is written to app.json in the settings folder, and a second start opens the
browser on the running copy. The server stops by itself about two minutes after the last open page goes away (the page
sends a heartbeat every 15 seconds).
"""
import argparse
import json
import mimetypes
import os
import signal
import sqlite3
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import i18n
import paperdb

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
APP_ID = "paper-library"
IDLE_SECONDS = 120
HEARTBEAT_SECONDS = 15
write_lock = threading.Lock()


def state_path():
    return i18n.settings_path().parent / "app.json"


def has_fts5():
    try:
        sqlite3.connect(":memory:").execute("create virtual table t using fts5(x)")
        return True
    except sqlite3.OperationalError:
        return False


def running_instance():
    """URL of an already running copy, or None."""
    try:
        st = json.loads(state_path().read_text(encoding="utf-8"))
        url = "http://127.0.0.1:%d/" % int(st["port"])
        with urllib.request.urlopen(url + "api/ping", timeout=1.5) as r:
            if json.loads(r.read().decode()).get("app") == APP_ID:
                return url
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def settings_payload():
    s = i18n.load_settings()
    langs = i18n.available_languages()
    sys_lang = i18n.system_language()
    return {"settings": s, "languages": langs, "system_language": sys_lang, "system_language_name": langs.get(sys_lang, sys_lang),
            "language": i18n.resolve_language(s.get("language")), "issues": list(paperdb.LINT_SQL)}


class Handler(BaseHTTPRequestHandler):
    server_version = "PaperLibrary/1.0"
    last_seen = time.time()

    # ---- helpers ----
    def log_message(self, fmt, *args):
        if os.environ.get("PAPERLIB_DEBUG") or not self.path.startswith(("/api/heartbeat", "/api/ping")):
            sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def send(self, status, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else (json.dumps(body, ensure_ascii=False) if "json" in ctype else body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def fail(self, status, msg):
        self.send(status, {"error": msg})

    def same_origin(self):
        """Block other websites (and DNS rebinding) from using the local API."""
        port = self.server.server_address[1]
        allowed = {"127.0.0.1:%d" % port, "localhost:%d" % port}
        if self.headers.get("Host", "") not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + a for a in allowed}

    def params(self):
        q = urllib.parse.urlparse(self.path).query
        return {k: v[-1] for k, v in urllib.parse.parse_qs(q).items()}

    def body(self):
        if "application/json" not in self.headers.get("Content-Type", ""):
            raise ValueError("expected application/json")
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    # ---- routing ----
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.same_origin():
            return self.fail(403, "forbidden")
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/"):
            return self.api("GET", path[5:])
        return self.static(path)

    def do_POST(self):
        if not self.same_origin():
            return self.fail(403, "forbidden")
        path = urllib.parse.urlparse(self.path).path
        if not path.startswith("/api/"):
            return self.fail(404, "not found")
        return self.api("POST", path[5:])

    def static(self, path):
        rel = "index.html" if path in ("", "/") else urllib.parse.unquote(path.lstrip("/"))
        f = (WEB / rel).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            return self.fail(404, "not found")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        self.send(200, f.read_bytes(), ctype)

    def api(self, method, name):
        Handler.last_seen = time.time()
        try:
            fn = getattr(self, "%s_%s" % (method.lower(), name), None)
            if fn is None:
                return self.fail(404, "unknown endpoint")
            fn()
        except (ValueError, KeyError) as e:
            self.fail(400, str(e))
        except Exception as e:  # noqa: BLE001 - keep the server alive, report to the page
            sys.stderr.write("error in %s: %r\n" % (name, e))
            self.fail(500, str(e))

    # ---- endpoints ----
    def get_ping(self):
        self.send(200, {"app": APP_ID})

    def post_heartbeat(self):
        self.send(200, {"ok": True, "interval": HEARTBEAT_SECONDS})

    def get_settings(self):
        self.send(200, settings_payload())

    def post_settings(self):
        i18n.save_settings(self.body())
        self.send(200, settings_payload())

    def get_i18n(self):
        t = i18n.Translator(self.params().get("lang") or None)
        self.send(200, {"lang": t.lang, "strings": t.ui_strings()})

    def get_search(self):
        p = self.params()
        s = i18n.load_settings()
        con = paperdb.connect(readonly=True)
        try:
            res = paperdb.search(con, q=p.get("q", ""), tag=p.get("tag", ""), year=p.get("year", ""),
                                 sort=p.get("sort", "relevance"), page=int(p.get("page") or 1),
                                 page_size=int(p.get("page_size") or s["page_size"]),
                                 hidden_tags=() if p.get("show_hidden") == "1" else s["hidden_tags"],
                                 issue=p.get("issue", ""))
        finally:
            con.close()
        for r in res["results"]:  # 列表里不需要完整摘要，减少传输
            r["summary"] = r["summary"][:400]
        self.send(200, res)

    def get_paper(self):
        con = paperdb.connect(readonly=True)
        try:
            r = paperdb.get(con, self.params()["id"])
        finally:
            con.close()
        if not r:
            return self.fail(404, "not found")
        r["bibtex"] = paperdb.bibtex(r)
        self.send(200, r)

    def get_tags(self):
        con = paperdb.connect(readonly=True)
        try:
            self.send(200, {"tags": paperdb.tag_counts(con), "years": paperdb.year_counts(con)})
        finally:
            con.close()

    def get_stats(self):
        con = paperdb.connect(readonly=True)
        try:
            self.send(200, paperdb.stats(con))
        finally:
            con.close()

    def get_bibtex(self):
        p = self.params()
        con = paperdb.connect(readonly=True)
        try:
            if p.get("id"):
                r = paperdb.get(con, p["id"])
                recs = [r] if r else []
            else:
                s = i18n.load_settings()
                recs = paperdb.search(con, q=p.get("q", ""), tag=p.get("tag", ""), year=p.get("year", ""),
                                      sort=p.get("sort", "relevance"), page_size=500, issue=p.get("issue", ""),
                                      hidden_tags=() if p.get("show_hidden") == "1" else s["hidden_tags"])["results"]
        finally:
            con.close()
        self.send(200, {"count": len(recs), "bibtex": "\n\n".join(paperdb.bibtex(r) for r in recs) + "\n"})

    def post_add(self):
        rec = self.body()
        with write_lock:
            res = paperdb.add([rec])
        if not res["ids"]:
            raise ValueError("need a title, DOI or arXiv id")
        con = paperdb.connect(readonly=True)
        try:
            res["record"] = paperdb.get(con, res["ids"][0])
        finally:
            con.close()
        self.send(200, res)

    def post_update(self):
        b = self.body()
        with write_lock:
            try:
                r = paperdb.update(b["id"], b.get("fields") or {})
            except KeyError:
                return self.fail(404, "not found")
        self.send(200, {"record": r})


def watchdog(server, idle):
    while True:
        time.sleep(5)
        if time.time() - Handler.last_seen > idle:
            print(i18n.Translator()("cli.app_idle_exit"), file=sys.stderr, flush=True)
            server.shutdown()
            return


def main(argv=None):
    ap = argparse.ArgumentParser(description="Paper Library desktop app")
    ap.add_argument("--port", type=int, default=0, help="port (default: a free one)")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-idle-exit", action="store_true")
    x = ap.parse_args(argv)
    t = i18n.Translator()

    if not has_fts5():
        print(t("cli.app_no_fts"), file=sys.stderr)
        return 2
    url = running_instance()
    if url:
        print(t("cli.app_already", url=url), flush=True)
        if not x.no_browser:
            webbrowser.open(url)
        return 0

    paperdb.ensure_db()
    server = ThreadingHTTPServer(("127.0.0.1", x.port), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    url = "http://127.0.0.1:%d/" % port
    sp = state_path()
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")
    print(t("cli.app_starting", url=url), flush=True)
    Handler.last_seen = time.time()
    if not x.no_idle_exit:
        threading.Thread(target=watchdog, args=(server, IDLE_SECONDS), daemon=True).start()
    if not x.no_browser:
        threading.Timer(0.3, webbrowser.open, args=(url,)).start()
    def on_term(*_):  # 收到 SIGTERM（如注销、kill）时也走 finally 清理
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            if json.loads(sp.read_text(encoding="utf-8")).get("pid") == os.getpid():
                sp.unlink()
        except (OSError, ValueError):
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
