"""
Forza için fareyle analog direksiyon (sanal Xbox 360 kontrolcüsü)

Kurulum (Windows):
    pip install vgamepad pynput
    (vgamepad kurulurken ViGEmBus sürücüsünü kurmanı isteyebilir, onayla)

Kullanım:
    python forza_fare_direksiyon.py

Kontroller:
    Fare sağa/sola ...... Sol stick X (analog direksiyon)
    Tekerlek ileri ...... Vites yükselt (RB)
    Tekerlek geri ....... Vites düşür (LB)
    Yan ön tuş (XButton2) Debriyaj (X)
    Yan arka tuş (XButton1) El freni (A)
    Orta tık ............ Direksiyonu sıfırla
    K ................... Aç / kapat
    Shift + Esc ......... Çıkış
    W / S ............... Klavyede kalır (gaz / fren), bu script dokunmaz

Güvenlik: Script sadece Forza penceresi aktifken fareyi ortaya kilitler.
Alt+Tab yapınca fare serbest kalır.
"""

import ctypes
import threading
import time
from ctypes import wintypes

import vgamepad as vg
from pynput import mouse

# ===================== AYARLAR =====================
HASSASIYET = 0.0020      # Fare pikseli başına direksiyon değişimi. Büyütürsen daha hızlı döner.
                         # 0.0020 = yaklaşık 500 px'de tam kilit.
EGRI = 1.35              # 1.0 = doğrusal. Büyütürsen ortada daha hassas, uçlarda daha hızlı.
OLU_BOLGE_TELAFI = 0.0   # Forza'da stick ölü bölgesini 0 yaparsan burası 0 kalsın.
                         # Oyunda ölü bölge kapatamazsan 0.05 gibi bir değer dene.

ORTAYA_DONUS = True      # Fare durunca direksiyon ortaya dönsün mü?
ORTAYA_DONUS_HIZI = 2.2  # Saniyede kaç birim ortaya dönsün (1.0 = tam kilitten merkeze 0.45 sn).
DURGUNLUK_SURESI = 0.06  # Fare bu kadar saniye kıpırdamazsa ortaya dönüş başlar.

PENCERE_ADI = "forza"    # Aktif pencere başlığında bu geçiyorsa çalışır (küçük harf).
VITES_BASMA_SURESI = 0.05
DONGU_BEKLEME = 0.004
# ===================================================

user32 = ctypes.windll.user32
winmm = ctypes.windll.winmm
winmm.timeBeginPeriod(1)  # Daha hassas zamanlayıcı

user32.GetAsyncKeyState.argtypes = [ctypes.c_int]

pad = vg.VX360Gamepad()
kilit = threading.Lock()

ekran_x = user32.GetSystemMetrics(0) // 2
ekran_y = user32.GetSystemMetrics(1) // 2


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


def imlec_konumu():
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def imleci_ortala():
    user32.SetCursorPos(ekran_x, ekran_y)


def aktif_pencere_forza_mi():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    uzunluk = user32.GetWindowTextLengthW(hwnd)
    tampon = ctypes.create_unicode_buffer(uzunluk + 1)
    user32.GetWindowTextW(hwnd, tampon, uzunluk + 1)
    return PENCERE_ADI in tampon.value.lower()


def tus_basili(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def stick_yaz(deger):
    with kilit:
        pad.left_joystick_float(x_value_float=deger, y_value_float=0.0)
        pad.update()


def dugme_bas(dugme):
    with kilit:
        pad.press_button(button=dugme)
        pad.update()


def dugme_birak(dugme):
    with kilit:
        pad.release_button(button=dugme)
        pad.update()


def dugme_dokun(dugme):
    dugme_bas(dugme)
    threading.Timer(VITES_BASMA_SURESI, dugme_birak, args=(dugme,)).start()


# ---------- Fare olayları (tekerlek ve yan tuşlar) ----------
durum = {"aktif": True, "sifirla": False}


def tekerlek(x, y, dx, dy):
    if not (durum["aktif"] and aktif_pencere_forza_mi()):
        return
    if dy > 0:
        dugme_dokun(vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER)   # Vites yükselt
    elif dy < 0:
        dugme_dokun(vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER)    # Vites düşür


def tikla(x, y, tus, basildi):
    if not (durum["aktif"] and aktif_pencere_forza_mi()):
        return
    if tus == mouse.Button.x2:                                    # Debriyaj
        (dugme_bas if basildi else dugme_birak)(vg.XUSB_BUTTON.XUSB_GAMEPAD_X)
    elif tus == mouse.Button.x1:                                  # El freni
        (dugme_bas if basildi else dugme_birak)(vg.XUSB_BUTTON.XUSB_GAMEPAD_A)
    elif tus == mouse.Button.middle and basildi:                  # Direksiyonu sıfırla
        durum["sifirla"] = True


dinleyici = mouse.Listener(on_scroll=tekerlek, on_click=tikla)
dinleyici.start()


def hepsini_birak():
    with kilit:
        pad.reset()
        pad.update()


def sinyal(f, g):
    return 1.0 if f > 0 else (-1.0 if f < 0 else 0.0)


def main():
    direksiyon = 0.0          # -1.0 ... +1.0 (fiziksel direksiyon açısı)
    son_hareket = time.perf_counter()
    onceki = time.perf_counter()
    k_onceki = False
    pencere_onceki = False

    print("Çalışıyor. K = aç/kapat, Shift+Esc = çıkış.")
    print("Forza penceresi aktif olunca fare ortaya kilitlenir.")

    try:
        while True:
            simdi = time.perf_counter()
            dt = simdi - onceki
            onceki = simdi

            # Çıkış
            if tus_basili(0x10) and tus_basili(0x1B):
                break

            forza_aktif = aktif_pencere_forza_mi()

            # K ile aç/kapat (yalnızca oyun açıkken, tuş oyuna da gider)
            k_simdi = tus_basili(0x4B)
            if k_simdi and not k_onceki and forza_aktif:
                durum["aktif"] = not durum["aktif"]
                direksiyon = 0.0
                if not durum["aktif"]:
                    hepsini_birak()
                else:
                    imleci_ortala()
            k_onceki = k_simdi

            calisiyor = durum["aktif"] and forza_aktif

            if not calisiyor:
                if pencere_onceki:
                    hepsini_birak()
                    direksiyon = 0.0
                pencere_onceki = False
                time.sleep(0.02)
                continue

            if not pencere_onceki:
                imleci_ortala()
                direksiyon = 0.0
                pencere_onceki = True
                son_hareket = simdi
                time.sleep(DONGU_BEKLEME)
                continue

            # Göreceli fare hareketi
            x, _ = imlec_konumu()
            dx = x - ekran_x
            if dx != 0:
                imleci_ortala()
                direksiyon += dx * HASSASIYET
                son_hareket = simdi

            # Orta tık ile sıfırlama
            if durum["sifirla"]:
                durum["sifirla"] = False
                direksiyon = 0.0

            # Fare durunca ortaya dönüş
            if ORTAYA_DONUS and (simdi - son_hareket) > DURGUNLUK_SURESI and direksiyon != 0.0:
                adim = ORTAYA_DONUS_HIZI * dt
                if abs(direksiyon) <= adim:
                    direksiyon = 0.0
                else:
                    direksiyon -= adim if direksiyon > 0 else -adim

            direksiyon = max(-1.0, min(1.0, direksiyon))

            # Hız eğrisi + isteğe bağlı ölü bölge telafisi
            cikis = abs(direksiyon) ** EGRI
            if cikis > 0:
                cikis = OLU_BOLGE_TELAFI + (1.0 - OLU_BOLGE_TELAFI) * cikis
            cikis = cikis if direksiyon >= 0 else -cikis

            stick_yaz(cikis)
            time.sleep(DONGU_BEKLEME)
    finally:
        hepsini_birak()
        dinleyici.stop()
        winmm.timeEndPeriod(1)
        print("Kapandı.")


if __name__ == "__main__":
    main()
