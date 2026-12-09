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
from datetime import datetime, timedelta, timezone

STATIONEN_URL = "https://static.avalanche.report/weather_stations/stations.geojson"
ARCHIV_URL = "https://static.avalanche.report/weather_stations/{tag}_05-00_stations.geojson"
BILD = "schnee.png"
TAGE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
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


def wetter_zeilen(station: dict) -> tuple[list[str], dict]:
    lon, lat, hoehe = station["geometry"]["coordinates"][:3]
    q = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "elevation": hoehe,
        "current": "temperature_2m,weather_code",
        "daily": "weather_code,snowfall_sum,temperature_2m_max,temperature_2m_min",
        "timezone": "Europe/Vienna", "forecast_days": 7,
    })
    w = hole_json(WETTER_URL + q)
    c, d = w["current"], w["daily"]
    zeilen = [f"Jetzt: {wetter_text(c['weather_code'])}, {zahl(c['temperature_2m'], '°')}"]
    for i, tag in enumerate(d["time"][:4]):
        name = "Heute" if i == 0 else ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][
            datetime.fromisoformat(tag).weekday()]
        zeilen.append(
            f"{name}: {wetter_text(d['weather_code'][i])}, "
            f"{zahl(d['temperature_2m_min'][i])}/{zahl(d['temperature_2m_max'][i], '°')}, "
            f"neu {zahl(d['snowfall_sum'][i], ' cm')}"
        )
    return zeilen, d


def verlauf(name: str, archiv: dict) -> list:
    """[(Datum, Schneehoehe), ...] der letzten Tage am Morgen"""
    punkte = []
    for tag, stationen in archiv.items():
        f = stationen.get(nfc(name))
        hs = f["properties"].get("HS") if f else None
        if hs is not None:
            punkte.append((tag, float(hs)))
    return sorted(punkte)


def hole_archiv() -> dict:
    archiv = {}
    for n in range(7, 0, -1):
        tag = (datetime.now(timezone.utc) - timedelta(days=n)).date()
        try:
            daten = hole_json(ARCHIV_URL.format(tag=tag.isoformat()))
            archiv[tag] = {nfc(f["properties"]["name"]): f for f in daten["features"]}
        except Exception:
            pass  # Tag ohne Archivdatei einfach auslassen
    return archiv


def baue_nachricht() -> tuple[str, dict]:
    daten = hole_json(STATIONEN_URL)
    stationen = {nfc(f["properties"]["name"]): f for f in daten["features"]}
    archiv = hole_archiv()
    grafik = {}
    bloecke = []
    for anzeige, name in STATIONEN.items():
        station = stationen.get(nfc(name))
        if not station:
            bloecke.append(f"{anzeige}: keine Stationsdaten")
            continue
        zeilen = [anzeige.upper(), schnee_zeile(station["properties"])]
        hist = verlauf(name, archiv)
        hs = station["properties"].get("HS")
        if hs is not None:
            hist.append((datetime.now(timezone.utc).date(), float(hs)))
        grafik[anzeige] = {"hist": hist, "fc": None}
        try:
            z, d = wetter_zeilen(station)
            zeilen += z
            grafik[anzeige]["fc"] = d
        except Exception as e:  # Schneehoehe trotzdem senden
            zeilen.append(f"Wetter nicht verfügbar ({type(e).__name__})")
        bloecke.append("\n".join(zeilen))
    return "\n\n".join(bloecke), grafik



def _stil():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt, {"linie": "#1f6fb5", "text": "#1d2a33", "grau": "#8a98a3", "gitter": "#e3e8ec", "weiss": "#ffffff"}


def _achse(ax, f):
    ax.set_facecolor(f["weiss"])
    ax.grid(axis="y", color=f["gitter"], lw=0.8)
    ax.set_axisbelow(True)
    for seite in ("top", "right", "left"):
        ax.spines[seite].set_visible(False)
    ax.spines["bottom"].set_color("#cfd6dc")
    ax.tick_params(axis="both", length=0, labelsize=8, labelcolor=f["text"])


def sende_bild(pfad: str, titel: str) -> None:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print(f"Grafik gespeichert: {pfad}")
        return
    with open(pfad, "rb") as f:
        req = urllib.request.Request(
            f"https://ntfy.sh/{topic}", data=f.read(), method="PUT",
            headers={"Filename": os.path.basename(pfad), "Title": titel, "Content-Type": "image/png"})
    urllib.request.urlopen(req, timeout=60).close()


def zeichne(grafik: dict) -> bool:
    try:
        plt, f = _stil()
    except ImportError:
        return False
    n = len(grafik)
    fig, achsen = plt.subplots(n, 2, figsize=(9, 3.3 * n + 0.7), facecolor=f["weiss"], squeeze=False)
    for zeile, (name, g) in enumerate(grafik.items()):
        ax = achsen[zeile][0]
        _achse(ax, f)
        hist = g["hist"]
        if hist:
            x = list(range(len(hist)))
            y = [v for _, v in hist]
            ax.plot(x, y, color=f["linie"], lw=2)
            ax.scatter(x, y, s=30, color=f["linie"], edgecolor=f["weiss"], linewidth=1.3, zorder=3)
            ax.annotate(f"{y[-1]:.0f}", (x[-1], y[-1]), xytext=(0, 8), textcoords="offset points",
                        ha="center", fontsize=10, fontweight="bold", color=f["text"])
            ax.set_xticks(x)
            ax.set_xticklabels([("heute" if i == len(hist) - 1 else f"{t:%d.%m.}") for i, (t, _) in enumerate(hist)],
                               rotation=45, ha="right")
            ax.set_ylim(max(0, min(y) - 8), max(y) + 10)
        ax.set_title(f"{name}: Schneehöhe in cm", loc="left", fontsize=10, fontweight="bold", color=f["text"])
        ax = achsen[zeile][1]
        _achse(ax, f)
        d = g["fc"]
        if d:
            snow = [v or 0 for v in d["snowfall_sum"]]
            x = list(range(len(snow)))
            ax.bar(x, snow, color=f["linie"], width=0.6)
            for i, v in enumerate(snow):
                ax.annotate(f"{v:.0f}", (i, v), xytext=(0, 3), textcoords="offset points", ha="center",
                            fontsize=9, color=f["text"])
            ax.set_xticks(x)
            ax.set_xticklabels(["heute" if i == 0 else TAGE[datetime.fromisoformat(t).weekday()]
                                for i, t in enumerate(d["time"])])
            ax.set_ylim(0, max(10, max(snow) * 1.2))
        else:
            ax.text(0.5, 0.5, "Prognose nicht verfügbar", ha="center", color=f["grau"], transform=ax.transAxes)
        ax.set_title("Neuschnee-Prognose in cm", loc="left", fontsize=10, fontweight="bold", color=f["text"])
    fig.tight_layout()
    fig.savefig(BILD, dpi=150, facecolor=f["weiss"])
    plt.close(fig)
    return True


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
    text, grafik = baue_nachricht()
    benachrichtige("Schnee Arlberg", text)
    try:
        if zeichne(grafik):
            sende_bild(BILD, "Schnee Arlberg Grafik")
    except Exception as e:  # Text wurde schon gesendet
        print(f"Grafik nicht gesendet: {type(e).__name__}: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
