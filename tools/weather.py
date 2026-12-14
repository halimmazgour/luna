"""Weather from Open-Meteo: free, no key, no account (https://open-meteo.com)."""

from datetime import date

import httpx

from registry import tool

# WMO weather codes -> plain words
CONDITIONS = {
    0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "heavy freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "heavy freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "violent showers", 85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "severe thunderstorm with hail",
}


def _find_place(city: str) -> dict:
    """City name -> {name, country, latitude, longitude}.

    Open-Meteo's lookup only knows exact names ("Ben Guerir" but not "Benguerir"), so if it
    finds nothing we ask OpenStreetMap, which knows other spellings ("Benguerir", "Marakech", "Tanger").
    """
    resp = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": city, "count": 1, "language": "en"}, timeout=10)
    resp.raise_for_status()
    results = resp.json().get("results")
    # Open-Meteo matches prefixes ("Tanger" -> Tangerang, Indonesia), so only trust a real name match.
    simple = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
    if results and simple(results[0]["name"]) == simple(city):
        return results[0]

    resp = httpx.get("https://nominatim.openstreetmap.org/search", timeout=10,
                     headers={"User-Agent": "LunaPersonalAssistant/1.0"},  # OpenStreetMap asks apps to name themselves
                     params={"q": city, "format": "jsonv2", "limit": 1, "accept-language": "en",
                             "featureType": "settlement", "addressdetails": 1})
    resp.raise_for_status()
    found = resp.json()
    if not found:
        raise LookupError(f"Couldn't find a place called '{city}'. Check the spelling or try a nearby big city.")
    place, address = found[0], found[0].get("address", {})
    name = next((address[k] for k in ("city", "town", "village", "municipality") if address.get(k)), city.title())
    return {"name": name, "country": address.get("country"),
            "latitude": float(place["lat"]), "longitude": float(place["lon"])}


@tool
def get_weather(city: str, days: int = 1) -> str:
    """Get the current weather and forecast for a city: temperature, feels-like, rain chance, wind.

    Args:
        city: City name, e.g. "Casablanca" or "Paris". Just the city, no country needed.
        days: How many days of forecast, 1 (today) to 7.
    """
    place = _find_place(city)
    days = max(1, min(int(days), 7))
    resp = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
        "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": days,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
    })
    resp.raise_for_status()
    data = resp.json()
    now, daily = data["current"], data["daily"]

    where = ", ".join(p for p in (place["name"], place.get("country")) if p)
    lines = [
        f"{where} right now ({now['time'][11:16]} local): {CONDITIONS.get(now['weather_code'], 'unknown')}, "
        f"{now['temperature_2m']:.0f}°C (feels like {now['apparent_temperature']:.0f}°C), "
        f"humidity {now['relative_humidity_2m']}%, wind {now['wind_speed_10m']:.0f} km/h"
        + (f", {now['precipitation']} mm rain" if now["precipitation"] else "") + "."
    ]
    for i, day in enumerate(daily["time"]):
        label = "Today" if i == 0 else date.fromisoformat(day).strftime("%A %d %b")
        lines.append(f"{label}: {CONDITIONS.get(daily['weather_code'][i], 'unknown')}, "
                     f"{daily['temperature_2m_min'][i]:.0f} to {daily['temperature_2m_max'][i]:.0f}°C, "
                     f"{daily['precipitation_probability_max'][i] or 0}% chance of rain.")
    return "\n".join(lines)
