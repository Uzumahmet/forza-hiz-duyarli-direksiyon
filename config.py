"""
Forza Fare Direksiyon — Yapılandırma, Özellik Anahtarları ve Esnek Tuş Yönetimi

Tüm direksiyon, vites, analog tetik, özellik aç/kapat anahtarları, profil ve
esnek tuş/sanal kumanda atamalarını doğrular, `config.json` dosyasına atomik
olarak kaydeder ve mevcut kullanıcı ayarlarını koruyarak yükler.
"""

from __future__ import annotations

import copy
import ctypes
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"

# Yerleşik işlemler — nötr ve sade isimler (kullanıcı adını ve kumanda çıktısını değiştirebilir)
ACTION_DEFINITIONS: list[dict[str, Any]] = [
    {
        "id": "gaz",
        "label": "Gaz",
        "description": "Basıldığında seçilen sanal tetiği veya düğmeyi çalıştırır",
        "category": "surus",
        "has_gamepad_button": True,
        "editable_label": True,
    },
    {
        "id": "fren",
        "label": "Fren",
        "description": "Basıldığında seçilen sanal tetiği veya düğmeyi çalıştırır",
        "category": "surus",
        "has_gamepad_button": True,
        "editable_label": True,
    },
    {
        "id": "vites_yukselt",
        "label": "Vites Yükselt",
        "description": "Seçilen sanal düğmeye kısa basar ve vites sayacını artırır",
        "category": "surus",
        "has_gamepad_button": True,
        "editable_label": True,
    },
    {
        "id": "vites_dusur",
        "label": "Vites Düşür",
        "description": "Seçilen sanal düğmeye kısa basar ve vites sayacını azaltır",
        "category": "surus",
        "has_gamepad_button": True,
        "editable_label": True,
    },
    {
        "id": "debriyaj",
        "label": "Debriyaj",
        "description": "Basılı tutulduğu sürece seçilen sanal düğmeye basar",
        "category": "surus",
        "has_gamepad_button": True,
        "editable_label": True,
    },
    {
        "id": "el_freni",
        "label": "El Freni",
        "description": "Basılı tutulduğu sürece seçilen sanal düğmeye basar",
        "category": "surus",
        "has_gamepad_button": True,
        "editable_label": True,
    },
    {
        "id": "direksiyon_sifirla",
        "label": "Direksiyonu Sıfırla",
        "description": "Direksiyon açısını anında merkeze (0) alır",
        "category": "kontrol",
        "has_gamepad_button": False,
        "editable_label": False,
    },
    {
        "id": "vites_sifirla",
        "label": "Vites Sayacını Sıfırla",
        "description": "Uygulamanın vites sayacını 1. vitese döndürür",
        "category": "kontrol",
        "has_gamepad_button": False,
        "editable_label": False,
    },
    {
        "id": "hassas_mod",
        "label": "Hassas Mod (Basılı Tut)",
        "description": "Basılı tutulduğunda direksiyon hassasiyetini düşürür",
        "category": "kontrol",
        "has_gamepad_button": False,
        "editable_label": False,
    },
    {
        "id": "ac_kapat",
        "label": "Motoru Aç / Kapat",
        "description": "Oyun içindeyken uygulamayı açar veya kapatır",
        "category": "kontrol",
        "has_gamepad_button": False,
        "editable_label": False,
    },
    {
        "id": "hassasiyet_artir",
        "label": "Hassasiyet Artır",
        "description": "Aktif profil hassasiyetini adım kadar artırır",
        "category": "kontrol",
        "has_gamepad_button": False,
        "editable_label": False,
    },
    {
        "id": "hassasiyet_azalt",
        "label": "Hassasiyet Azalt",
        "description": "Aktif profil hassasiyetini adım kadar azaltır",
        "category": "kontrol",
        "has_gamepad_button": False,
        "editable_label": False,
    },
    {
        "id": "sonraki_profil",
        "label": "Sonraki Profil",
        "description": "Bir sonraki sürüş profiline geçer",
        "category": "kontrol",
        "has_gamepad_button": False,
        "editable_label": False,
    },
]

ACTION_MAP: dict[str, dict[str, Any]] = {a["id"]: a for a in ACTION_DEFINITIONS}
GAMEPAD_ACTIONS: tuple[str, ...] = tuple(
    a["id"] for a in ACTION_DEFINITIONS if a["has_gamepad_button"]
)

# Sanal Xbox 360 düğme ve tetik seçenekleri — oyun varsayımı olmadan sade ve doğru adlar
GAMEPAD_BUTTON_OPTIONS: list[dict[str, str]] = [
    {"id": "RT", "label": "RT (Sağ Tetik - Analog)"},
    {"id": "LT", "label": "LT (Sol Tetik - Analog)"},
    {"id": "A", "label": "A Düğmesi"},
    {"id": "B", "label": "B Düğmesi"},
    {"id": "X", "label": "X Düğmesi"},
    {"id": "Y", "label": "Y Düğmesi"},
    {"id": "LB", "label": "LB (Sol Omuz)"},
    {"id": "RB", "label": "RB (Sağ Omuz)"},
    {"id": "L3", "label": "L3 (Sol Stick Tık)"},
    {"id": "R3", "label": "R3 (Sağ Stick Tık)"},
    {"id": "BACK", "label": "Back / View"},
    {"id": "START", "label": "Start / Menu"},
    {"id": "DPAD_UP", "label": "D-Pad Yukarı"},
    {"id": "DPAD_DOWN", "label": "D-Pad Aşağı"},
    {"id": "DPAD_LEFT", "label": "D-Pad Sol"},
    {"id": "DPAD_RIGHT", "label": "D-Pad Sağ"},
]
VALID_GAMEPAD_BUTTONS: set[str] = {b["id"] for b in GAMEPAD_BUTTON_OPTIONS}

DEFAULT_GEAR_MULTIPLIERS: list[float] = [1.00, 0.90, 0.80, 0.70, 0.60, 0.52, 0.48, 0.45]

# Her profildeki boolean özellik anahtarları
PROFILE_BOOL_DEFAULTS: dict[str, bool] = {
    "direksiyon_aktif": True,
    "sol_tik_modu": True,
    "sol_tik_birakinca_don": True,
    "hiz_ivmesi_aktif": True,
    "merkez_yumusatma_aktif": True,
    "ortaya_donus": True,
    "vites_hassasiyeti_aktif": True,
    "analog_pedal_aktif": True,
    "hassas_mod_ozelligi": True,
}

# Varsayılan sürüş profilleri
DEFAULT_PROFILES: dict[str, dict[str, Any]] = {
    "Viraj": {
        **PROFILE_BOOL_DEFAULTS,
        "hiz_ivmesi": 1.20,
        "birakma_donus_hizi": 4.0,
        "hassasiyet": 0.0020,
        "egri": 1.35,
        "olu_bolge_telafi": 0.0,
        "ortaya_donus_hizi": 2.2,
        "durgunluk_suresi": 0.06,
        "merkez_bolgesi": 0.14,
        "merkez_kazanci": 0.50,
        "hassas_mod_carpani": 0.50,
        "vites_carpanlari": [1.00, 0.90, 0.80, 0.70, 0.60, 0.52, 0.48, 0.45],
        "gaz_attack": 0.18,
        "gaz_release": 0.10,
        "fren_attack": 0.14,
        "fren_release": 0.08,
        "maks_gaz": 1.00,
    },
    "Düz Yol": {
        **PROFILE_BOOL_DEFAULTS,
        "hiz_ivmesi": 1.00,
        "birakma_donus_hizi": 4.5,
        "hassasiyet": 0.0015,
        "egri": 1.50,
        "olu_bolge_telafi": 0.0,
        "ortaya_donus_hizi": 2.6,
        "durgunluk_suresi": 0.05,
        "merkez_bolgesi": 0.24,
        "merkez_kazanci": 0.35,
        "hassas_mod_carpani": 0.45,
        "vites_carpanlari": [1.00, 0.88, 0.76, 0.66, 0.56, 0.48, 0.44, 0.40],
        "gaz_attack": 0.22,
        "gaz_release": 0.10,
        "fren_attack": 0.16,
        "fren_release": 0.08,
        "maks_gaz": 1.00,
    },
    "Drift": {
        **PROFILE_BOOL_DEFAULTS,
        "hiz_ivmesi": 1.60,
        "birakma_donus_hizi": 2.8,
        "hassasiyet": 0.0030,
        "egri": 1.10,
        "olu_bolge_telafi": 0.0,
        "ortaya_donus_hizi": 1.2,
        "durgunluk_suresi": 0.10,
        "merkez_bolgesi": 0.05,
        "merkez_kazanci": 0.75,
        "hassas_mod_carpani": 0.55,
        "vites_carpanlari": [1.00, 0.95, 0.90, 0.85, 0.80, 0.75, 0.70, 0.65],
        "gaz_attack": 0.14,
        "gaz_release": 0.09,
        "fren_attack": 0.12,
        "fren_release": 0.08,
        "maks_gaz": 0.90,
    },
}

PROFILE_FLOAT_LIMITS: dict[str, tuple[float, float]] = {
    "hiz_ivmesi": (0.00, 4.00),
    "birakma_donus_hizi": (0.50, 15.00),
    "hassasiyet": (0.0002, 0.0150),
    "egri": (0.50, 3.00),
    "olu_bolge_telafi": (0.00, 0.35),
    "ortaya_donus_hizi": (0.10, 10.00),
    "durgunluk_suresi": (0.00, 0.50),
    "merkez_bolgesi": (0.00, 0.50),
    "merkez_kazanci": (0.00, 1.00),
    "hassas_mod_carpani": (0.10, 1.00),
    "gaz_attack": (0.00, 2.00),
    "gaz_release": (0.00, 2.00),
    "fren_attack": (0.00, 2.00),
    "fren_release": (0.00, 2.00),
    "maks_gaz": (0.05, 1.00),
}

DEFAULT_KEY_BINDINGS: dict[str, str | None] = {
    "gaz": "key:W",
    "fren": "key:S",
    "vites_yukselt": "mouse:wheel_up",
    "vites_dusur": "mouse:wheel_down",
    "debriyaj": "mouse:right",
    "el_freni": "mouse:x1",
    "direksiyon_sifirla": "mouse:middle",
    "vites_sifirla": "key:R",
    "hassas_mod": "key:LSHIFT",
    "ac_kapat": "key:K",
    "hassasiyet_artir": "key:F7",
    "hassasiyet_azalt": "key:F6",
    "sonraki_profil": "key:F8",
}

DEFAULT_GAMEPAD_BINDINGS: dict[str, str] = {
    "gaz": "RT",
    "fren": "LT",
    "vites_yukselt": "B",
    "vites_dusur": "X",
    "debriyaj": "LB",
    "el_freni": "A",
}

DEFAULT_ACTION_ENABLED: dict[str, bool] = {a["id"]: True for a in ACTION_DEFINITIONS}


def build_default_config() -> dict[str, Any]:
    """Tam ve temiz varsayılan yapılandırma sözlüğü döndürür."""
    return {
        "aktif_profil": "Viraj",
        "pencere_adi": "forza",
        "hassasiyet_adimi": 0.0002,
        "vites_basma_suresi": 0.05,
        "sesli_uyari": True,
        "mini_hud_aktif": True,
        "tus_atamalari": copy.deepcopy(DEFAULT_KEY_BINDINGS),
        "kumanda_atamalari": copy.deepcopy(DEFAULT_GAMEPAD_BINDINGS),
        "islem_aktif": copy.deepcopy(DEFAULT_ACTION_ENABLED),
        "islem_adlari": {},
        "ozel_tuslar": [],
        "profiller": copy.deepcopy(DEFAULT_PROFILES),
    }


# ===================== TUŞ / FARE KOD ÇEVİRİCİLERİ =====================

_MOUSE_LABELS: dict[str, str] = {
    "mouse:wheel_up": "Tekerlek Yukarı",
    "mouse:wheel_down": "Tekerlek Aşağı",
    "mouse:x1": "Fare Yan 1 (X1)",
    "mouse:x2": "Fare Yan 2 (X2)",
    "mouse:middle": "Orta Tık",
    "mouse:right": "Sağ Tık",
    "mouse:left": "Sol Tık",
}

_VK_TO_NAME: dict[int, str] = {
    0x08: "BACKSPACE",
    0x09: "TAB",
    0x0D: "ENTER",
    0x13: "PAUSE",
    0x14: "CAPSLOCK",
    0x20: "SPACE",
    0x21: "PGUP",
    0x22: "PGDN",
    0x23: "END",
    0x24: "HOME",
    0x25: "LEFT",
    0x26: "UP",
    0x27: "RIGHT",
    0x28: "DOWN",
    0x2D: "INSERT",
    0x2E: "DELETE",
    0x60: "NUM0",
    0x61: "NUM1",
    0x62: "NUM2",
    0x63: "NUM3",
    0x64: "NUM4",
    0x65: "NUM5",
    0x66: "NUM6",
    0x67: "NUM7",
    0x68: "NUM8",
    0x69: "NUM9",
    0x6A: "NUM_MUL",
    0x6B: "NUM_ADD",
    0x6D: "NUM_SUB",
    0x6E: "NUM_DEC",
    0x6F: "NUM_DIV",
    0xA0: "LSHIFT",
    0xA1: "RSHIFT",
    0xA2: "LCTRL",
    0xA3: "RCTRL",
    0xA4: "LALT",
    0xA5: "RALT",
    0xBA: "OEM_1",
    0xBB: "OEM_PLUS",
    0xBC: "OEM_COMMA",
    0xBD: "OEM_MINUS",
    0xBE: "OEM_PERIOD",
    0xBF: "OEM_2",
    0xC0: "OEM_3",
    0xDB: "OEM_4",
    0xDC: "OEM_5",
    0xDD: "OEM_6",
    0xDE: "OEM_7",
    0xE2: "OEM_102",
}

for _code in range(0x30, 0x3A):
    _VK_TO_NAME[_code] = chr(_code)
for _code in range(0x41, 0x5B):
    _VK_TO_NAME[_code] = chr(_code)
for _i in range(1, 25):
    _VK_TO_NAME[0x6F + _i] = f"F{_i}"

_NAME_TO_VK: dict[str, int] = {name: vk for vk, name in _VK_TO_NAME.items()}

_KEY_TURKISH_LABELS: dict[str, str] = {
    "BACKSPACE": "Geri Sil",
    "TAB": "Tab",
    "ENTER": "Enter",
    "PAUSE": "Pause",
    "CAPSLOCK": "Caps Lock",
    "SPACE": "Boşluk (Space)",
    "PGUP": "Page Up",
    "PGDN": "Page Down",
    "END": "End",
    "HOME": "Home",
    "LEFT": "Sol Ok",
    "UP": "Yukarı Ok",
    "RIGHT": "Sağ Ok",
    "DOWN": "Aşağı Ok",
    "INSERT": "Insert",
    "DELETE": "Delete",
    "LSHIFT": "Sol Shift",
    "RSHIFT": "Sağ Shift",
    "LCTRL": "Sol Ctrl",
    "RCTRL": "Sağ Ctrl",
    "LALT": "Sol Alt",
    "RALT": "Sağ Alt",
    "NUM_MUL": "Num *",
    "NUM_ADD": "Num +",
    "NUM_SUB": "Num -",
    "NUM_DEC": "Num .",
    "NUM_DIV": "Num /",
}


def vk_to_code(vk: int) -> str:
    """Windows sanal tuş kodunu (VK) saklanabilir kod metnine çevirir."""
    name = _VK_TO_NAME.get(vk)
    if name:
        return f"key:{name}"
    return f"vk:{int(vk)}"


def code_to_vk(code: str | None) -> int | None:
    """Saklanan tuş kodunu Windows VK değerine çevirir (fare ise None)."""
    if not code:
        return None
    if code.startswith("key:"):
        return _NAME_TO_VK.get(code[4:])
    if code.startswith("vk:"):
        try:
            return int(code[3:])
        except ValueError:
            return None
    return None


def is_mouse_code(code: str | None) -> bool:
    """Kodun bir fare girdisine ait olup olmadığını döndürür."""
    return bool(code and code.startswith("mouse:"))


def is_valid_input_code(code: Any) -> bool:
    if not isinstance(code, str) or not code:
        return False
    return code in _MOUSE_LABELS or code_to_vk(code) is not None


def _win32_vk_label(vk: int) -> str | None:
    if os.name != "nt":
        return None
    try:
        user32 = ctypes.windll.user32
        char_code = user32.MapVirtualKeyW(vk, 2) & 0xFFFF
        if char_code and char_code >= 32:
            ch = chr(char_code).upper()
            if ch.strip():
                return ch
        scan = user32.MapVirtualKeyW(vk, 0)
        if scan:
            buf = ctypes.create_unicode_buffer(64)
            length = user32.GetKeyNameTextW(scan << 16, buf, 64)
            if length > 0:
                return buf.value
    except Exception:
        return None
    return None


def input_display_name(code: str | None) -> str:
    """Tuş/fare kodunu arayüzde gösterilecek sade Türkçe etikete çevirir."""
    if not code:
        return "Atanmamış"
    if code in _MOUSE_LABELS:
        return _MOUSE_LABELS[code]
    if code.startswith("key:"):
        name = code[4:]
        if name in _KEY_TURKISH_LABELS:
            return _KEY_TURKISH_LABELS[name]
        if name.startswith("OEM_"):
            vk = _NAME_TO_VK.get(name)
            if vk is not None:
                lbl = _win32_vk_label(vk)
                if lbl:
                    return lbl
        return name
    if code.startswith("vk:"):
        vk = code_to_vk(code)
        if vk is not None:
            lbl = _win32_vk_label(vk)
            if lbl:
                return lbl
        return f"Tuş ({code[3:]})"
    return code


# ===================== DOĞRULAMA YARDIMCILARI =====================

def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def sanitize_profile(raw: Any, fallback: dict[str, Any] | None = None) -> dict[str, Any]:
    """Bir profil sözlüğünü eksik alanlara ve sınır dışı değerlere karşı temizler."""
    base = copy.deepcopy(fallback or DEFAULT_PROFILES["Viraj"])
    if not isinstance(raw, dict):
        return base

    for key, (low, high) in PROFILE_FLOAT_LIMITS.items():
        if key in raw:
            try:
                base[key] = round(_clamp(float(raw[key]), low, high), 6)
            except (TypeError, ValueError):
                pass

    for bkey, default_bool in PROFILE_BOOL_DEFAULTS.items():
        if bkey in raw:
            base[bkey] = bool(raw[bkey])
        elif bkey not in base:
            base[bkey] = default_bool

    if "vites_carpanlari" in raw and isinstance(raw["vites_carpanlari"], list):
        gears: list[float] = []
        raw_gears = raw["vites_carpanlari"]
        for i in range(8):
            default_val = base["vites_carpanlari"][i]
            if i < len(raw_gears):
                try:
                    gears.append(round(_clamp(float(raw_gears[i]), 0.10, 1.50), 3))
                except (TypeError, ValueError):
                    gears.append(default_val)
            else:
                gears.append(default_val)
        base["vites_carpanlari"] = gears

    return base


def _sanitize_custom_buttons(raw_list: Any, used_inputs: set[str]) -> list[dict[str, Any]]:
    """Kullanıcının kendi eklediği özel tuş eşlemelerini doğrular."""
    if not isinstance(raw_list, list):
        return []
    result: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("id") or "").strip()
        if not cid or not cid.startswith("ozel_") or cid in seen_ids:
            cid = f"ozel_{uuid.uuid4().hex[:8]}"
        seen_ids.add(cid)

        label = str(item.get("label") or "Özel Tuş").strip()[:32] or "Özel Tuş"
        code = item.get("input_code")
        if not is_valid_input_code(code) or code in used_inputs:
            code = None
        else:
            used_inputs.add(code)

        btn = str(item.get("gamepad_button") or "Y")
        if btn not in VALID_GAMEPAD_BUTTONS:
            btn = "Y"

        mode = str(item.get("mode") or "basili_tut")
        if mode not in ("basili_tut", "tek_basis"):
            mode = "basili_tut"

        result.append(
            {
                "id": cid,
                "label": label,
                "input_code": code,
                "gamepad_button": btn,
                "mode": mode,
                "aktif": bool(item.get("aktif", True)),
            }
        )
    return result


def sanitize_config(raw: Any) -> dict[str, Any]:
    """Tam yapılandırma nesnesini varsayılanlarla birleştirip doğrular."""
    defaults = build_default_config()
    if not isinstance(raw, dict):
        return defaults

    cfg = copy.deepcopy(defaults)

    if isinstance(raw.get("pencere_adi"), str):
        pencere = raw["pencere_adi"].strip()
        if pencere:
            cfg["pencere_adi"] = pencere

    if "hassasiyet_adimi" in raw:
        try:
            cfg["hassasiyet_adimi"] = round(
                _clamp(float(raw["hassasiyet_adimi"]), 0.00005, 0.0050), 6
            )
        except (TypeError, ValueError):
            pass

    if "vites_basma_suresi" in raw:
        try:
            cfg["vites_basma_suresi"] = round(
                _clamp(float(raw["vites_basma_suresi"]), 0.02, 0.25), 3
            )
        except (TypeError, ValueError):
            pass

    if "sesli_uyari" in raw:
        cfg["sesli_uyari"] = bool(raw["sesli_uyari"])
    if "mini_hud_aktif" in raw:
        cfg["mini_hud_aktif"] = bool(raw["mini_hud_aktif"])

    # Profiller
    raw_profiles = raw.get("profiller")
    if isinstance(raw_profiles, dict) and raw_profiles:
        cleaned_profiles: dict[str, dict[str, Any]] = {}
        for pname, pdata in raw_profiles.items():
            if not isinstance(pname, str):
                continue
            clean_name = pname.strip()
            if not clean_name:
                continue
            fallback = DEFAULT_PROFILES.get(clean_name, DEFAULT_PROFILES["Viraj"])
            cleaned_profiles[clean_name] = sanitize_profile(pdata, fallback)
        if cleaned_profiles:
            cfg["profiller"] = cleaned_profiles

    active = raw.get("aktif_profil")
    if isinstance(active, str) and active in cfg["profiller"]:
        cfg["aktif_profil"] = active
    else:
        cfg["aktif_profil"] = next(iter(cfg["profiller"].keys()))

    # İşlem aktif/pasif durumları
    raw_enabled = raw.get("islem_aktif")
    if isinstance(raw_enabled, dict):
        for action_id in ACTION_MAP:
            if action_id in raw_enabled:
                cfg["islem_aktif"][action_id] = bool(raw_enabled[action_id])

    # Kullanıcı tarafından değiştirilmiş işlem adları
    raw_names = raw.get("islem_adlari")
    if isinstance(raw_names, dict):
        cleaned_names: dict[str, str] = {}
        for action_id, custom_name in raw_names.items():
            if action_id in ACTION_MAP and isinstance(custom_name, str):
                clean = custom_name.strip()[:32]
                if clean:
                    cleaned_names[action_id] = clean
        cfg["islem_adlari"] = cleaned_names

    # Tuş atamaları (çakışma korumalı)
    seen_inputs: set[str] = set()
    raw_keys = raw.get("tus_atamalari")
    if isinstance(raw_keys, dict):
        merged_keys = copy.deepcopy(DEFAULT_KEY_BINDINGS)
        for action_id in ACTION_MAP:
            if action_id in raw_keys:
                val = raw_keys[action_id]
                if val is None or val == "":
                    merged_keys[action_id] = None
                elif is_valid_input_code(val):
                    merged_keys[action_id] = val
        for action_id in ACTION_MAP:
            code = merged_keys.get(action_id)
            if code:
                if code in seen_inputs:
                    merged_keys[action_id] = None
                else:
                    seen_inputs.add(code)
        cfg["tus_atamalari"] = merged_keys
    else:
        for code in cfg["tus_atamalari"].values():
            if code:
                seen_inputs.add(code)

    # Sanal kumanda düğme/tetik atamaları
    raw_pad = raw.get("kumanda_atamalari")
    if isinstance(raw_pad, dict):
        merged_pad = copy.deepcopy(DEFAULT_GAMEPAD_BINDINGS)
        for action_id in GAMEPAD_ACTIONS:
            val = raw_pad.get(action_id, merged_pad[action_id])
            if isinstance(val, str) and val in VALID_GAMEPAD_BUTTONS:
                merged_pad[action_id] = val
        cfg["kumanda_atamalari"] = merged_pad

    # Özel tuşlar (ekstra kullanıcı tanımlı eşlemeler)
    cfg["ozel_tuslar"] = _sanitize_custom_buttons(raw.get("ozel_tuslar"), seen_inputs)

    return cfg


# ===================== CONFIG MANAGER =====================

class ConfigManager:
    """Thread-safe yapılandırma yöneticisi (config.json yükleme/kaydetme)."""

    def __init__(self, path: Path | str = CONFIG_PATH):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._version = 1
        self._callbacks: list[Callable[[dict[str, Any]], None]] = []
        self._data: dict[str, Any] = self._load_from_disk()

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            self._callbacks.append(callback)

    def _notify_and_save(self) -> None:
        self._version += 1
        snapshot = copy.deepcopy(self._data)
        self._save_to_disk(snapshot)
        callbacks = list(self._callbacks)
        for cb in callbacks:
            try:
                cb(snapshot)
            except Exception:
                pass

    def _load_from_disk(self) -> dict[str, Any]:
        if not self.path.exists():
            cfg = build_default_config()
            self._save_to_disk(cfg)
            return cfg
        try:
            with self.path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            return sanitize_config(raw)
        except Exception:
            try:
                backup = self.path.with_suffix(".json.bak")
                if self.path.exists():
                    os.replace(self.path, backup)
            except Exception:
                pass
            cfg = build_default_config()
            self._save_to_disk(cfg)
            return cfg

    def _save_to_disk(self, data: dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_suffix(".json.tmp")
            with tmp_path.open("w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self.path)
        except Exception:
            pass

    def _get_action_label_locked(self, action_id: str) -> str:
        if action_id in ACTION_MAP:
            return self._data["islem_adlari"].get(action_id) or ACTION_MAP[action_id]["label"]
        for item in self._data["ozel_tuslar"]:
            if item["id"] == action_id:
                return item["label"]
        return action_id

    def _find_input_owner_locked(self, input_code: str, exclude_id: str | None = None) -> str | None:
        for aid, code in self._data["tus_atamalari"].items():
            if aid != exclude_id and code == input_code:
                return aid
        for item in self._data["ozel_tuslar"]:
            if item["id"] != exclude_id and item.get("input_code") == input_code:
                return item["id"]
        return None

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def get_ui_payload(self) -> dict[str, Any]:
        """Arayüz için yapılandırma, okunaklı etiketler ve özel tuş paketini döndürür."""
        with self._lock:
            cfg = copy.deepcopy(self._data)
            labels = {
                action_id: input_display_name(code)
                for action_id, code in cfg["tus_atamalari"].items()
            }
            for item in cfg["ozel_tuslar"]:
                labels[item["id"]] = input_display_name(item.get("input_code"))

            actions_with_names = []
            for a in ACTION_DEFINITIONS:
                entry = copy.deepcopy(a)
                entry["label"] = cfg["islem_adlari"].get(a["id"]) or a["label"]
                actions_with_names.append(entry)

            return {
                "config": cfg,
                "config_version": self._version,
                "tus_etiketleri": labels,
                "islemler": actions_with_names,
                "kumanda_dugmeleri": GAMEPAD_BUTTON_OPTIONS,
            }

    def get_active_profile_name(self) -> str:
        with self._lock:
            return self._data["aktif_profil"]

    def get_active_profile(self) -> dict[str, Any]:
        with self._lock:
            name = self._data["aktif_profil"]
            return copy.deepcopy(self._data["profiller"][name])

    def update_profile_params(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            name = self._data["aktif_profil"]
            current = copy.deepcopy(self._data["profiller"][name])
            merged = {**current, **updates}
            self._data["profiller"][name] = sanitize_profile(merged, current)
            self._notify_and_save()
            return copy.deepcopy(self._data["profiller"][name])

    def update_global_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            changed = False
            if "pencere_adi" in updates and isinstance(updates["pencere_adi"], str):
                val = updates["pencere_adi"].strip()
                if val:
                    self._data["pencere_adi"] = val
                    changed = True
            if "hassasiyet_adimi" in updates:
                try:
                    self._data["hassasiyet_adimi"] = round(
                        _clamp(float(updates["hassasiyet_adimi"]), 0.00005, 0.0050), 6
                    )
                    changed = True
                except (TypeError, ValueError):
                    pass
            if "vites_basma_suresi" in updates:
                try:
                    self._data["vites_basma_suresi"] = round(
                        _clamp(float(updates["vites_basma_suresi"]), 0.02, 0.25), 3
                    )
                    changed = True
                except (TypeError, ValueError):
                    pass
            if "sesli_uyari" in updates:
                self._data["sesli_uyari"] = bool(updates["sesli_uyari"])
                changed = True
            if "mini_hud_aktif" in updates:
                self._data["mini_hud_aktif"] = bool(updates["mini_hud_aktif"])
                changed = True

            if changed:
                self._notify_and_save()
            return self.get_snapshot()

    def adjust_sensitivity(self, direction: int) -> float:
        with self._lock:
            name = self._data["aktif_profil"]
            profile = self._data["profiller"][name]
            step = self._data["hassasiyet_adimi"]
            low, high = PROFILE_FLOAT_LIMITS["hassasiyet"]
            new_val = round(_clamp(profile["hassasiyet"] + direction * step, low, high), 6)
            profile["hassasiyet"] = new_val
            self._notify_and_save()
            return new_val

    def set_active_profile(self, name: str) -> tuple[bool, str]:
        with self._lock:
            if name not in self._data["profiller"]:
                return False, f"'{name}' profili bulunamadı."
            if self._data["aktif_profil"] != name:
                self._data["aktif_profil"] = name
                self._notify_and_save()
            return True, name

    def cycle_next_profile(self) -> str:
        with self._lock:
            names = list(self._data["profiller"].keys())
            if not names:
                return ""
            current = self._data["aktif_profil"]
            try:
                idx = names.index(current)
                next_name = names[(idx + 1) % len(names)]
            except ValueError:
                next_name = names[0]
            self._data["aktif_profil"] = next_name
            self._notify_and_save()
            return next_name

    def create_profile(self, name: str, base_name: str | None = None) -> tuple[bool, str]:
        clean = (name or "").strip()
        if not clean:
            return False, "Profil adı boş olamaz."
        if len(clean) > 32:
            return False, "Profil adı en fazla 32 karakter olabilir."
        with self._lock:
            if clean in self._data["profiller"]:
                return False, f"'{clean}' adında bir profil zaten var."
            source_name = base_name if base_name in self._data["profiller"] else self._data["aktif_profil"]
            self._data["profiller"][clean] = copy.deepcopy(self._data["profiller"][source_name])
            self._data["aktif_profil"] = clean
            self._notify_and_save()
            return True, f"'{clean}' profili oluşturuldu."

    def rename_profile(self, old_name: str, new_name: str) -> tuple[bool, str]:
        clean = (new_name or "").strip()
        if not clean:
            return False, "Yeni profil adı boş olamaz."
        if len(clean) > 32:
            return False, "Profil adı en fazla 32 karakter olabilir."
        with self._lock:
            if old_name not in self._data["profiller"]:
                return False, f"'{old_name}' profili bulunamadı."
            if clean == old_name:
                return True, "Profil adı değişmedi."
            if clean in self._data["profiller"]:
                return False, f"'{clean}' adında bir profil zaten var."
            new_map: dict[str, dict[str, Any]] = {}
            for k, v in self._data["profiller"].items():
                new_map[clean if k == old_name else k] = v
            self._data["profiller"] = new_map
            if self._data["aktif_profil"] == old_name:
                self._data["aktif_profil"] = clean
            self._notify_and_save()
            return True, f"Profil adı '{clean}' olarak güncellendi."

    def delete_profile(self, name: str) -> tuple[bool, str]:
        with self._lock:
            if name not in self._data["profiller"]:
                return False, f"'{name}' profili bulunamadı."
            if len(self._data["profiller"]) <= 1:
                return False, "En az bir profil bulunmalıdır."
            del self._data["profiller"][name]
            if self._data["aktif_profil"] == name:
                self._data["aktif_profil"] = next(iter(self._data["profiller"].keys()))
            self._notify_and_save()
            return True, f"'{name}' profili silindi."

    # ===================== TUŞ VE KUMANDA ATAMALARI =====================

    def has_action(self, action_id: str) -> bool:
        with self._lock:
            if action_id in ACTION_MAP:
                return True
            return any(item["id"] == action_id for item in self._data["ozel_tuslar"])

    def set_key_binding(
        self, action_id: str, input_code: str | None
    ) -> tuple[bool, str, str | None]:
        """
        Bir yerleşik veya özel işlem için klavye/fare ataması yapar.
        Çakışma durumunda (False, mesaj, çakışan_işlem_id) döndürür.
        """
        if input_code == "":
            input_code = None
        if input_code is not None and not is_valid_input_code(input_code):
            return False, "Geçersiz tuş veya fare kodu.", None

        with self._lock:
            is_builtin = action_id in ACTION_MAP
            custom_item = None
            if not is_builtin:
                for item in self._data["ozel_tuslar"]:
                    if item["id"] == action_id:
                        custom_item = item
                        break
                if custom_item is None:
                    return False, "Geçersiz işlem.", None

            if input_code is not None:
                owner = self._find_input_owner_locked(input_code, exclude_id=action_id)
                if owner is not None:
                    owner_label = self._get_action_label_locked(owner)
                    key_label = input_display_name(input_code)
                    return (
                        False,
                        f"Çakışma: '{key_label}' zaten '{owner_label}' işlemine atanmış!",
                        owner,
                    )

            if is_builtin:
                self._data["tus_atamalari"][action_id] = input_code
            else:
                custom_item["input_code"] = input_code

            lbl = self._get_action_label_locked(action_id)
            self._notify_and_save()
            return True, f"{lbl} → {input_display_name(input_code)}", None

    def swap_key_binding(self, action_a: str, action_b: str) -> tuple[bool, str]:
        """İki işlemin tuş atamalarını güvenli biçimde yer değiştirir (çakışmasız)."""
        with self._lock:
            def _get(aid: str) -> tuple[bool, str | None]:
                if aid in ACTION_MAP:
                    return True, self._data["tus_atamalari"].get(aid)
                for item in self._data["ozel_tuslar"]:
                    if item["id"] == aid:
                        return True, item.get("input_code")
                return False, None

            def _set(aid: str, val: str | None) -> None:
                if aid in ACTION_MAP:
                    self._data["tus_atamalari"][aid] = val
                else:
                    for item in self._data["ozel_tuslar"]:
                        if item["id"] == aid:
                            item["input_code"] = val
                            break

            ok_a, code_a = _get(action_a)
            ok_b, code_b = _get(action_b)
            if not (ok_a and ok_b):
                return False, "Takas edilecek işlem bulunamadı."
            _set(action_a, code_b)
            _set(action_b, code_a)
            lbl_a = self._get_action_label_locked(action_a)
            lbl_b = self._get_action_label_locked(action_b)
            self._notify_and_save()
            return True, f"'{lbl_a}' ve '{lbl_b}' tuşları yer değiştirildi."

    def set_action_enabled(self, action_id: str, enabled: bool) -> tuple[bool, str]:
        """Bir yerleşik veya özel işlemi tek tıkla açar veya kapatır."""
        with self._lock:
            if action_id in ACTION_MAP:
                self._data["islem_aktif"][action_id] = bool(enabled)
                lbl = self._get_action_label_locked(action_id)
                self._notify_and_save()
                durum = "açıldı" if enabled else "kapatıldı"
                return True, f"'{lbl}' {durum}."
            for item in self._data["ozel_tuslar"]:
                if item["id"] == action_id:
                    item["aktif"] = bool(enabled)
                    self._notify_and_save()
                    durum = "açıldı" if enabled else "kapatıldı"
                    return True, f"'{item['label']}' {durum}."
            return False, "İşlem bulunamadı."

    def set_action_label(self, action_id: str, new_label: str) -> tuple[bool, str]:
        """Bir işlemin görünen adını kullanıcının isteğine göre değiştirir."""
        clean = (new_label or "").strip()[:32]
        if not clean:
            return False, "Ad boş olamaz."
        with self._lock:
            if action_id in ACTION_MAP:
                self._data["islem_adlari"][action_id] = clean
                self._notify_and_save()
                return True, f"İşlem adı '{clean}' olarak güncellendi."
            for item in self._data["ozel_tuslar"]:
                if item["id"] == action_id:
                    item["label"] = clean
                    self._notify_and_save()
                    return True, f"Tuş adı '{clean}' olarak güncellendi."
            return False, "İşlem bulunamadı."

    def set_gamepad_binding(self, action_id: str, button_id: str) -> tuple[bool, str]:
        """Sürüş işlemi veya özel tuş için sanal Xbox 360 düğmesini/tetiğini ayarlar."""
        if button_id not in VALID_GAMEPAD_BUTTONS:
            return False, "Geçersiz Xbox 360 düğmesi."

        with self._lock:
            if action_id in GAMEPAD_ACTIONS:
                self._data["kumanda_atamalari"][action_id] = button_id
                lbl = self._get_action_label_locked(action_id)
                self._notify_and_save()
                return True, f"{lbl} → {button_id}"

            for item in self._data["ozel_tuslar"]:
                if item["id"] == action_id:
                    item["gamepad_button"] = button_id
                    self._notify_and_save()
                    return True, f"{item['label']} → {button_id}"

            return False, "Bu işlem sanal kumanda düğmesine atanmaz."

    def add_custom_button(
        self, label: str, gamepad_button: str = "Y", mode: str = "basili_tut"
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Kullanıcının kendi istediği ad ve Xbox düğmesiyle yeni özel tuş ekler."""
        clean = (label or "").strip()[:32]
        if not clean:
            return False, "Tuş adı boş olamaz.", None
        if gamepad_button not in VALID_GAMEPAD_BUTTONS:
            gamepad_button = "Y"
        if mode not in ("basili_tut", "tek_basis"):
            mode = "basili_tut"

        with self._lock:
            item = {
                "id": f"ozel_{uuid.uuid4().hex[:8]}",
                "label": clean,
                "input_code": None,
                "gamepad_button": gamepad_button,
                "mode": mode,
                "aktif": True,
            }
            self._data["ozel_tuslar"].append(item)
            self._notify_and_save()
            return True, f"'{clean}' eklendi. Şimdi tuş kutusuna tıklayıp atayın.", copy.deepcopy(item)

    def update_custom_button_mode(self, action_id: str, mode: str) -> tuple[bool, str]:
        if mode not in ("basili_tut", "tek_basis"):
            return False, "Geçersiz çalışma modu."
        with self._lock:
            for item in self._data["ozel_tuslar"]:
                if item["id"] == action_id:
                    item["mode"] = mode
                    self._notify_and_save()
                    return True, f"'{item['label']}' modu güncellendi."
            return False, "Özel tuş bulunamadı."

    def delete_custom_button(self, action_id: str) -> tuple[bool, str]:
        with self._lock:
            before = len(self._data["ozel_tuslar"])
            self._data["ozel_tuslar"] = [
                item for item in self._data["ozel_tuslar"] if item["id"] != action_id
            ]
            if len(self._data["ozel_tuslar"]) == before:
                return False, "Özel tuş bulunamadı."
            self._notify_and_save()
            return True, "Özel tuş silindi."

    def reset_defaults(self, only_active_profile: bool = False) -> dict[str, Any]:
        with self._lock:
            if only_active_profile:
                name = self._data["aktif_profil"]
                default_profile = copy.deepcopy(
                    DEFAULT_PROFILES.get(name, DEFAULT_PROFILES["Viraj"])
                )
                self._data["profiller"][name] = default_profile
            else:
                self._data = build_default_config()
            self._notify_and_save()
            return self.get_ui_payload()
