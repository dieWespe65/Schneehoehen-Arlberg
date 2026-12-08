#!/usr/bin/env python3
"""Taegliche Schneemeldung Arlberg (Ulmerhuette und Kapall) per ntfy aufs Handy.

Schneehoehen: avalanche.report (LWD Tirol). Wetter: Open-Meteo.com (CC BY 4.0).
Nur Python-Standardbibliothek noetig. Ohne NTFY_TOPIC wird nur ausgegeben.
"""
import json
import os
import sys
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone

STATIONEN_URL = "https://static.avalanche.report/weather_stations/stations.geojson"
WETTER_URL = "https://api.open-meteo.com/v1/forecast?"

# Anzeigename -> Stationsname in den Daten
STATIONEN = {"Ulmerhütte": "Ulmerhütte", "Kapall": "Kapall Schneestation"}


def hole_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "arlberg-schnee/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def wetter_text(code) -> str:
    if code is None:
        return "unbekannt"
    for grenze, text in [(0, "sonnig"), (2, "teils bewölkt"), (3, "bedeckt"), (48, "Nebel"),
                         (67, "Regen"), (77, "Schneefall"), (82, "Regenschauer"),
                         (86, "Schneeschauer")]:
        if code <= grenze:
            return text
    return "Gewitter"


def zahl(wert, einheit="", vorzeichen=False) -> str:
    if wert is None:
        return "?"
    n = round(wert)
    return (f"{n:+d}" if vorzeichen and n else str(n)) + einheit


def schnee_zeile(p: dict) -> str:
    stand = datetime.fromisoformat(p["date"])
    text = f"Schnee {zahl(p.get('HS'), ' cm')} (24 h: {zahl(p.get('HSD24'), ' cm', True)})"
    alter = datetime.now(timezone.utc) - stand
    if alter.total_seconds() > 6 * 3600:
        text += f" - ACHTUNG alter Wert vom {stand:%d.%m. %H:%M}"
    return text


def wetter_zeilen(station: dict) -> list[str]:
    lon, lat, hoehe = station["geometry"]["coordinates"][:3]
    q = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "elevation": hoehe,
        "current": "temperature_2m,weather_code",
        "daily": "weather_code,snowfall_sum,temperature_2m_max,temperature_2m_min,wind_gusts_10m_max",
        "timezone": "Europe/Vienna", "forecast_days": 4,
    })
    w = hole_json(WETTER_URL + q)
    c, d = w["current"], w["daily"]
    zeilen = [f"Jetzt: {wetter_text(c['weather_code'])}, {zahl(c['temperature_2m'], '°')}"]
    for i, tag in enumerate(d["time"]):
        name = "Heute" if i == 0 else ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][
            datetime.fromisoformat(tag).weekday()]
        zeilen.append(
            f"{name}: {wetter_text(d['weather_code'][i])}, "
            f"{zahl(d['temperature_2m_min'][i])}/{zahl(d['temperature_2m_max'][i], '°')}, "
            f"neu {zahl(d['snowfall_sum'][i], ' cm')}, Böen {zahl(d['wind_gusts_10m_max'][i])}"
        )
    return zeilen


def baue_nachricht() -> str:
    daten = hole_json(STATIONEN_URL)
    stationen = {nfc(f["properties"]["name"]): f for f in daten["features"]}
    bloecke = []
    for anzeige, name in STATIONEN.items():
        station = stationen.get(nfc(name))
        if not station:
            bloecke.append(f"{anzeige}: keine Stationsdaten")
            continue
        zeilen = [anzeige.upper(), schnee_zeile(station["properties"])]
        try:
            zeilen += wetter_zeilen(station)
        except Exception as e:  # Schneehoehe trotzdem senden
            zeilen.append(f"Wetter nicht verfügbar ({type(e).__name__})")
        bloecke.append("\n".join(zeilen))
    return "\n\n".join(bloecke)


def benachrichtige(titel: str, text: str) -> None:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        if os.environ.get("GITHUB_ACTIONS"):
            raise SystemExit("NTFY_TOPIC fehlt: bitte als Repository-Secret anlegen.")
        print(titel)
        print(text)
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=text.encode("utf-8"),
        headers={"Title": titel},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).close()


def main() -> int:
    benachrichtige("Schnee Arlberg", baue_nachricht())
    return 0


if __name__ == "__main__":
    sys.exit(main())
