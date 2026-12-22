"""Weather tools (Open-Meteo), alert rules, intent parsing and reply generation."""
import json, os, re, statistics, time, urllib.parse, urllib.request
from datetime import date
import db

MODEL = os.environ.get("WEATHERGPT_MODEL", "claude-sonnet-5-5")
WMO = {0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "rime fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 80: "light showers", 81: "showers",
       82: "violent showers", 95: "thunderstorm", 96: "thunderstorm with hail", 99: "severe thunderstorm"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december"]


def http_json(url, params=None, data=None, headers=None):
    """GET/POST JSON with 3 retries (handles flaky connections like WinError 10054)."""
    if params:
        url += "?" + urllib.parse.urlencode(params)
    err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=data, headers=headers or {})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            err = e
            time.sleep(1 + attempt)
    raise err


def cached(key, ttl, fn):
    r = db.q("SELECT value, fetched FROM cache WHERE key=?", (key,), one=True)
    if r and time.time() - r["fetched"] < ttl:
        return json.loads(r["value"])
    v = fn()
    db.x("INSERT OR REPLACE INTO cache VALUES(?,?,?)", (key, json.dumps(v), time.time()))
    return v


PREFER_COUNTRY = os.environ.get("WEATHERGPT_COUNTRY", "IN")


def geocode_many(name, n=10):
    d = http_json("https://geocoding-api.open-meteo.com/v1/search", {"name": name, "count": n})
    return [{"name": ", ".join(x for x in [r["name"], r.get("admin1"), r.get("country")] if x), "short": r["name"],
             "lat": r["latitude"], "lon": r["longitude"], "cc": r.get("country_code"), "pop": r.get("population") or 0}
            for r in d.get("results") or []]


def geocode(name):
    """Best match: prefer an exact name match (then home country, then population) over fuzzy matches."""
    res = geocode_many(name)
    if not res:
        return None
    exact = [r for r in res if r["short"].lower() == name.strip().lower()]
    best = max(exact, key=lambda r: (r["cc"] == PREFER_COUNTRY, r["pop"])) if exact else res[0]
    return {"name": best["name"], "lat": best["lat"], "lon": best["lon"]}


def forecast(lat, lon):
    return cached(f"fc3:{lat:.2f},{lon:.2f}", 900, lambda: http_json("https://api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 7,
        "current": "is_day,temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "hourly": "temperature_2m,precipitation_probability,weather_code", "forecast_hours": 24,
        "daily": "sunrise,sunset,weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
                 "precipitation_probability_max,wind_speed_10m_max,uv_index_max"}))


def climate(lat, lon, month):
    def fetch():
        y = date.today().year - 1
        return http_json("https://archive-api.open-meteo.com/v1/archive", {
            "latitude": lat, "longitude": lon, "timezone": "auto", "start_date": f"{y-9}-01-01",
            "end_date": f"{y}-12-31", "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum"})["daily"]
    d = cached(f"cl:{lat:.1f},{lon:.1f}", 30 * 86400, fetch)
    hi, lo, rain = [], [], {}
    for i, t in enumerate(d["time"]):
        if int(t[5:7]) == month and d["temperature_2m_max"][i] is not None:
            hi.append(d["temperature_2m_max"][i]); lo.append(d["temperature_2m_min"][i])
            rain[t[:4]] = rain.get(t[:4], 0) + (d["precipitation_sum"][i] or 0)
    return {"years": f"{d['time'][0][:4]}-{d['time'][-1][:4]}", "avg_high": statistics.mean(hi),
            "avg_low": statistics.mean(lo), "avg_rain": statistics.mean(rain.values())}


def derive_alerts(fc):
    """Threshold-based heads-up (NOT an official warning). Returns [(day, kind, detail)]."""
    out, d = [], fc["daily"]
    for i, day in enumerate(d["time"]):
        hi, lo = d["temperature_2m_max"][i], d["temperature_2m_min"][i]
        rain, wind = d["precipitation_sum"][i] or 0, d["wind_speed_10m_max"][i] or 0
        uv, code = d["uv_index_max"][i] or 0, d["weather_code"][i]
        if hi >= 40: out.append((day, "Extreme heat", f"High of {hi:.0f}°C. Avoid midday sun; drink water."))
        elif hi >= 37: out.append((day, "Heat", f"High of {hi:.0f}°C. Limit strenuous outdoor activity."))
        if lo <= 0: out.append((day, "Frost", f"Low of {lo:.0f}°C."))
        if rain >= 115: out.append((day, "Very heavy rain", f"{rain:.0f} mm expected. Flooding possible."))
        elif rain >= 65: out.append((day, "Heavy rain", f"{rain:.0f} mm expected."))
        if wind >= 60: out.append((day, "Strong wind", f"Gusts up to {wind:.0f} km/h."))
        if uv >= 8: out.append((day, "High UV", f"UV index {uv:.0f}. Use sunscreen."))
        if code in (95, 96, 99): out.append((day, "Thunderstorm", WMO[code].capitalize() + " possible."))
    return out


def parse(msg):
    m = msg.lower()
    f = re.search(r"\b(?:in|for|at|near|of)\s+([a-zA-Z .'-]{2,40}?)(?:\s+(?:today|tomorrow|tonight|this|next|now|"
                  r"right|in|during|on)\b|[?.,!]|$)", msg, re.I)
    month = next((i + 1 for i, n in enumerate(MONTHS) if n in m), None)
    if month or any(w in m for w in ["climate", "average", "usually", "normally", "typical", "historically"]):
        intent = "climate"
    elif any(w in m for w in ["alert", "warning", "danger", "safe", "heatwave", "heat wave", "cyclone", "flood"]):
        intent = "alerts"
    else:
        intent = "forecast"
    day = "week" if any(w in m for w in ["week", "7 day"]) else "tomorrow" if "tomorrow" in m else \
          "today" if any(w in m for w in ["today", "now", "tonight"]) else "default"
    return {"intent": intent, "location": f.group(1).strip() if f else None,
            "month": month or date.today().month, "day": day, "rain": any(w in m for w in ["rain", "umbrella"])}


def day_line(fc, i):
    d = fc["daily"]
    return (f"{d['time'][i]}: {WMO.get(d['weather_code'][i], 'n/a')}, {d['temperature_2m_min'][i]:.0f}-"
            f"{d['temperature_2m_max'][i]:.0f}°C, rain chance {d['precipitation_probability_max'][i]}% "
            f"({d['precipitation_sum'][i]} mm), wind up to {d['wind_speed_10m_max'][i]:.0f} km/h")


def compose(p, place, fc, cl, alerts):
    if p["intent"] == "climate":
        return (f"Climate for {place}, {MONTHS[p['month']-1].title()} (average of {cl['years']}):\n"
                f"• Typical high {cl['avg_high']:.1f}°C, low {cl['avg_low']:.1f}°C\n"
                f"• Average monthly rainfall: {cl['avg_rain']:.0f} mm\n"
                "This is long-term climate, not a forecast for a specific day.")
    c, lines = fc["current"], []
    if p["intent"] == "forecast":
        lines.append(f"Now in {place}: {c['temperature_2m']:.0f}°C (feels {c['apparent_temperature']:.0f}°C), "
                     f"{WMO.get(c['weather_code'], 'n/a')}, humidity {c['relative_humidity_2m']}%.")
        idx = {"today": [0], "tomorrow": [1], "week": range(7), "default": [0, 1]}[p["day"]]
        lines += [day_line(fc, i) for i in idx]
        if p["rain"]:
            pr = fc["daily"]["precipitation_probability_max"][1 if p["day"] == "tomorrow" else 0]
            lines.append(("Yes, carry an umbrella" if pr and pr >= 40 else "Rain looks unlikely") + f" (max chance {pr}%).")
    lines.append("\nHeads-up (derived from forecast thresholds):" if alerts else "\nNo threshold-based alerts in the next 7 days.")
    lines += [f"⚠ {d} {k}: {t}" for d, k, t in alerts]
    if alerts:
        lines.append("For official warnings, check IMD or your national weather service.")
    return "\n".join(lines)


def llm_phrase(msg, facts):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    body = json.dumps({"model": MODEL, "max_tokens": 600,
        "system": "You are WeatherGPT. Use ONLY the DATA given; never invent numbers. Be concise, express "
                  "uncertainty as probabilities, say alerts are derived not official, keep forecast and climate separate.",
        "messages": [{"role": "user", "content": f"Question: {msg}\n\nDATA:\n{facts}"}]}).encode()
    try:
        r = http_json("https://api.anthropic.com/v1/messages", data=body, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        return r["content"][0]["text"]
    except Exception:
        return None


def answer(msg, context_location=None):
    m = re.search(r"compare\s+(.+?)\s+(?:and|vs|versus|with)\s+([a-zA-Z .'-]+?)\s*[?.!]*$", msg, re.I)
    if m:
        return {"reply": compare(m.group(1).strip(), m.group(2).strip()), "location": None}
    p = parse(msg)
    query = p["location"] or context_location
    if not query:
        return {"reply": "Which city? Try: \"Will it rain in Chennai tomorrow?\"", "location": None}
    g = geocode(query)
    if not g:
        return {"reply": f"I couldn't find a place called \"{query}\".", "location": context_location}
    fc = forecast(g["lat"], g["lon"])
    cl = climate(g["lat"], g["lon"], p["month"]) if p["intent"] == "climate" else None
    text = compose(p, g["name"], fc, cl, derive_alerts(fc))
    return {"reply": llm_phrase(msg, text) or text, "location": g["name"].split(",")[0], "place": g}


def air_quality(lat, lon):
    try:
        return cached(f"aq:{lat:.2f},{lon:.2f}", 1800, lambda: http_json(
            "https://air-quality-api.open-meteo.com/v1/air-quality",
            {"latitude": lat, "longitude": lon, "current": "us_aqi,pm2_5"}))["current"]
    except Exception:
        return None


def aqi_label(v):
    for lim, name in [(50, "Good"), (100, "Moderate"), (150, "Unhealthy for sensitive groups"),
                      (200, "Unhealthy"), (300, "Very unhealthy")]:
        if v <= lim:
            return name
    return "Hazardous"


def tips(temp, feels, rain, uv, wind, aqi):
    t = []
    if feels >= 35: t.append("Hot and humid: wear light cotton, carry water, avoid 12-4 pm outdoors.")
    elif feels >= 25: t.append("Warm: light, breathable clothes are fine.")
    elif feels >= 15: t.append("Mild: a light layer will do.")
    else: t.append("Cold: wear a jacket and layers.")
    if rain and rain >= 40: t.append(f"Rain chance {rain}%: carry an umbrella or raincoat.")
    if uv and uv >= 6: t.append(f"UV index {uv:.0f}: sunscreen, cap or sunglasses.")
    if wind and wind >= 40: t.append("Windy: secure loose items; careful on two-wheelers.")
    if aqi and aqi >= 101: t.append("Poor air quality: consider a mask and limit outdoor exercise.")
    if rain is not None and rain < 30 and 15 <= feels <= 32 and (not aqi or aqi <= 100):
        t.append("Good conditions for a walk or outdoor exercise.")
    return t


def dashboard(g):
    """Structured data for the UI: current, hourly, 7-day outlook, air quality, sun times, tips, alerts."""
    fc = forecast(g["lat"], g["lon"]); d = fc["daily"]; c = fc["current"]; h = fc.get("hourly", {"time": []})
    days = [{"date": d["time"][i], "code": d["weather_code"][i], "desc": WMO.get(d["weather_code"][i], ""),
             "hi": d["temperature_2m_max"][i], "lo": d["temperature_2m_min"][i],
             "rain": d["precipitation_probability_max"][i], "mm": d["precipitation_sum"][i]} for i in range(len(d["time"]))]
    hours = [{"t": h["time"][i][11:16], "temp": h["temperature_2m"][i], "rain": h["precipitation_probability"][i],
              "code": h["weather_code"][i]} for i in range(len(h["time"]))]
    aq = air_quality(g["lat"], g["lon"])
    aqi = aq["us_aqi"] if aq else None
    return {"name": g["name"], "lat": g["lat"], "lon": g["lon"], "temp": c["temperature_2m"],
            "feels": c["apparent_temperature"], "humidity": c["relative_humidity_2m"], "wind": c["wind_speed_10m"],
            "code": c["weather_code"], "desc": WMO.get(c["weather_code"], ""), "is_day": c.get("is_day", 1),
            "uv": d["uv_index_max"][0], "sunrise": (d.get("sunrise") or [""])[0][11:16],
            "sunset": (d.get("sunset") or [""])[0][11:16], "days": days, "hours": hours,
            "aqi": aqi, "aqi_label": aqi_label(aqi) if aqi is not None else None,
            "tips": tips(c["temperature_2m"], c["apparent_temperature"], days[0]["rain"], d["uv_index_max"][0], c["wind_speed_10m"], aqi),
            "alerts": [{"day": a, "kind": k, "detail": t} for a, k, t in derive_alerts(fc)]}


def compare(a, b):
    rows = []
    for q in (a, b):
        g = geocode(q)
        if not g:
            return f"I couldn't find \"{q}\"."
        fc = forecast(g["lat"], g["lon"]); d = fc["daily"]
        rows.append(f"{g['name'].split(',')[0]}: now {fc['current']['temperature_2m']:.0f}°C, today {d['temperature_2m_min'][0]:.0f}-"
                    f"{d['temperature_2m_max'][0]:.0f}°C, rain chance {d['precipitation_probability_max'][0]}%, "
                    f"{WMO.get(d['weather_code'][0], '')}")
    return "Comparison (today):\n" + "\n".join(rows)
