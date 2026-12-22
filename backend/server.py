"""WeatherGPT backend: REST API + static frontend + background alert monitor.
Run:  python backend/server.py     ->  http://localhost:8000
"""
import hashlib, json, mimetypes, os, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import db, weather

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend"))
PORT = int(os.environ.get("PORT", 8000))
MONITOR_SECONDS = int(os.environ.get("MONITOR_SECONDS", 1800))


def hash_pw(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 100_000).hex()


def check_location(loc):
    """Store new derived alerts for one saved location (duplicates ignored by UNIQUE constraint)."""
    try:
        for day, kind, detail in weather.derive_alerts(weather.forecast(loc["lat"], loc["lon"])):
            db.x("INSERT OR IGNORE INTO alerts(user_id,location,day,kind,detail) VALUES(?,?,?,?,?)",
                 (loc["user_id"], loc["name"], day, kind, detail))
    except Exception as e:
        print("monitor error:", e)


def monitor():
    while True:
        for loc in db.q("SELECT * FROM locations"):
            check_location(loc)
        time.sleep(MONITOR_SECONDS)


class Handler(BaseHTTPRequestHandler):
    def send(self, obj, code=200, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def uid(self):
        tok = self.headers.get("Authorization", "").replace("Bearer ", "")
        r = db.q("SELECT user_id FROM sessions WHERE token=?", (tok,), one=True)
        return r["user_id"] if r else None

    def static(self, path):
        f = os.path.abspath(os.path.join(ROOT, "index.html" if path == "/" else path.lstrip("/")))
        if not f.startswith(ROOT) or not os.path.isfile(f):
            return self.send({"error": "not found"}, 404)
        self.send(open(f, "rb").read(), 200, mimetypes.guess_type(f)[0] or "text/plain")

    def auth(self, kind):
        b = self.body()
        name, pw = (b.get("username") or "").strip().lower(), b.get("password") or ""
        if len(name) < 3 or len(pw) < 6:
            return self.send({"error": "Username 3+ chars, password 6+ chars."}, 400)
        if kind == "register":
            if db.q("SELECT 1 FROM users WHERE username=?", (name,), one=True):
                return self.send({"error": "Username taken."}, 409)
            salt = secrets.token_hex(16)
            uid = db.x("INSERT INTO users(username,pw_hash,salt) VALUES(?,?,?)", (name, hash_pw(pw, salt), salt))
        else:
            u = db.q("SELECT * FROM users WHERE username=?", (name,), one=True)
            if not u or not secrets.compare_digest(u["pw_hash"], hash_pw(pw, u["salt"])):
                return self.send({"error": "Invalid credentials."}, 401)
            uid = u["id"]
        tok = secrets.token_hex(24)
        db.x("INSERT INTO sessions(token,user_id) VALUES(?,?)", (tok, uid))
        self.send({"token": tok, "username": name})

    def route(self, method):
        path = urlparse(self.path).path
        try:
            if not path.startswith("/api/"):
                return self.static(path)
            ep = path[5:]
            if method == "POST" and ep in ("register", "login"):
                return self.auth(ep)
            uid = self.uid()
            if not uid:
                return self.send({"error": "unauthorized"}, 401)
            if ep == "chat" and method == "POST":
                b = self.body(); msg = (b.get("message") or "").strip()[:500]
                db.x("INSERT INTO messages(user_id,role,content) VALUES(?,?,?)", (uid, "user", msg))
                saved = db.q("SELECT name FROM locations WHERE user_id=? ORDER BY id LIMIT 1", (uid,), one=True)
                out = weather.answer(msg, b.get("location") or (saved["name"].split(",")[0] if saved else None))
                db.x("INSERT INTO messages(user_id,role,content) VALUES(?,?,?)", (uid, "bot", out["reply"]))
                return self.send(out)
            if ep == "suggest" and method == "GET":
                nm = parse_qs(urlparse(self.path).query).get("name", [""])[0].strip()
                found = weather.geocode_many(nm, 6) if len(nm) >= 2 else []
                return self.send([{k: x[k] for k in ("name", "lat", "lon")} for x in found])
            if ep == "weather" and method == "GET":
                qs = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                g = {"name": qs.get("name", ""), "lat": float(qs["lat"]), "lon": float(qs["lon"])} if "lat" in qs \
                    else weather.geocode(qs.get("name", "").strip())
                if not g:
                    return self.send({"error": "Place not found."}, 404)
                return self.send(weather.dashboard(g))
            if ep == "history":
                rows = db.q("SELECT role,content FROM messages WHERE user_id=? ORDER BY id DESC LIMIT 50", (uid,))
                return self.send([dict(r) for r in reversed(rows)])
            if ep == "locations" and method == "GET":
                res = []
                for l in db.q("SELECT * FROM locations WHERE user_id=?", (uid,)):
                    item = {"id": l["id"], "name": l["name"], "lat": l["lat"], "lon": l["lon"]}
                    try:
                        fc = weather.forecast(l["lat"], l["lon"])
                        item.update(temp=fc["current"]["temperature_2m"],
                                    desc=weather.WMO.get(fc["current"]["weather_code"], ""),
                                    rain=fc["daily"]["precipitation_probability_max"][0])
                    except Exception:
                        pass
                    res.append(item)
                return self.send(res)
            if ep == "locations" and method == "POST":
                g = weather.geocode((self.body().get("name") or "").strip())
                if not g:
                    return self.send({"error": "Place not found."}, 404)
                db.x("INSERT OR IGNORE INTO locations(user_id,name,lat,lon) VALUES(?,?,?,?)",
                     (uid, g["name"], g["lat"], g["lon"]))
                check_location({"user_id": uid, **g})
                return self.send({"ok": True, "name": g["name"]})
            if ep.startswith("locations/") and method == "DELETE":
                db.x("DELETE FROM locations WHERE id=? AND user_id=?", (int(ep.split("/")[1]), uid))
                return self.send({"ok": True})
            if ep == "alerts":
                rows = db.q("SELECT location,day,kind,detail FROM alerts WHERE user_id=? ORDER BY day DESC, id DESC LIMIT 30", (uid,))
                return self.send([dict(r) for r in rows])
            self.send({"error": "not found"}, 404)
        except Exception as e:
            self.send({"error": f"Server error: {e}"}, 500)

    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_DELETE(self): self.route("DELETE")
    def log_message(self, *a): pass


if __name__ == "__main__":
    db.init()
    threading.Thread(target=monitor, daemon=True).start()
    print(f"WeatherGPT at http://localhost:{PORT}  (LLM mode: {'on' if os.environ.get('ANTHROPIC_API_KEY') else 'off'})")
    ThreadingHTTPServer(("", PORT), Handler).serve_forever()
