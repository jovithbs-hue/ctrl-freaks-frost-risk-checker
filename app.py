import math
import os
from datetime import datetime
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from lambda_function import calculate_frost_risk

app = FastAPI(title="Frost Risk Checker")
OPENWEATHER_API_KEY = os.environ.get("OPENWEATHER_API_KEY", "")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "ctrl-freaks-frost-alerts")
HISTORY = []


def kelvin_to_celsius(temp_k: float) -> float:
    return temp_k - 273.15


def estimate_dew_point_c(temp_c: float, humidity: float) -> float:
    rh = max(1.0, min(100.0, humidity))
    a = 17.27
    b = 237.7
    gamma = (a * temp_c) / (b + temp_c) + math.log(rh / 100.0)
    return (b * gamma) / (a - gamma)


class Reading(BaseModel):
    location: str = "Farm Plot 1"
    temperature_c: float
    humidity: float
    phone_topic: str = NTFY_TOPIC


def send_alert(topic, location, res):
    if res["risk_level"] == "NONE":
        return {"sent": False, "channel": "none"}
    prio = {"LOW": "default", "MODERATE": "high", "HIGH": "urgent"}.get(res["risk_level"], "default")
    msg = f"[{res['risk_level']} FROST RISK] {location} | Temp {res['temperature_c']}C | Dew {res['dew_point_c']}C"
    r = requests.post(
        f"https://ntfy.sh/{topic}",
        data=msg.encode("utf-8"),
        headers={"Title": "Frost Alert", "Priority": prio},
        timeout=5,
    )
    return {"sent": r.ok, "channel": f"ntfy.sh/{topic}"}


def record(location, temp_c, humidity, topic):
    dew_c = estimate_dew_point_c(temp_c, humidity)
    res = calculate_frost_risk(temp_c, dew_c)
    alert = send_alert(topic, location, res)
    row = {
        "time": datetime.now().strftime("%H:%M:%S"),
        "location": location,
        "humidity": humidity,
        **res,
        "alert": alert,
    }
    HISTORY.insert(0, row)
    return row


@app.post("/api/reading")
def api_reading(r: Reading):
    return record(r.location, r.temperature_c, r.humidity, r.phone_topic)


@app.get("/api/live-weather")
def api_live(lat: float = 17.3753, lon: float = 78.4744, phone_topic: str = NTFY_TOPIC):
    if not OPENWEATHER_API_KEY:
        raise HTTPException(status_code=400, detail="OPENWEATHER_API_KEY not set")
    url = f"https://api.openweathermap.org/data/2.5/weather?lat={lat}&lon={lon}&appid={OPENWEATHER_API_KEY}"
    data = requests.get(url, timeout=8).json()
    return record(
        data.get("name", "Field"),
        kelvin_to_celsius(float(data["main"]["temp"])),
        float(data["main"]["humidity"]),
        phone_topic,
    )


@app.get("/api/history")
def api_history():
    return {"readings": HISTORY[:20]}


@app.get("/", response_class=HTMLResponse)
def home():
    return """<!doctype html><html><body style="font-family:sans-serif;background:#0f172a;color:#fff;padding:24px">
    <h2>Frost Risk Live Monitor</h2>
    <input id="loc" value="Hyderabad Farm Plot 1"><br><br>
    <input id="t" value="1.2" placeholder="Temp C"> <input id="h" value="92" placeholder="Humidity %"><br><br>
    <input id="top" value="ctrl-freaks-frost-alerts"><br><br>
    <button onclick="sendR()">Send Reading & Alert Phone</button>
    <button onclick="liveW()">Fetch Live Weather</button>
    <p id="out"></p><div id="list"></div>
    <script>
    async function sendR(){
      const r = await fetch('/api/reading',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:loc.value,temperature_c:+t.value,humidity:+h.value,phone_topic:top.value})});
      const d = await r.json(); out.innerText = 'Risk: '+d.risk_level+' | Alert sent: '+d.alert.sent; loadH();
    }
    async function liveW(){
      const r = await fetch('/api/live-weather?lat=17.3753&lon=78.4744&phone_topic='+encodeURIComponent(top.value));
      const d = await r.json(); out.innerText = d.detail || ('Live '+d.location+': '+d.temperature_c+'C -> '+d.risk_level); loadH();
    }
    async function loadH(){
      const r = await fetch('/api/history'); const d = await r.json();
      list.innerHTML = d.readings.map(x=>`<p><b>${x.risk_level}</b> ${x.location} ${x.temperature_c}C ${x.humidity}% (${x.time})</p>`).join('');
    }
    loadH();
    </script></body></html>"""
