"""Hava durumu araçları.

* OpenWeatherProvider: OpenWeather API (anahtar yoksa `available` False).
* MockWeatherProvider: deterministik, güvenli fallback.
* MGMProvider: MGM (Meteoroloji Genel Müdürlüğü) için genişletilebilir iskelet.
* WeatherService: sağlayıcıları sırayla dener, hata olursa mock'a düşer.

Yeni kaynak eklemek için `WeatherProvider`'ı miras alıp `get_current` ve `get_forecast`
yazmak yeterlidir.
"""
from __future__ import annotations

import math
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import requests
except ImportError:  # requests kurulu değilse mock yine çalışsın
    requests = None  # type: ignore

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None  # type: ignore

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_APPID_QUERY_RE = re.compile(r"([?&]appid=)[^&\s'\"]+", flags=re.IGNORECASE)


def _parse_env_file_fallback(env_path: Path) -> bool:
    """python-dotenv yoksa .env dosyasından tanımlı olmayan değişkenleri güvenli şekilde yükler."""
    if not env_path.is_file():
        return False
    loaded_any = False
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if key.startswith("export "):
                key = key[len("export "):].strip()
            if not key:
                continue
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key not in os.environ:
                os.environ[key] = val
                loaded_any = True
    except OSError:
        return False
    return loaded_any


def load_project_env(override: bool = False) -> bool:
    """Proje kökündeki `.env` dosyasını yükler (varsayılan olarak mevcut ortam değişkenlerini ezmez)."""
    env_path = _PROJECT_ROOT / ".env"
    if load_dotenv is not None:
        loaded = False
        if env_path.is_file():
            loaded = bool(load_dotenv(dotenv_path=env_path, override=override))
        if not loaded:
            loaded = bool(load_dotenv(override=override))
        return loaded
    return _parse_env_file_fallback(env_path)


load_project_env()


def _sanitize_error_text(text: str) -> str:
    return _APPID_QUERY_RE.sub(r"\1***", str(text))


def _format_openweather_error(exc: Exception, context: str = "OpenWeather") -> str:
    resp = getattr(exc, "response", None)
    status_code = getattr(resp, "status_code", None)
    if status_code == 401:
        return (
            f"{context} HTTP 401 (Yetkisiz): OPENWEATHER_API_KEY geçersiz veya henüz aktifleşmemiş "
            "(yeni anahtarların etkinleşmesi birkaç saat sürebilir)."
        )
    if status_code == 404:
        return f"{context} HTTP 404 (Bulunamadı): İstenen konum/şehir için veri bulunamadı."
    if status_code == 429:
        return f"{context} HTTP 429 (Limit Aşıldı): OpenWeatherMap API istek limiti doldu."
    if isinstance(status_code, int):
        return f"{context} HTTP {status_code}: Sunucu veya istek hatası."

    exc_name = type(exc).__name__.lower()
    if "timeout" in exc_name or isinstance(exc, TimeoutError):
        return f"{context} bağlantı zaman aşımı: OpenWeatherMap sunucusu yanıt vermedi."
    if "connection" in exc_name or isinstance(exc, ConnectionError):
        return f"{context} ağ/bağlantı hatası: {_sanitize_error_text(str(exc))}"
    return f"{context} isteği başarısız: {_sanitize_error_text(str(exc))}"


# Popüler Türkiye tarım şehirleri yedek koordinat tablosu (enlem, boylam)
TURKEY_CITY_COORDS: Dict[str, Tuple[float, float]] = {
    "Bursa": (40.19, 29.06),
    "Antalya": (36.89, 30.71),
    "Adana": (37.00, 35.32),
    "Konya": (37.87, 32.49),
    "İzmir": (38.42, 27.14),
    "Mersin": (36.80, 34.63),
    "Şanlıurfa": (37.16, 38.79),
    "Manisa": (38.61, 27.43),
    "Aydın": (37.84, 27.85),
    "Ankara": (39.93, 32.86),
    "Eskişehir": (39.78, 30.52),
    "Samsun": (41.29, 36.33),
    "Hatay": (36.20, 36.16),
    "Gaziantep": (37.07, 37.38),
    "Balıkesir": (39.65, 27.88),
    "Çanakkale": (40.15, 26.41),
    "Tekirdağ": (40.98, 27.51),
    "Edirne": (41.68, 26.56),
    "Kayseri": (38.73, 35.49),
    "Denizli": (37.77, 29.09),
    "Isparta": (37.76, 30.55),
    "Diyarbakır": (37.91, 40.24),
    "Sakarya": (40.78, 30.40),
    "Niğde": (37.97, 34.68),
    "Aksaray": (38.37, 34.03),
    "Tokat": (40.31, 36.55),
    "Muğla": (37.22, 28.36),
    "Malatya": (38.35, 38.31),
    "İstanbul": (41.01, 28.98),
}

_TR_CHAR_MAP = str.maketrans({
    "İ": "i", "I": "i", "ı": "i",
    "Ş": "s", "ş": "s",
    "Ğ": "g", "ğ": "g",
    "Ü": "u", "ü": "u",
    "Ö": "o", "ö": "o",
    "Ç": "c", "ç": "c",
})


def _normalize_location_name(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().translate(_TR_CHAR_MAP).lower())


_TURKEY_CITY_INDEX: Dict[str, Tuple[str, float, float]] = {
    _normalize_location_name(city): (city, coords[0], coords[1])
    for city, coords in TURKEY_CITY_COORDS.items()
}


class WeatherError(Exception):
    pass


@dataclass
class WeatherData:
    temp_c: float
    humidity: float            # %
    wind_ms: float
    rain_mm: float             # son/ilgili periyot yağışı
    source: str                # openweather | mock | mgm
    timestamp: datetime = field(default_factory=datetime.now)
    temp_min_c: Optional[float] = None
    temp_max_c: Optional[float] = None
    description: str = ""
    is_fallback: bool = False

    def et0_estimate(self) -> float:
        """Basit günlük ET0 tahmini (mm/gün), Hargreaves benzeri.
        Min/max yoksa temp ± 5 kullanılır. Yaklaşık değerdir."""
        tmax = self.temp_max_c if self.temp_max_c is not None else self.temp_c + 5
        tmin = self.temp_min_c if self.temp_min_c is not None else self.temp_c - 5
        ra = 15.0  # MJ/m2/gün ~ orta enlem yaz için sabit yaklaşım
        et0 = 0.0023 * (self.temp_c + 17.8) * math.sqrt(max(tmax - tmin, 0.0)) * ra * 0.408
        # rüzgar ve nem düzeltmesi
        et0 *= (1 + 0.03 * self.wind_ms) * (1.2 - self.humidity / 250)
        return round(max(0.0, et0), 2)


class WeatherProvider(ABC):
    name = "base"

    @property
    def available(self) -> bool:
        return True

    @property
    def unavailable_reason(self) -> Optional[str]:
        return None

    @abstractmethod
    def get_current(self, lat: float, lon: float) -> WeatherData: ...

    @abstractmethod
    def get_forecast(self, lat: float, lon: float, hours: int = 24) -> List[WeatherData]: ...


class OpenWeatherProvider(WeatherProvider):
    name = "openweather"
    BASE = "https://api.openweathermap.org/data/2.5"
    GEO_BASE = "https://api.openweathermap.org/geo/1.0"

    def __init__(self, api_key: Optional[str] = None, timeout: float = 8.0, session=None):
        raw_key = api_key if api_key is not None else os.getenv("OPENWEATHER_API_KEY", "")
        self.api_key = str(raw_key).strip()
        self.timeout = timeout
        self.session = session or (requests.Session() if requests else None)

    @property
    def available(self) -> bool:
        return bool(self.api_key) and self.session is not None

    @property
    def unavailable_reason(self) -> Optional[str]:
        if self.session is None:
            return "'requests' kütüphanesi kurulu değil."
        if not self.api_key:
            return ".env / ortam değişkenlerinde OPENWEATHER_API_KEY tanımlı değil veya boş."
        return None

    def _get(self, endpoint: str, lat: float, lon: float) -> dict:
        if not self.available:
            raise WeatherError(self.unavailable_reason or "OpenWeather API anahtarı yok veya requests kurulu değil")
        try:
            r = self.session.get(f"{self.BASE}/{endpoint}", timeout=self.timeout,
                                 params={"lat": lat, "lon": lon, "appid": self.api_key,
                                         "units": "metric", "lang": "tr"})
            r.raise_for_status()
            return r.json()
        except Exception as e:  # ağ, HTTP, JSON hataları
            raise WeatherError(_format_openweather_error(e, context="OpenWeather")) from e

    def geocode(self, city: str, country: str = "") -> Dict[str, Any]:
        """OpenWeatherMap Geocoding API (/geo/1.0/direct) ile şehir/ülkeyi enlem/boylama çevirir."""
        if not self.available:
            raise WeatherError(self.unavailable_reason or "OpenWeather API anahtarı yok veya requests kurulu değil")
        city_clean = (city or "").strip()
        country_clean = (country or "").strip()
        if not city_clean:
            raise WeatherError("Şehir adı boş olamaz.")
        query = f"{city_clean},{country_clean}" if country_clean else city_clean
        try:
            r = self.session.get(
                f"{self.GEO_BASE}/direct",
                timeout=self.timeout,
                params={"q": query, "limit": 1, "appid": self.api_key},
            )
            r.raise_for_status()
            payload = r.json()
        except Exception as e:
            raise WeatherError(_format_openweather_error(e, context="OpenWeather Geocoding")) from e

        if not isinstance(payload, list) or not payload:
            raise WeatherError(f"OpenWeather Geocoding: '{query}' konumu bulunamadı.")
        top = payload[0]
        try:
            lat = float(top["lat"])
            lon = float(top["lon"])
        except (KeyError, TypeError, ValueError) as e:
            raise WeatherError(f"OpenWeather Geocoding yanıtı çözümlenemedi: {e}") from e
        local_names = top.get("local_names") if isinstance(top.get("local_names"), dict) else {}
        resolved_name = str(local_names.get("tr") or top.get("name") or city_clean)
        resolved_country = str(top.get("country") or country_clean or "")
        return {
            "city": resolved_name,
            "country": resolved_country,
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "source": "openweather_geo",
        }

    @staticmethod
    def _parse(item: dict, ts: Optional[datetime] = None) -> WeatherData:
        try:
            main = item["main"]
            rain = item.get("rain", {})
            return WeatherData(
                temp_c=float(main["temp"]), humidity=float(main["humidity"]),
                wind_ms=float(item.get("wind", {}).get("speed", 0.0)),
                rain_mm=float(rain.get("1h", rain.get("3h", 0.0))),
                temp_min_c=main.get("temp_min"), temp_max_c=main.get("temp_max"),
                description=(item.get("weather") or [{}])[0].get("description", ""),
                source="openweather",
                timestamp=ts or datetime.fromtimestamp(item.get("dt", datetime.now().timestamp())),
            )
        except (KeyError, TypeError, ValueError) as e:
            raise WeatherError(f"OpenWeather yanıtı çözümlenemedi: {e}") from e

    def get_current(self, lat: float, lon: float) -> WeatherData:
        return self._parse(self._get("weather", lat, lon))

    def get_forecast(self, lat: float, lon: float, hours: int = 24) -> List[WeatherData]:
        data = self._get("forecast", lat, lon)  # 3 saatlik adımlar
        steps = max(1, hours // 3)
        return [self._parse(i) for i in data.get("list", [])[:steps]]


class MockWeatherProvider(WeatherProvider):
    """Deterministik sahte veri: günlük sinüs sıcaklık, sabit nem/rüzgar, yağış yok."""
    name = "mock"

    def __init__(self, base_temp: float = 22.0, amp: float = 8.0, humidity: float = 55.0,
                 wind: float = 2.5, rain_mm: float = 0.0):
        self.base_temp, self.amp, self.humidity, self.wind, self.rain = base_temp, amp, humidity, wind, rain_mm

    def _at(self, when: datetime, fallback: bool = False) -> WeatherData:
        h = when.hour + when.minute / 60
        t = self.base_temp + self.amp * math.sin(2 * math.pi * (h - 9) / 24)
        return WeatherData(temp_c=round(t, 1), humidity=self.humidity, wind_ms=self.wind, rain_mm=self.rain,
                           temp_min_c=self.base_temp - self.amp, temp_max_c=self.base_temp + self.amp,
                           source="mock", timestamp=when, description="simüle edilmiş veri",
                           is_fallback=fallback)

    def get_current(self, lat: float = 0, lon: float = 0, when: Optional[datetime] = None) -> WeatherData:
        return self._at(when or datetime.now())

    def get_forecast(self, lat: float = 0, lon: float = 0, hours: int = 24) -> List[WeatherData]:
        from datetime import timedelta
        now = datetime.now()
        return [self._at(now + timedelta(hours=3 * i)) for i in range(max(1, hours // 3))]


class MGMProvider(WeatherProvider):
    """MGM entegrasyonu için iskelet. MGM'nin resmi/kararlı bir genel API'si olmadığından
    veri çekme `_fetch` içinde uygulanmalıdır (ör. kurumsal erişim, il/ilçe istasyon verisi).
    Uygulanana kadar `available` False döner ve servis sonraki sağlayıcıya geçer."""
    name = "mgm"

    def __init__(self, station_id: Optional[str] = None):
        self.station_id = station_id

    @property
    def available(self) -> bool:
        return False  # _fetch uygulanınca True yapın

    def _fetch(self, lat: float, lon: float) -> dict:
        raise NotImplementedError("MGM veri kaynağı henüz uygulanmadı")

    def get_current(self, lat: float, lon: float) -> WeatherData:
        raise WeatherError("MGM sağlayıcısı henüz uygulanmadı")

    def get_forecast(self, lat: float, lon: float, hours: int = 24) -> List[WeatherData]:
        raise WeatherError("MGM sağlayıcısı henüz uygulanmadı")


class WeatherService:
    """Sağlayıcıları sırayla dener; hiçbiri çalışmazsa mock'a düşer (asla exception fırlatmaz)."""

    def __init__(self, providers: Optional[Sequence[WeatherProvider]] = None,
                 fallback: Optional[WeatherProvider] = None):
        self.providers = list(providers) if providers is not None else [OpenWeatherProvider(), MGMProvider()]
        self.fallback = fallback or MockWeatherProvider()
        self.last_error: Optional[str] = None

    def get_current(self, lat: float = 40.19, lon: float = 29.06) -> WeatherData:
        errors: List[str] = []
        unavailable: List[str] = []
        for p in self.providers:
            if not p.available:
                reason = getattr(p, "unavailable_reason", None)
                if reason:
                    unavailable.append(f"{p.name}: {reason}")
                continue
            try:
                res = p.get_current(lat, lon)
                self.last_error = None
                return res
            except WeatherError as e:
                errors.append(f"{p.name}: {e}")
        self.last_error = " | ".join(errors) if errors else (" | ".join(unavailable) if unavailable else None)
        d = self.fallback.get_current(lat, lon)
        d.is_fallback = True
        return d

    def get_forecast(self, lat: float = 40.19, lon: float = 29.06, hours: int = 24) -> List[WeatherData]:
        errors: List[str] = []
        unavailable: List[str] = []
        for p in self.providers:
            if not p.available:
                reason = getattr(p, "unavailable_reason", None)
                if reason:
                    unavailable.append(f"{p.name}: {reason}")
                continue
            try:
                res = p.get_forecast(lat, lon, hours)
                self.last_error = None
                return res
            except WeatherError as e:
                errors.append(f"{p.name}: {e}")
        self.last_error = " | ".join(errors) if errors else (" | ".join(unavailable) if unavailable else None)
        out = self.fallback.get_forecast(lat, lon, hours)
        for d in out:
            d.is_fallback = True
        return out

    def expected_rain_mm(self, lat: float = 40.19, lon: float = 29.06, hours: int = 24) -> float:
        return round(sum(d.rain_mm for d in self.get_forecast(lat, lon, hours)), 2)


def resolve_city_coordinates(
    city: str,
    country: str = "TR",
    use_live: bool = True,
    api_key: Optional[str] = None,
    session=None,
) -> Dict[str, Any]:
    """Şehir/ülke adını enlem/boylama çevirir.

    Canlı modda önce OpenWeatherMap Geocoding API (`/geo/1.0/direct`) denenir;
    anahtar yoksa, simülasyon modundaysa veya API hata verirse yerel Türkiye şehir tablosuna düşer.
    """
    city_clean = (city or "").strip()
    country_clean = (country or "").strip()
    country_norm = _normalize_location_name(country_clean)
    is_tr_country = country_norm in ("", "tr", "turkiye", "turkey")

    geo_error: Optional[str] = None
    if use_live and city_clean:
        ow = OpenWeatherProvider(api_key=api_key, session=session)
        if ow.available:
            try:
                res = ow.geocode(city_clean, country_clean)
                return {
                    **res,
                    "resolved": True,
                    "warning": None,
                }
            except WeatherError as e:
                geo_error = str(e)
        else:
            geo_error = ow.unavailable_reason

    local_hit = _TURKEY_CITY_INDEX.get(_normalize_location_name(city_clean)) if city_clean else None
    if local_hit is not None and (is_tr_country or geo_error is not None):
        canon_city, lat, lon = local_hit
        warn = None
        if use_live and geo_error and "OPENWEATHER_API_KEY" not in geo_error:
            warn = f"Geocoding API kullanılamadı ({geo_error}); yerel şehir koordinatı kullanılıyor."
        return {
            "city": canon_city,
            "country": country_clean.upper() if country_clean else "TR",
            "latitude": lat,
            "longitude": lon,
            "source": "local_table",
            "resolved": True,
            "warning": warn,
        }

    default_lat, default_lon = TURKEY_CITY_COORDS["Bursa"]
    if not city_clean:
        warn_msg = "Şehir adı boş bırakıldı; varsayılan koordinat kullanılıyor."
    elif geo_error:
        warn_msg = f"'{city_clean}' konumu çözümlenemedi ({geo_error}); mevcut/varsayılan koordinat korunuyor."
    else:
        warn_msg = (
            f"'{city_clean}' yerel Türkiye şehir tablosunda bulunamadı. "
            "Canlı modda OpenWeatherMap Geocoding kullanabilir veya Gelişmiş alandan manuel koordinat girebilirsiniz."
        )
    return {
        "city": city_clean or "Bursa",
        "country": country_clean.upper() if country_clean else "TR",
        "latitude": default_lat,
        "longitude": default_lon,
        "source": "fallback_default",
        "resolved": False,
        "warning": warn_msg,
    }


if __name__ == "__main__":
    print(WeatherService().get_current())
