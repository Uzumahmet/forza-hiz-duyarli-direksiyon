"""
Forza Fare Direksiyon — 250 Hz Direksiyon, Girdi Yutma ve Sanal Kumanda Motoru

Sorumluluklar:
- Fare göreceli hareketini (merkeze kilitleyerek) sanal Xbox 360 sol stick X eksenine çevirme
- Sol tık basılı + hıza duyarlı direksiyon ve bırakınca merkeze dönüş (veya klasik sürekli fare)
- Her özellik (direksiyon, hız ivmesi, merkez yumuşatma, ortaya dönüş, vites hassasiyeti,
  analog pedallar, hassas mod ve tekil tuş işlemleri) bağımsız olarak açılıp kapatılabilir
- `pynput` `win32_event_filter` + `suppress_event()` ile yalnızca etkin işlemlerin olaylarını
  Forza aktifken ve motor açıkken oyuna ulaşmadan yutma
- Anında yanıt veren, kilitsiz tuş/fare yakalama (keybind capture) + tek tık kumanda düğme testi
- Her durumda çalışan Shift+Esc acil çıkış ve kapanışta tam sıfırlama
"""

from __future__ import annotations

import collections
import ctypes
import math
import os
import queue
import threading
import time
from ctypes import wintypes
from typing import Any, Callable

import vgamepad as vg
from pynput import keyboard, mouse

from config import (
    ConfigManager,
    code_to_vk,
    input_display_name,
    is_mouse_code,
    vk_to_code,
)

# ===================== WIN32 SABİTLERİ =====================
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

VK_SHIFT = 0x10
VK_ESCAPE = 0x1B
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LWIN = 0x5B
VK_RWIN = 0x5C

_EXCLUDED_WINDOW_CLASSES = frozenset(
    {
        "ConsoleWindowClass",
        "CASCADIA_HOSTING_WINDOW_CLASS",
        "PseudoConsoleWindow",
    }
)

XBOX_BUTTON_MAP: dict[str, int] = {
    "A": vg.XUSB_BUTTON.XUSB_GAMEPAD_A,
    "B": vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
    "X": vg.XUSB_BUTTON.XUSB_GAMEPAD_X,
    "Y": vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
    "LB": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,
    "RB": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
    "BACK": vg.XUSB_BUTTON.XUSB_GAMEPAD_BACK,
    "START": vg.XUSB_BUTTON.XUSB_GAMEPAD_START,
    "L3": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_THUMB,
    "R3": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_THUMB,
    "DPAD_UP": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP,
    "DPAD_DOWN": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
    "DPAD_LEFT": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT,
    "DPAD_RIGHT": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT,
}

LOOP_TARGET_DT = 0.004  # ~250 Hz
PULSE_GAP_SEC = 0.025


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


def compute_steering_output(
    raw_angle: float,
    merkez_bolgesi: float,
    merkez_kazanci: float,
    egri: float,
    olu_bolge_telafi: float,
) -> float:
    """Ham direksiyon açısını (-1..+1) sanal Xbox sol stick X değerine çevirir."""
    u = min(1.0, abs(raw_angle))
    if u <= 1e-9:
        return 0.0

    z = max(0.0, min(0.5, merkez_bolgesi))
    g = max(0.0, min(1.0, merkez_kazanci))

    if z > 1e-6 and g < 0.9999:
        if u <= z:
            y = g * u
        else:
            t = (u - z) / (1.0 - z)
            y = g * z + g * (1.0 - z) * t + (1.0 - g) * (t * t)
    else:
        y = u

    if y > 0.0:
        y = y ** egri

    if y > 0.0 and olu_bolge_telafi > 0.0:
        y = olu_bolge_telafi + (1.0 - olu_bolge_telafi) * y

    y = max(0.0, min(1.0, y))
    return y if raw_angle >= 0.0 else -y


class _BeepWorker:
    """Direksiyon döngüsünü veya Win32 hook'u bloklamadan kısa bip sesleri çalar."""

    def __init__(self) -> None:
        self._queue: queue.Queue[list[tuple[int, int]] | None] = queue.Queue(maxsize=4)
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="BeepWorker", daemon=True)
        self._thread.start()

    def play(self, tones: list[tuple[int, int]]) -> None:
        if self._stop:
            return
        try:
            self._queue.put_nowait(tones)
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._queue.put_nowait(tones)
            except Exception:
                pass

    def stop(self) -> None:
        self._stop = True
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass

    def _run(self) -> None:
        try:
            import winsound
        except ImportError:
            return

        while not self._stop:
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            for freq, dur in item:
                if self._stop:
                    break
                try:
                    winsound.Beep(int(freq), int(dur))
                except Exception:
                    pass


class SteeringEngine:
    """250 Hz direksiyon motoru + Win32 olay yutma + sanal Xbox 360 kumanda köprüsü."""

    def __init__(
        self,
        config_manager: ConfigManager,
        on_emergency_exit: Callable[[], None] | None = None,
        gamepad: Any | None = None,
        install_hooks: bool = True,
    ) -> None:
        self._config_manager = config_manager
        self._on_emergency_exit = on_emergency_exit
        self._install_hooks = install_hooks

        self._user32 = ctypes.windll.user32
        self._winmm = ctypes.windll.winmm
        self._user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self._user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]

        self._excluded_pids: set[int] = {os.getpid()}
        try:
            ppid = os.getppid()
            if ppid:
                self._excluded_pids.add(ppid)
        except Exception:
            pass

        self._pad = gamepad if gamepad is not None else vg.VX360Gamepad()
        self._pad_lock = threading.Lock()
        self._pressed_pad_buttons: set[str] = set()

        self._running = False
        self._stop_event = threading.Event()
        self._emergency_triggered = False
        self._aktif = True
        self._forza_aktif = False
        self._pencere_basligi = ""

        # Direksiyon ve analog tetik durumları
        self._direksiyon = 0.0
        self._cikis = 0.0
        self._gaz = 0.0
        self._fren = 0.0
        self._vites = 1
        self._gaz_basili = False
        self._fren_basili = False
        self._hassas_mod_aktif = False
        self._direksiyon_aktif = True
        self._sol_tik_modu = True
        self._sol_tik_basili = False
        self._fare_hizi = 0.0
        self._hiz_carpani = 1.0
        self._held_gamepad_actions: set[str] = set()
        self._pulse_states: dict[str, dict[str, Any]] = {}

        # Ekran merkezi
        self._ekran_x = 960
        self._ekran_y = 540
        self._refresh_screen_center()

        # Pencere başlığı atomik önbelleği: (hwnd, zaman, başlık, forza_mi)
        self._hwnd_cache: tuple[int, float, str, bool] = (0, 0.0, "", False)

        # Hook içi hızlı durumlar
        self._held_shifts: set[int] = set()
        self._held_vks: set[int] = set()
        self._suppressed_vks: set[int] = set()
        self._held_mouse: set[str] = set()
        self._suppressed_mouse: set[str] = set()

        self._event_queue: collections.deque[tuple[Any, ...]] = collections.deque()

        # Anında yanıt veren senkron tuş yakalama mekanizması
        self._capture_lock = threading.Lock()
        self._capture_action: str | None = None
        self._capture_event = threading.Event()
        self._capture_seq: int = 0
        self._capture_result: dict[str, Any] | None = None

        # Yapılandırma önbelleği
        self._cfg_snapshot: dict[str, Any] = {}
        self._active_profile: dict[str, Any] = {}
        self._active_profile_name: str = ""
        self._pencere_adi_lower: str = "forza"
        self._vk_to_action: dict[int, str] = {}
        self._mouse_to_action: dict[str, str] = {}
        self._custom_map: dict[str, dict[str, Any]] = {}
        self._sync_from_config(self._config_manager.get_snapshot())
        self._config_manager.subscribe(self._sync_from_config)

        self._mouse_listener: mouse.Listener | None = None
        self._kbd_listener: keyboard.Listener | None = None
        self._loop_thread: threading.Thread | None = None
        self._beep_worker = _BeepWorker()

    # ===================== YAPILANDIRMA SENKRONİZASYONU =====================

    def _sync_from_config(self, cfg: dict[str, Any]) -> None:
        """Etkin özellikleri ve tuş tablolarını kilitlenmeden anında yeniler."""
        active_name = cfg["aktif_profil"]
        profile = cfg["profiller"][active_name]
        enabled_map = cfg.get("islem_aktif", {})

        analog_ok = bool(profile.get("analog_pedal_aktif", True))
        hassas_ok = bool(profile.get("hassas_mod_ozelligi", True))
        dir_ok = bool(profile.get("direksiyon_aktif", True))

        vk_map: dict[int, str] = {}
        mouse_map: dict[str, str] = {}

        for action_id, code in cfg.get("tus_atamalari", {}).items():
            if not code:
                continue
            if not enabled_map.get(action_id, True):
                continue
            # İlgili ana özellik kapatılmışsa tuşu hiç yakalama/yutma
            if action_id in ("gaz", "fren") and not analog_ok:
                continue
            if action_id == "hassas_mod" and not hassas_ok:
                continue
            if action_id == "direksiyon_sifirla" and not dir_ok:
                continue

            if is_mouse_code(code):
                mouse_map[code] = action_id
            else:
                vk = code_to_vk(code)
                if vk is not None:
                    vk_map[vk] = action_id

        custom_map: dict[str, dict[str, Any]] = {}
        for item in cfg.get("ozel_tuslar", []):
            cid = item.get("id")
            if not cid:
                continue
            custom_map[cid] = item
            if not item.get("aktif", True):
                continue
            code = item.get("input_code")
            if not code:
                continue
            if is_mouse_code(code):
                mouse_map[code] = cid
            else:
                vk = code_to_vk(code)
                if vk is not None:
                    vk_map[vk] = cid

        self._cfg_snapshot = cfg
        self._active_profile_name = active_name
        self._active_profile = profile
        self._direksiyon_aktif = dir_ok
        self._sol_tik_modu = bool(profile.get("sol_tik_modu", True))
        self._pencere_adi_lower = cfg["pencere_adi"].strip().lower()
        self._vk_to_action = vk_map
        self._mouse_to_action = mouse_map
        self._custom_map = custom_map
        self._hwnd_cache = (0, 0.0, "", False)

    # ===================== YAŞAM DÖNGÜSÜ =====================

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._stop_event.clear()

        if self._install_hooks:
            self._mouse_listener = mouse.Listener(
                win32_event_filter=self._mouse_filter
            )
            self._kbd_listener = keyboard.Listener(
                win32_event_filter=self._keyboard_filter
            )
            self._mouse_listener.start()
            self._kbd_listener.start()

        self._loop_thread = threading.Thread(
            target=self._run_loop, name="SteeringEngine250Hz", daemon=True
        )
        self._loop_thread.start()

    def stop(self) -> None:
        if not self._running and self._stop_event.is_set():
            self._release_all_gamepad()
            return

        self._running = False
        self._stop_event.set()
        self.cancel_key_capture()

        if self._loop_thread and self._loop_thread.is_alive():
            if threading.current_thread() is not self._loop_thread:
                self._loop_thread.join(timeout=1.0)

        for listener in (self._mouse_listener, self._kbd_listener):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass
        self._mouse_listener = None
        self._kbd_listener = None

        self._release_all_gamepad()
        self._beep_worker.stop()

    # ===================== DIŞ KONTROLLER (UI API) =====================

    def set_enabled(self, enabled: bool) -> bool:
        new_state = bool(enabled)
        if self._aktif != new_state:
            self._aktif = new_state
            self._event_queue.append(("set_enabled", new_state))
        return self._aktif

    def toggle_enabled(self) -> bool:
        return self.set_enabled(not self._aktif)

    def reset_gear(self) -> int:
        self._vites = 1
        return self._vites

    def reset_steering(self) -> None:
        self._event_queue.append(("action", "direksiyon_sifirla", True))

    def test_gamepad_output(self, output_id: str) -> tuple[bool, str]:
        """Seçili Xbox 360 düğmesine veya tetiğine 200 ms test sinyali gönderir."""
        if output_id not in XBOX_BUTTON_MAP and output_id not in ("RT", "LT"):
            return False, "Geçersiz sanal kumanda çıktısı."

        def _pulse() -> None:
            with self._pad_lock:
                try:
                    if output_id == "RT":
                        self._pad.right_trigger_float(value_float=1.0)
                    elif output_id == "LT":
                        self._pad.left_trigger_float(value_float=1.0)
                    else:
                        self._pad.press_button(button=XBOX_BUTTON_MAP[output_id])
                    self._pad.update()
                except Exception:
                    return
            time.sleep(0.20)
            with self._pad_lock:
                try:
                    if output_id == "RT":
                        self._pad.right_trigger_float(value_float=0.0)
                    elif output_id == "LT":
                        self._pad.left_trigger_float(value_float=0.0)
                    else:
                        self._pad.release_button(button=XBOX_BUTTON_MAP[output_id])
                    self._pad.update()
                except Exception:
                    pass

        threading.Thread(target=_pulse, name="GamepadTest", daemon=True).start()
        return True, f"Sanal kumandada '{output_id}' sinyali gönderildi."

    def capture_key_blocking(self, action_id: str, timeout: float = 15.0) -> dict[str, Any]:
        """
        Belirtilen işlem için yeni klavye tuşu veya fare düğmesini bekler ve
        sonucu doğrudan döndürür (evaluate_js bağımlılığı olmadan anında yanıt).
        """
        if not self._config_manager.has_action(action_id):
            return {"ok": False, "cancelled": True, "message": "Geçersiz işlem."}

        with self._capture_lock:
            self._capture_event.clear()
            self._capture_result = None
            self._capture_action = action_id

        finished = self._capture_event.wait(timeout=timeout)
        with self._capture_lock:
            if not finished:
                if self._capture_action == action_id:
                    self._capture_action = None
                return {
                    "ok": False,
                    "cancelled": True,
                    "message": "Süre doldu; tuş ataması iptal edildi.",
                }
            res = dict(self._capture_result or {"ok": False, "cancelled": True})
            return res

    def start_key_capture(self, action_id: str) -> tuple[bool, str]:
        if not self._config_manager.has_action(action_id):
            return False, "Geçersiz işlem."
        with self._capture_lock:
            self._capture_event.clear()
            self._capture_result = None
            self._capture_action = action_id
        return True, "Yeni tuş veya fare düğmesine basın..."

    def cancel_key_capture(self) -> None:
        with self._capture_lock:
            if self._capture_action is not None:
                self._capture_action = None
                self._capture_seq += 1
                self._capture_result = {
                    "seq": self._capture_seq,
                    "cancelled": True,
                    "ok": False,
                    "message": "Tuş atama iptal edildi.",
                }
                self._capture_event.set()

    def get_state_snapshot(self) -> dict[str, Any]:
        """Arayüze ~30 Hz dönen canlı telemetri ve durum özeti."""
        profile = self._active_profile
        gears = profile.get("vites_carpanlari", [1.0] * 8)
        gear_idx = max(0, min(7, self._vites - 1))
        vites_carpani = (
            float(gears[gear_idx])
            if profile.get("vites_hassasiyeti_aktif", True)
            else 1.0
        )
        hassas_aktif = self._hassas_mod_aktif and bool(profile.get("hassas_mod_ozelligi", True))
        hassas_carpani = float(profile.get("hassas_mod_carpani", 0.5)) if hassas_aktif else 1.0
        etkin_hassasiyet = float(profile.get("hassasiyet", 0.002)) * vites_carpani * hassas_carpani

        return {
            "aktif": self._aktif,
            "forza_aktif": self._forza_aktif,
            "calisiyor": self._aktif and self._forza_aktif,
            "aktif_profil": self._active_profile_name,
            "config_version": self._config_manager.version,
            "direksiyon_aktif": bool(profile.get("direksiyon_aktif", True)),
            "direksiyon_ham": round(self._direksiyon, 4),
            "direksiyon_cikis": round(self._cikis, 4),
            "gaz": round(self._gaz, 4),
            "fren": round(self._fren, 4),
            "vites": self._vites,
            "vites_carpani": round(vites_carpani, 3),
            "hassas_mod_aktif": hassas_aktif,
            "sol_tik_modu": self._sol_tik_modu,
            "sol_tik_basili": self._sol_tik_basili,
            "hiz_carpani": round(self._hiz_carpani, 2),
            "etkin_hassasiyet": round(etkin_hassasiyet, 6),
            "baz_hassasiyet": round(float(profile.get("hassasiyet", 0.002)), 6),
            "yakalama_islemi": self._capture_action,
            "yakalama_sonucu": self._capture_result,
            "pencere_basligi": self._pencere_basligi,
        }

    # ===================== WIN32 PENCERE VE İMLEÇ =====================

    def _refresh_screen_center(self) -> None:
        try:
            w = self._user32.GetSystemMetrics(0)
            h = self._user32.GetSystemMetrics(1)
            if w > 0 and h > 0:
                self._ekran_x = w // 2
                self._ekran_y = h // 2
        except Exception:
            pass

    def _get_cursor_pos(self) -> tuple[int, int]:
        pt = _POINT()
        self._user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def _center_cursor(self) -> None:
        self._user32.SetCursorPos(self._ekran_x, self._ekran_y)

    def _is_forza_active_fast(self, force_refresh: bool = False) -> bool:
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            self._hwnd_cache = (0, 0.0, "", False)
            return False

        now = time.perf_counter()
        c_hwnd, c_time, _, c_match = self._hwnd_cache
        if not force_refresh and hwnd == c_hwnd and (now - c_time) < 0.08:
            return c_match

        pid = wintypes.DWORD(0)
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in self._excluded_pids:
            is_match = False
            title = ""
        else:
            cls_buf = ctypes.create_unicode_buffer(128)
            self._user32.GetClassNameW(hwnd, cls_buf, 128)
            if cls_buf.value in _EXCLUDED_WINDOW_CLASSES:
                is_match = False
                title = ""
            else:
                length = self._user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    self._user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value
                else:
                    title = ""
                target = self._pencere_adi_lower
                is_match = bool(target) and (target in title.lower())

        self._hwnd_cache = (hwnd, now, title, is_match)
        return is_match

    # ===================== WIN32 OLAY FİLTRELERİ (HOOK) =====================

    def _trigger_emergency_exit(self) -> None:
        if self._emergency_triggered:
            return
        self._emergency_triggered = True
        self._running = False
        self._stop_event.set()
        self.cancel_key_capture()
        cb = self._on_emergency_exit
        if cb is not None:
            threading.Thread(target=cb, name="EmergencyExit", daemon=True).start()

    def _mouse_filter(self, msg: int, data: Any) -> bool:
        if msg == WM_MOUSEMOVE:
            return False

        code: str | None = None
        is_down = False
        is_impulse = False

        if msg == WM_MOUSEWHEEL:
            delta = ctypes.c_short((data.mouseData >> 16) & 0xFFFF).value
            if delta > 0:
                code = "mouse:wheel_up"
                is_down = True
                is_impulse = True
            elif delta < 0:
                code = "mouse:wheel_down"
                is_down = True
                is_impulse = True
            else:
                return False
        elif msg == WM_XBUTTONDOWN or msg == WM_XBUTTONUP:
            xbtn = (data.mouseData >> 16) & 0xFFFF
            if xbtn == 1:
                code = "mouse:x1"
            elif xbtn == 2:
                code = "mouse:x2"
            else:
                return False
            is_down = msg == WM_XBUTTONDOWN
        elif msg == WM_MBUTTONDOWN or msg == WM_MBUTTONUP:
            code = "mouse:middle"
            is_down = msg == WM_MBUTTONDOWN
        elif msg == WM_RBUTTONDOWN or msg == WM_RBUTTONUP:
            code = "mouse:right"
            is_down = msg == WM_RBUTTONDOWN
        elif msg == WM_LBUTTONDOWN or msg == WM_LBUTTONUP:
            code = "mouse:left"
            is_down = msg == WM_LBUTTONDOWN
        else:
            return False

        # --- Tuş yakalama modu ---
        capture_action = self._capture_action
        if capture_action is not None:
            if code == "mouse:left":
                return False
            if is_impulse:
                self._capture_action = None
                self._event_queue.append(("capture_input", capture_action, code))
                if self._mouse_listener is not None:
                    self._mouse_listener.suppress_event()
                return False
            if is_down:
                self._capture_action = None
                self._event_queue.append(("capture_input", capture_action, code))
                self._suppressed_mouse.add(code)
                if self._mouse_listener is not None:
                    self._mouse_listener.suppress_event()
                return False
            if code in self._suppressed_mouse:
                self._suppressed_mouse.discard(code)
                if self._mouse_listener is not None:
                    self._mouse_listener.suppress_event()
            return False

        # --- Sol Tık Basılı Direksiyon Modu ---
        if code == "mouse:left":
            if not is_down:
                was_suppressed = code in self._suppressed_mouse
                if was_suppressed:
                    self._suppressed_mouse.discard(code)
                self._held_mouse.discard(code)
                self._event_queue.append(("sol_tik", False))
                if was_suppressed and self._mouse_listener is not None:
                    self._mouse_listener.suppress_event()
                return False
            if (
                self._direksiyon_aktif
                and self._sol_tik_modu
                and self._is_forza_active_fast()
                and self._aktif
            ):
                is_repeat = code in self._held_mouse
                self._held_mouse.add(code)
                if not is_repeat:
                    self._event_queue.append(("sol_tik", True))
                self._suppressed_mouse.add(code)
                if self._mouse_listener is not None:
                    self._mouse_listener.suppress_event()
            return False

        action = self._mouse_to_action.get(code)

        if not is_impulse and not is_down:
            was_suppressed = code in self._suppressed_mouse
            if was_suppressed:
                self._suppressed_mouse.discard(code)
            self._held_mouse.discard(code)
            if action is not None:
                self._event_queue.append(("action", action, False))
            if was_suppressed and self._mouse_listener is not None:
                self._mouse_listener.suppress_event()
            return False

        if action is None:
            return False

        forza_aktif = self._is_forza_active_fast()
        aktif = self._aktif

        if action == "ac_kapat":
            if forza_aktif:
                if is_impulse or code not in self._held_mouse:
                    if not is_impulse:
                        self._held_mouse.add(code)
                    self._event_queue.append(("action", "ac_kapat", True))
                if aktif or code in self._suppressed_mouse:
                    if not is_impulse:
                        self._suppressed_mouse.add(code)
                    if self._mouse_listener is not None:
                        self._mouse_listener.suppress_event()
            return False

        if forza_aktif and aktif:
            if is_impulse:
                self._event_queue.append(("action", action, True))
                if self._mouse_listener is not None:
                    self._mouse_listener.suppress_event()
            else:
                is_repeat = code in self._held_mouse
                self._held_mouse.add(code)
                if not is_repeat:
                    self._event_queue.append(("action", action, True))
                self._suppressed_mouse.add(code)
                if self._mouse_listener is not None:
                    self._mouse_listener.suppress_event()

        return False

    def _keyboard_filter(self, msg: int, data: Any) -> bool:
        is_down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        is_up = msg in (WM_KEYUP, WM_SYSKEYUP)
        if not (is_down or is_up):
            return False

        vk = int(data.vkCode)

        if vk in (VK_LSHIFT, VK_RSHIFT, VK_SHIFT):
            if is_down:
                self._held_shifts.add(vk)
            else:
                self._held_shifts.discard(vk)

        # Acil çıkış: Shift + Esc her durumda çalışır
        if is_down and vk == VK_ESCAPE:
            shift_now = bool(self._held_shifts) or bool(
                self._user32.GetAsyncKeyState(VK_SHIFT) & 0x8000
            )
            if shift_now:
                self._trigger_emergency_exit()
                return False

        # --- Tuş yakalama modu ---
        capture_action = self._capture_action
        if capture_action is not None:
            if is_down:
                if vk == VK_ESCAPE:
                    self._capture_action = None
                    self._event_queue.append(("capture_cancel",))
                    self._suppressed_vks.add(vk)
                    if self._kbd_listener is not None:
                        self._kbd_listener.suppress_event()
                    return False
                if vk in (VK_LWIN, VK_RWIN):
                    return False
                code = vk_to_code(vk)
                self._capture_action = None
                self._event_queue.append(("capture_input", capture_action, code))
                self._suppressed_vks.add(vk)
                if self._kbd_listener is not None:
                    self._kbd_listener.suppress_event()
                return False
            if vk in self._suppressed_vks:
                self._suppressed_vks.discard(vk)
                if self._kbd_listener is not None:
                    self._kbd_listener.suppress_event()
            return False

        # --- Normal çalışma modu ---
        action = self._vk_to_action.get(vk)

        if is_up:
            was_suppressed = vk in self._suppressed_vks
            if was_suppressed:
                self._suppressed_vks.discard(vk)
            self._held_vks.discard(vk)
            if action is not None:
                self._event_queue.append(("action", action, False))
            if was_suppressed and self._kbd_listener is not None:
                self._kbd_listener.suppress_event()
            return False

        if action is None:
            return False

        forza_aktif = self._is_forza_active_fast()
        aktif = self._aktif

        if action == "ac_kapat":
            if forza_aktif:
                is_repeat = vk in self._held_vks
                self._held_vks.add(vk)
                if not is_repeat:
                    self._event_queue.append(("action", "ac_kapat", True))
                if aktif or vk in self._suppressed_vks:
                    self._suppressed_vks.add(vk)
                    if self._kbd_listener is not None:
                        self._kbd_listener.suppress_event()
            return False

        if forza_aktif and aktif:
            is_repeat = vk in self._held_vks
            self._held_vks.add(vk)
            if not is_repeat:
                self._event_queue.append(("action", action, True))
            self._suppressed_vks.add(vk)
            if self._kbd_listener is not None:
                self._kbd_listener.suppress_event()

        return False

    # ===================== OLAY İŞLEME VE SANAL KUMANDA =====================

    def _beep(self, tones: list[tuple[int, int]]) -> None:
        if self._cfg_snapshot.get("sesli_uyari", True):
            self._beep_worker.play(tones)

    def _queue_button_pulse(self, output_id: str, now: float) -> None:
        dur = float(self._cfg_snapshot.get("vites_basma_suresi", 0.05))
        state = self._pulse_states.get(output_id)
        if state is None:
            self._pulse_states[output_id] = {
                "phase": "press",
                "until": now + dur,
                "pending": 0,
            }
        else:
            state["pending"] = min(3, state["pending"] + 1)

    def _update_pulses(self, now: float) -> set[str]:
        dur = float(self._cfg_snapshot.get("vites_basma_suresi", 0.05))
        active_outputs: set[str] = set()
        finished: list[str] = []

        for out_id, state in self._pulse_states.items():
            if state["phase"] == "press":
                if now < state["until"]:
                    active_outputs.add(out_id)
                elif state["pending"] > 0:
                    state["phase"] = "gap"
                    state["until"] = now + PULSE_GAP_SEC
                else:
                    finished.append(out_id)
            else:
                if now >= state["until"]:
                    state["pending"] -= 1
                    state["phase"] = "press"
                    state["until"] = now + dur
                    active_outputs.add(out_id)

        for out_id in finished:
            del self._pulse_states[out_id]

        return active_outputs

    def _process_events(self, now: float) -> None:
        while self._event_queue:
            try:
                ev = self._event_queue.popleft()
            except IndexError:
                break

            kind = ev[0]

            if kind == "capture_cancel":
                with self._capture_lock:
                    self._capture_seq += 1
                    self._capture_result = {
                        "seq": self._capture_seq,
                        "cancelled": True,
                        "ok": False,
                        "message": "Tuş atama iptal edildi.",
                    }
                    self._capture_event.set()
                continue

            if kind == "capture_input":
                _, action_id, code = ev
                ok, msg, conflict_id = self._config_manager.set_key_binding(action_id, code)
                with self._capture_lock:
                    self._capture_seq += 1
                    self._capture_result = {
                        "seq": self._capture_seq,
                        "cancelled": False,
                        "ok": ok,
                        "conflict": not ok and conflict_id is not None,
                        "conflict_action_id": conflict_id,
                        "action_id": action_id,
                        "code": code,
                        "label": input_display_name(code),
                        "message": msg,
                    }
                    self._capture_event.set()
                if ok:
                    self._beep([(980, 35)])
                else:
                    self._beep([(420, 90)])
                continue

            if kind == "sol_tik":
                _, pressed = ev
                if pressed and self._aktif and self._forza_aktif and self._direksiyon_aktif:
                    self._sol_tik_basili = True
                    self._fare_hizi = 0.0
                    self._hiz_carpani = 1.0
                    self._center_cursor()
                else:
                    self._sol_tik_basili = False
                    self._fare_hizi = 0.0
                    self._hiz_carpani = 1.0
                continue

            if kind == "set_enabled":
                _, new_state = ev
                if not new_state:
                    self._reset_driving_state()
                    self._beep([(520, 55)])
                else:
                    self._beep([(920, 45)])
                continue

            if kind != "action":
                continue

            _, action, pressed = ev

            if action == "ac_kapat":
                if pressed:
                    self._aktif = not self._aktif
                    if not self._aktif:
                        self._reset_driving_state()
                        self._beep([(520, 55)])
                    else:
                        self._direksiyon = 0.0
                        self._refresh_screen_center()
                        if self._forza_aktif and self._direksiyon_aktif:
                            self._center_cursor()
                        self._beep([(920, 45)])
                continue

            # Bırakma olayları her durumda işlenir
            if not pressed:
                if action == "gaz":
                    self._gaz_basili = False
                elif action == "fren":
                    self._fren_basili = False
                elif action == "hassas_mod":
                    self._hassas_mod_aktif = False
                elif action in ("debriyaj", "el_freni") or action in self._custom_map:
                    self._held_gamepad_actions.discard(action)
                continue

            if not (self._aktif and self._forza_aktif):
                continue

            pad_map = self._cfg_snapshot.get("kumanda_atamalari", {})

            if action == "gaz":
                self._gaz_basili = True
            elif action == "fren":
                self._fren_basili = True
            elif action == "hassas_mod":
                self._hassas_mod_aktif = True
            elif action in ("debriyaj", "el_freni"):
                self._held_gamepad_actions.add(action)
            elif action == "direksiyon_sifirla":
                self._direksiyon = 0.0
            elif action == "vites_yukselt":
                self._vites = min(8, self._vites + 1)
                out_id = pad_map.get("vites_yukselt", "B")
                self._queue_button_pulse(out_id, now)
            elif action == "vites_dusur":
                self._vites = max(1, self._vites - 1)
                out_id = pad_map.get("vites_dusur", "X")
                self._queue_button_pulse(out_id, now)
            elif action == "vites_sifirla":
                self._vites = 1
                self._beep([(760, 40)])
            elif action == "hassasiyet_artir":
                self._config_manager.adjust_sensitivity(+1)
                self._beep([(1050, 40)])
            elif action == "hassasiyet_azalt":
                self._config_manager.adjust_sensitivity(-1)
                self._beep([(680, 40)])
            elif action == "sonraki_profil":
                self._config_manager.cycle_next_profile()
                self._beep([(820, 35), (1140, 45)])
            elif action in self._custom_map:
                item = self._custom_map[action]
                out_id = item.get("gamepad_button", "Y")
                if item.get("mode") == "tek_basis":
                    self._queue_button_pulse(out_id, now)
                else:
                    self._held_gamepad_actions.add(action)

    def _release_all_gamepad(self) -> None:
        with self._pad_lock:
            try:
                self._pad.reset()
                self._pad.update()
            except Exception:
                pass
            self._pressed_pad_buttons.clear()

    def _reset_driving_state(self) -> None:
        self._direksiyon = 0.0
        self._cikis = 0.0
        self._gaz = 0.0
        self._fren = 0.0
        self._gaz_basili = False
        self._fren_basili = False
        self._hassas_mod_aktif = False
        self._sol_tik_basili = False
        self._fare_hizi = 0.0
        self._hiz_carpani = 1.0
        self._held_gamepad_actions.clear()
        self._pulse_states.clear()
        self._release_all_gamepad()

    def _write_gamepad_frame(
        self, stick_x: float, rt: float, lt: float, desired_buttons: set[str]
    ) -> None:
        with self._pad_lock:
            to_release = self._pressed_pad_buttons - desired_buttons
            for btn_id in to_release:
                xbtn = XBOX_BUTTON_MAP.get(btn_id)
                if xbtn is not None:
                    self._pad.release_button(button=xbtn)

            to_press = desired_buttons - self._pressed_pad_buttons
            for btn_id in to_press:
                xbtn = XBOX_BUTTON_MAP.get(btn_id)
                if xbtn is not None:
                    self._pad.press_button(button=xbtn)

            self._pressed_pad_buttons = set(desired_buttons)
            self._pad.left_joystick_float(x_value_float=stick_x, y_value_float=0.0)
            self._pad.right_trigger_float(value_float=rt)
            self._pad.left_trigger_float(value_float=lt)
            self._pad.update()

    # ===================== 250 HZ ANA MOTOR DÖNGÜSÜ =====================

    def _step_triggers(self, dt: float, profile: dict[str, Any]) -> None:
        """Analog Gaz ve Fren rampalarını attack / release eğrisine göre günceller."""
        if not bool(profile.get("analog_pedal_aktif", True)):
            self._gaz = 0.0
            self._fren = 0.0
            return

        maks_gaz = float(profile.get("maks_gaz", 1.0))
        gaz_attack = float(profile.get("gaz_attack", 0.18))
        gaz_release = float(profile.get("gaz_release", 0.10))
        fren_attack = float(profile.get("fren_attack", 0.14))
        fren_release = float(profile.get("fren_release", 0.08))

        if self._gaz_basili:
            if self._gaz < maks_gaz:
                if gaz_attack <= 0.001:
                    self._gaz = maks_gaz
                else:
                    self._gaz = min(maks_gaz, self._gaz + dt / gaz_attack)
            elif self._gaz > maks_gaz:
                self._gaz = maks_gaz
        else:
            if self._gaz > 0.0:
                if gaz_release <= 0.001:
                    self._gaz = 0.0
                else:
                    self._gaz = max(0.0, self._gaz - dt / gaz_release)

        if self._fren_basili:
            if fren_attack <= 0.001:
                self._fren = 1.0
            else:
                self._fren = min(1.0, self._fren + dt / fren_attack)
        else:
            if self._fren > 0.0:
                if fren_release <= 0.001:
                    self._fren = 0.0
                else:
                    self._fren = max(0.0, self._fren - dt / fren_release)

    def _run_loop(self) -> None:
        self._winmm.timeBeginPeriod(1)
        onceki = time.perf_counter()
        son_hareket = onceki
        onceki_calisiyor = False

        try:
            while not self._stop_event.is_set():
                simdi = time.perf_counter()
                dt = min(max(simdi - onceki, 0.0), 0.05)
                onceki = simdi

                shift_down = bool(self._held_shifts) or bool(
                    self._user32.GetAsyncKeyState(VK_SHIFT) & 0x8000
                )
                if shift_down and (self._user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000):
                    self._trigger_emergency_exit()
                    break

                self._forza_aktif = self._is_forza_active_fast()
                self._pencere_basligi = self._hwnd_cache[2]

                # Tuş yakalama ve tüm hook olaylarını her zaman işle
                self._process_events(simdi)

                calisiyor = self._aktif and self._forza_aktif

                if not calisiyor:
                    if onceki_calisiyor:
                        self._reset_driving_state()
                    onceki_calisiyor = False
                    self._stop_event.wait(0.015)
                    continue

                profile = self._active_profile
                dir_aktif = bool(profile.get("direksiyon_aktif", True))

                if not onceki_calisiyor:
                    self._refresh_screen_center()
                    if dir_aktif:
                        self._center_cursor()
                    self._direksiyon = 0.0
                    self._cikis = 0.0
                    onceki_calisiyor = True
                    son_hareket = simdi
                    self._stop_event.wait(LOOP_TARGET_DT)
                    continue

                # 1. Direksiyon (açıksa)
                if dir_aktif:
                    sol_tik_modu = bool(profile.get("sol_tik_modu", True))
                    sol_tik_don = bool(profile.get("sol_tik_birakinca_don", True))
                    hiz_ivmesi = (
                        float(profile.get("hiz_ivmesi", 1.2))
                        if profile.get("hiz_ivmesi_aktif", True)
                        else 0.0
                    )

                    x, _ = self._get_cursor_pos()
                    dx = x - self._ekran_x
                    if dx != 0:
                        self._center_cursor()

                    gears = profile.get("vites_carpanlari", [1.0] * 8)
                    gear_idx = max(0, min(7, self._vites - 1))
                    vites_carpani = (
                        float(gears[gear_idx])
                        if profile.get("vites_hassasiyeti_aktif", True)
                        else 1.0
                    )
                    hassas_etkin = self._hassas_mod_aktif and bool(
                        profile.get("hassas_mod_ozelligi", True)
                    )
                    hassas_carpani = (
                        float(profile.get("hassas_mod_carpani", 0.5))
                        if hassas_etkin
                        else 1.0
                    )
                    etkin_hassasiyet = (
                        float(profile.get("hassasiyet", 0.0020))
                        * vites_carpani
                        * hassas_carpani
                    )

                    if sol_tik_modu:
                        if self._sol_tik_basili:
                            inst_speed = abs(dx) / max(dt, 0.001)
                            alpha = 1.0 - math.exp(-dt / 0.025)
                            self._fare_hizi += (inst_speed - self._fare_hizi) * alpha
                            self._hiz_carpani = 1.0 + hiz_ivmesi * min(
                                3.5, self._fare_hizi / 1000.0
                            )
                            if dx != 0:
                                self._direksiyon += dx * etkin_hassasiyet * self._hiz_carpani
                                son_hareket = simdi
                        else:
                            self._fare_hizi = 0.0
                            self._hiz_carpani = 1.0
                            if sol_tik_don and self._direksiyon != 0.0:
                                birakma_hizi = float(profile.get("birakma_donus_hizi", 4.0))
                                adim = birakma_hizi * dt
                                if abs(self._direksiyon) <= adim:
                                    self._direksiyon = 0.0
                                else:
                                    self._direksiyon -= adim if self._direksiyon > 0.0 else -adim
                    else:
                        inst_speed = abs(dx) / max(dt, 0.001)
                        alpha = 1.0 - math.exp(-dt / 0.025)
                        self._fare_hizi += (inst_speed - self._fare_hizi) * alpha
                        self._hiz_carpani = 1.0 + hiz_ivmesi * min(
                            3.5, self._fare_hizi / 1000.0
                        )
                        if dx != 0:
                            self._direksiyon += dx * etkin_hassasiyet * self._hiz_carpani
                            son_hareket = simdi

                        ortaya_donus = bool(profile.get("ortaya_donus", True))
                        durgunluk = float(profile.get("durgunluk_suresi", 0.06))
                        donus_hizi = float(profile.get("ortaya_donus_hizi", 2.2))
                        if (
                            ortaya_donus
                            and (simdi - son_hareket) > durgunluk
                            and self._direksiyon != 0.0
                        ):
                            adim = donus_hizi * dt
                            if abs(self._direksiyon) <= adim:
                                self._direksiyon = 0.0
                            else:
                                self._direksiyon -= adim if self._direksiyon > 0.0 else -adim

                    self._direksiyon = max(-1.0, min(1.0, self._direksiyon))

                    merkez_ok = bool(profile.get("merkez_yumusatma_aktif", True))
                    self._cikis = compute_steering_output(
                        self._direksiyon,
                        merkez_bolgesi=float(profile.get("merkez_bolgesi", 0.0)) if merkez_ok else 0.0,
                        merkez_kazanci=float(profile.get("merkez_kazanci", 1.0)) if merkez_ok else 1.0,
                        egri=float(profile.get("egri", 1.35)),
                        olu_bolge_telafi=float(profile.get("olu_bolge_telafi", 0.0)),
                    )
                else:
                    self._direksiyon = 0.0
                    self._cikis = 0.0
                    self._fare_hizi = 0.0
                    self._hiz_carpani = 1.0

                # 2. Analog Gaz / Fren
                self._step_triggers(dt, profile)

                # 3. Tüm sanal Xbox 360 düğme ve tetik çıktılarını birleştir
                pad_map = self._cfg_snapshot.get("kumanda_atamalari", {})
                active_outputs = self._update_pulses(simdi)

                rt_out = 0.0
                lt_out = 0.0
                desired_buttons: set[str] = set()

                # Gaz çıktısı (RT, LT veya herhangi bir Xbox düğmesi olabilir)
                gaz_out = pad_map.get("gaz", "RT")
                if gaz_out == "RT":
                    rt_out = max(rt_out, self._gaz)
                elif gaz_out == "LT":
                    lt_out = max(lt_out, self._gaz)
                elif self._gaz_basili and bool(profile.get("analog_pedal_aktif", True)):
                    desired_buttons.add(gaz_out)

                # Fren çıktısı (LT, RT veya herhangi bir Xbox düğmesi olabilir)
                fren_out = pad_map.get("fren", "LT")
                if fren_out == "LT":
                    lt_out = max(lt_out, self._fren)
                elif fren_out == "RT":
                    rt_out = max(rt_out, self._fren)
                elif self._fren_basili and bool(profile.get("analog_pedal_aktif", True)):
                    desired_buttons.add(fren_out)

                # Darbe (vites ve tek basış özel tuşlar)
                for out_id in active_outputs:
                    if out_id == "RT":
                        rt_out = 1.0
                    elif out_id == "LT":
                        lt_out = 1.0
                    else:
                        desired_buttons.add(out_id)

                # Basılı tutulan yerleşik + özel tuşlar
                for held_act in self._held_gamepad_actions:
                    if held_act in self._custom_map:
                        out_id = self._custom_map[held_act].get("gamepad_button")
                    else:
                        out_id = pad_map.get(held_act)
                    if not out_id:
                        continue
                    if out_id == "RT":
                        rt_out = 1.0
                    elif out_id == "LT":
                        lt_out = 1.0
                    else:
                        desired_buttons.add(out_id)

                self._write_gamepad_frame(self._cikis, rt_out, lt_out, desired_buttons)

                elapsed = time.perf_counter() - simdi
                kalan = LOOP_TARGET_DT - elapsed
                if kalan > 0.0005:
                    time.sleep(kalan)
        finally:
            self._release_all_gamepad()
            try:
                self._winmm.timeEndPeriod(1)
            except Exception:
                pass
