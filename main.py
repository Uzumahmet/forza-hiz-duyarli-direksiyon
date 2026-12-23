"""
Forza Fare Direksiyon — Ana Uygulama, Sol Üst Mini Kare HUD ve PyWebView Köprüsü

250 Hz direksiyon motorunu arka planda başlatır, ana ayar panelini ve
Forza aktifken ekranın sol üst köşesinde odak çalmadan yüzen mini kare HUD'u
`js_api` ile motora bağlar.

Not: EdgeChromium/WebView2 çoklu pencere ortamında kilitlenmeyi önlemek için
canlı ~30 Hz telemetri doğrudan arayüzden `durum_al()` ile çekilir ve tuş yakalama
`yakala_tus()` üzerinden anında sonuç döndürür (arka plandan `evaluate_js` kullanılmaz).
"""

from __future__ import annotations

import atexit
import ctypes
import os
import signal
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

from config import ConfigManager
from engine import SteeringEngine

BASE_DIR = Path(__file__).resolve().parent
UI_INDEX_PATH = BASE_DIR / "ui" / "index.html"
UI_HUD_PATH = BASE_DIR / "ui" / "hud.html"

# Win32 sabitleri (mini HUD'un Forza'dan odak çalmaması ve en üstte kalması için)
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4

_user32 = ctypes.windll.user32 if os.name == "nt" else None
if _user32 is not None:
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]


def _get_native_hwnd(win: Any) -> int:
    native = getattr(win, "native", None)
    if native is None:
        return 0
    try:
        return int(native.Handle.ToInt64())
    except Exception:
        try:
            return int(native.Handle.ToInt32())
        except Exception:
            return 0


def _show_hud_no_activate(hud_win: Any) -> None:
    """Mini kare HUD'u Forza'nın odağını ÇALMADAN sol üstte ve en üstte gösterir."""
    hwnd = _get_native_hwnd(hud_win)
    if hwnd and _user32 is not None:
        try:
            ex = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            desired = ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
            if ex != desired:
                _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, desired)
            _user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            _user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
            return
        except Exception:
            pass
    try:
        hud_win.show()
    except Exception:
        pass


def _keep_hud_topmost(hud_win: Any) -> None:
    hwnd = _get_native_hwnd(hud_win)
    if hwnd and _user32 is not None:
        try:
            _user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        except Exception:
            pass


def _hide_hud_silent(hud_win: Any) -> None:
    hwnd = _get_native_hwnd(hud_win)
    if hwnd and _user32 is not None:
        try:
            _user32.ShowWindow(hwnd, SW_HIDE)
            return
        except Exception:
            pass
    try:
        hud_win.hide()
    except Exception:
        pass


class JsApi:
    """
    PyWebView `js_api` köprüsü (hem ana ayar penceresi hem sol üst mini kare HUD kullanır).
    Not: İç referanslar `_` ile başlar; böylece PyWebView serileştiricisi
    pencere veya motor nesnelerini JavaScript tarafına aktarmaya çalışmaz.
    """

    def __init__(
        self,
        config_manager: ConfigManager,
        engine: SteeringEngine,
        on_request_close: Any,
        on_enter_mini_hud: Any,
        on_expand_main: Any,
    ) -> None:
        self._config = config_manager
        self._engine = engine
        self._on_request_close = on_request_close
        self._on_enter_mini_hud = on_enter_mini_hud
        self._on_expand_main = on_expand_main

    def baslangic_verisi(self) -> dict[str, Any]:
        payload = self._config.get_ui_payload()
        payload["durum"] = self._engine.get_state_snapshot()
        return payload

    def durum_al(self) -> dict[str, Any]:
        """~30 Hz telemetri sorgusu."""
        return self._engine.get_state_snapshot()

    def motor_durumu_ayarla(self, aktif: bool) -> dict[str, Any]:
        sonuc = self._engine.set_enabled(bool(aktif))
        return {"ok": True, "aktif": sonuc}

    def vites_sifirla(self) -> dict[str, Any]:
        vites = self._engine.reset_gear()
        return {"ok": True, "vites": vites}

    def direksiyon_sifirla(self) -> dict[str, Any]:
        self._engine.reset_steering()
        return {"ok": True}

    def mini_hud_ac(self) -> dict[str, Any]:
        if callable(self._on_enter_mini_hud):
            self._on_enter_mini_hud()
        return {"ok": True}

    def tam_pencere_ac(self) -> dict[str, Any]:
        if callable(self._on_expand_main):
            self._on_expand_main()
        return {"ok": True}

    def sonraki_profil_gec(self) -> dict[str, Any]:
        yeni = self._config.cycle_next_profile()
        return {"ok": True, "aktif_profil": yeni, "payload": self._config.get_ui_payload()}

    def hassasiyet_adim_degistir(self, yon: int) -> dict[str, Any]:
        yeni = self._config.adjust_sensitivity(1 if int(yon) >= 0 else -1)
        return {"ok": True, "hassasiyet": yeni, "config_version": self._config.version}

    def sol_tik_modu_degistir(self) -> dict[str, Any]:
        profil = self._config.get_active_profile()
        yeni = not bool(profil.get("sol_tik_modu", True))
        guncel = self._config.update_profile_params({"sol_tik_modu": yeni})
        return {
            "ok": True,
            "sol_tik_modu": guncel["sol_tik_modu"],
            "config_version": self._config.version,
        }

    def profil_parametre_guncelle(self, guncellemeler: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(guncellemeler, dict):
            return {"ok": False, "message": "Geçersiz parametre paketi."}
        profil = self._config.update_profile_params(guncellemeler)
        return {
            "ok": True,
            "profil": profil,
            "config_version": self._config.version,
        }

    def genel_ayar_guncelle(self, guncellemeler: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(guncellemeler, dict):
            return {"ok": False, "message": "Geçersiz ayar paketi."}
        cfg = self._config.update_global_settings(guncellemeler)
        return {
            "ok": True,
            "config": cfg,
            "config_version": self._config.version,
        }

    def profil_sec(self, ad: str) -> dict[str, Any]:
        ok, msg = self._config.set_active_profile(str(ad))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def profil_olustur(self, ad: str, kaynak_ad: str | None = None) -> dict[str, Any]:
        ok, msg = self._config.create_profile(str(ad), kaynak_ad)
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def profil_yeniden_adlandir(self, eski_ad: str, yeni_ad: str) -> dict[str, Any]:
        ok, msg = self._config.rename_profile(str(eski_ad), str(yeni_ad))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def profil_sil(self, ad: str) -> dict[str, Any]:
        ok, msg = self._config.delete_profile(str(ad))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    # --- Esnek Tuş & Sanal Kumanda Atamaları ---

    def yakala_tus(self, islem_id: str) -> dict[str, Any]:
        """
        Kullanıcı yeni tuşa/fare düğmesine basana kadar bekler ve sonucu
        doğrudan Promise olarak döndürür (asla takılmaz).
        """
        res = self._engine.capture_key_blocking(str(islem_id), timeout=15.0)
        res["payload"] = self._config.get_ui_payload()
        return res

    def baslat_tus_yakala(self, islem_id: str) -> dict[str, Any]:
        ok, msg = self._engine.start_key_capture(str(islem_id))
        return {"ok": ok, "message": msg}

    def iptal_tus_yakala(self) -> dict[str, Any]:
        self._engine.cancel_key_capture()
        return {"ok": True}

    def tus_takas(self, islem_a: str, islem_b: str) -> dict[str, Any]:
        """Çakışma durumunda iki işlemin tuşlarını tek tıkla yer değiştirir."""
        ok, msg = self._config.swap_key_binding(str(islem_a), str(islem_b))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def tus_temizle(self, islem_id: str) -> dict[str, Any]:
        self._engine.cancel_key_capture()
        ok, msg, _ = self._config.set_key_binding(str(islem_id), None)
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def islem_aktif_ayarla(self, islem_id: str, aktif: bool) -> dict[str, Any]:
        ok, msg = self._config.set_action_enabled(str(islem_id), bool(aktif))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def islem_adi_ayarla(self, islem_id: str, yeni_ad: str) -> dict[str, Any]:
        ok, msg = self._config.set_action_label(str(islem_id), str(yeni_ad))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def kumanda_dugmesi_ata(self, islem_id: str, dugme_id: str) -> dict[str, Any]:
        ok, msg = self._config.set_gamepad_binding(str(islem_id), str(dugme_id))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def ozel_tus_ekle(
        self, ad: str, dugme_id: str = "Y", mod: str = "basili_tut"
    ) -> dict[str, Any]:
        ok, msg, item = self._config.add_custom_button(str(ad), str(dugme_id), str(mod))
        return {
            "ok": ok,
            "message": msg,
            "item": item,
            "payload": self._config.get_ui_payload(),
        }

    def ozel_tus_mod_ayarla(self, islem_id: str, mod: str) -> dict[str, Any]:
        ok, msg = self._config.update_custom_button_mode(str(islem_id), str(mod))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def ozel_tus_sil(self, islem_id: str) -> dict[str, Any]:
        self._engine.cancel_key_capture()
        ok, msg = self._config.delete_custom_button(str(islem_id))
        return {"ok": ok, "message": msg, "payload": self._config.get_ui_payload()}

    def kumanda_test_et(self, cikti_id: str) -> dict[str, Any]:
        ok, msg = self._engine.test_gamepad_output(str(cikti_id))
        return {"ok": ok, "message": msg}

    def varsayilana_don(self, sadece_aktif_profil: bool = False) -> dict[str, Any]:
        self._engine.cancel_key_capture()
        payload = self._config.reset_defaults(only_active_profile=bool(sadece_aktif_profil))
        return {
            "ok": True,
            "message": (
                "Aktif profil varsayılan değerlere döndürüldü."
                if sadece_aktif_profil
                else "Tüm ayarlar varsayılana döndürüldü."
            ),
            "payload": payload,
        }

    def uygulamayi_kapat(self) -> dict[str, Any]:
        if callable(self._on_request_close):
            self._on_request_close()
        return {"ok": True}


def main() -> None:
    try:
        import webview
    except ImportError:
        print(
            "Hata: 'pywebview' paketi yüklü değil.\n"
            "Lütfen 'baslat.bat' dosyasını çalıştırın veya şu komutu kullanın:\n"
            "    python -m pip install pywebview",
            file=sys.stderr,
        )
        sys.exit(1)

    config_manager = ConfigManager()

    ui_stop_event = threading.Event()
    shutdown_lock = threading.Lock()
    shutdown_done = False

    main_win_ref: list[Any] = [None]
    hud_win_ref: list[Any] = [None]
    engine_ref: list[SteeringEngine | None] = [None]
    hud_loaded = threading.Event()

    ui_state = {
        "hud_pinned": False,
        "hud_visible": False,
        "mini_hud_auto": bool(config_manager.get_snapshot().get("mini_hud_aktif", True)),
    }

    def _on_cfg_change(cfg: dict[str, Any]) -> None:
        ui_state["mini_hud_auto"] = bool(cfg.get("mini_hud_aktif", True))

    config_manager.subscribe(_on_cfg_change)

    def shutdown() -> None:
        nonlocal shutdown_done
        with shutdown_lock:
            if shutdown_done:
                return
            shutdown_done = True
        ui_stop_event.set()
        eng = engine_ref[0]
        if eng is not None:
            eng.stop()

    def destroy_hud() -> None:
        hud = hud_win_ref[0]
        if hud is not None:
            hud_win_ref[0] = None
            try:
                hud.destroy()
            except Exception:
                pass

    def close_application() -> None:
        shutdown()
        destroy_hud()
        win = main_win_ref[0]
        if win is not None:
            main_win_ref[0] = None
            try:
                win.destroy()
            except Exception:
                pass

    def enter_mini_hud() -> None:
        ui_state["hud_pinned"] = True
        win = main_win_ref[0]
        hud = hud_win_ref[0]
        if win is not None:
            try:
                win.hide()
            except Exception:
                pass
        if hud is not None:
            _show_hud_no_activate(hud)
            ui_state["hud_visible"] = True

    def expand_main_window() -> None:
        ui_state["hud_pinned"] = False
        hud = hud_win_ref[0]
        win = main_win_ref[0]
        if hud is not None:
            _hide_hud_silent(hud)
            ui_state["hud_visible"] = False
        if win is not None:
            try:
                win.show()
                win.restore()
            except Exception:
                pass

    try:
        engine = SteeringEngine(
            config_manager=config_manager,
            on_emergency_exit=close_application,
        )
    except Exception as exc:
        print(
            f"Hata: Sanal Xbox 360 kontrolcüsü başlatılamadı: {exc}\n"
            "ViGEmBus sürücüsünün kurulu olduğundan emin olun.",
            file=sys.stderr,
        )
        sys.exit(1)

    engine_ref[0] = engine
    atexit.register(shutdown)

    def _handle_sigint(_sig: int, _frame: Any) -> None:
        close_application()

    try:
        signal.signal(signal.SIGINT, _handle_sigint)
    except Exception:
        pass

    api = JsApi(
        config_manager,
        engine,
        on_request_close=close_application,
        on_enter_mini_hud=enter_mini_hud,
        on_expand_main=expand_main_window,
    )

    main_window = webview.create_window(
        title="Forza Fare Direksiyon",
        url=str(UI_INDEX_PATH),
        js_api=api,
        width=1100,
        height=770,
        min_size=(880, 620),
        background_color="#090d14",
        confirm_close=False,
    )
    main_win_ref[0] = main_window

    hud_window = webview.create_window(
        title="Forza Mini HUD",
        url=str(UI_HUD_PATH),
        js_api=api,
        width=208,
        height=208,
        x=16,
        y=16,
        frameless=True,
        on_top=True,
        focus=False,
        resizable=False,
        easy_drag=False,
        hidden=True,
        background_color="#090d14",
        confirm_close=False,
    )
    hud_win_ref[0] = hud_window

    def _hud_visibility_worker() -> None:
        """
        Forza pencere odağına göre sol üst mini kare HUD'u odak çalmadan
        gösterir/gizler. WebView2 `evaluate_js` kullanmadığı için asla kilitlenmez.
        """
        last_topmost_refresh = 0.0
        while not ui_stop_event.is_set():
            t0 = time.perf_counter()
            hud = hud_win_ref[0]
            if hud is not None and hud_loaded.is_set():
                snap = engine.get_state_snapshot()
                should_show = ui_state["hud_pinned"] or (
                    ui_state["mini_hud_auto"] and bool(snap["forza_aktif"])
                )
                if should_show and not ui_state["hud_visible"]:
                    _show_hud_no_activate(hud)
                    ui_state["hud_visible"] = True
                    last_topmost_refresh = t0
                elif not should_show and ui_state["hud_visible"]:
                    _hide_hud_silent(hud)
                    ui_state["hud_visible"] = False
                elif should_show and (t0 - last_topmost_refresh) >= 1.2:
                    _keep_hud_topmost(hud)
                    last_topmost_refresh = t0

            ui_stop_event.wait(0.06)

    def on_hud_loaded(*_args: Any) -> None:
        hud_loaded.set()
        hud = hud_win_ref[0]
        if hud is not None:
            hwnd = _get_native_hwnd(hud)
            if hwnd and _user32 is not None:
                try:
                    ex = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                    _user32.SetWindowLongW(
                        hwnd, GWL_EXSTYLE, ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
                    )
                except Exception:
                    pass

    def on_main_closing(*_args: Any) -> None:
        shutdown()
        destroy_hud()

    main_window.events.closing += on_main_closing
    hud_window.events.loaded += on_hud_loaded

    engine.start()
    threading.Thread(
        target=_hud_visibility_worker, name="HudVisibilityWorker", daemon=True
    ).start()

    try:
        webview.start(http_server=True, debug=False)
    finally:
        shutdown()


if __name__ == "__main__":
    main()
