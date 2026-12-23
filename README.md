# Forza Hız Duyarlı Fare Direksiyon

Forza Horizon ve benzeri yarış oyunları için geliştirilmiş, **hız duyarlı (speed-sensitive) sanal Xbox 360 direksiyon** uygulaması. Fare hareketlerini 250 Hz frekansında işleyerek ViGEmBus üzerinden sanal kontrolcüye aktarır; yüksek hızlarda direksiyon hassasiyetini otomatik olarak yumuşatarak klavye/fare ile akıcı ve kontrollü sürüş sağlar.

## Özellikler

- **250 Hz Direksiyon Motoru (`engine.py`)**: Düşük gecikmeli fare yakalama ve sanal Xbox 360 gamepad (`vgamepad`) çıkışı.
- **Hız Duyarlı Dinamikler (`config.py`, `engine.py`)**: Araç hızına göre direksiyon açısını ve hassasiyetini otomatik ölçekleme, merkezleme ve ölü bölge (deadzone) yönetimi.
- **Modern Arayüz & Mini HUD (`ui/index.html`, `ui/hud.html`)**:
  - PyWebView tabanlı ana ayar paneli (`ui/index.html`, `ui/app.js`, `ui/style.css`).
  - Oyun aktifken ekranın sol üst köşesinde odak çalmadan (`WS_EX_NOACTIVATE`) yüzen mini telemetri HUD'u (`ui/hud.html`).
- **Tek Tıkla Başlatma (`baslat.bat`)**: Eksik Python bağımlılıklarını otomatik kontrol edip kurar ve uygulamayı başlatır.
- **Klasik Konsol Modu (`forza_fare_direksiyon.py`)**: Arayüzsüz / alternatif fare direksiyon betiği.

## Proje Yapısı

```text
forza_hiz_duyarli/
├── main.py                    # Ana uygulama ve PyWebView köprüsü
├── engine.py                  # 250 Hz sanal direksiyon motoru
├── config.py                  # Yapılandırma ve profil yöneticisi
├── forza_fare_direksiyon.py   # Alternatif/klasik fare direksiyon betiği
├── baslat.bat                 # Windows tek tıkla başlatıcı
└── ui/
    ├── index.html             # Ana ayar ve kontrol paneli
    ├── hud.html               # Sol üst mini telemetri HUD'u
    ├── app.js                 # Arayüz mantığı
    └── style.css              # Arayüz stilleri
```

## Gereksinimler ve Kurulum

1. **Python 3.10+** (kurulumda *Add Python to PATH* seçeneği işaretli olmalıdır).
2. **ViGEmBus Sürücüsü**: Sanal Xbox 360 kontrolcüsü için gereklidir. (`vgamepad` kurulumuyla birlikte gelir; sorun yaşarsanız [ViGEmBus Releases](https://github.com/nefarius/ViGEmBus/releases) üzerinden yükleyebilirsiniz.)
3. **Bağımlılıklar**:
   ```bash
   pip install vgamepad pynput pywebview
   ```
   *(Alternatif olarak `baslat.bat` dosyasını çalıştırdığınızda eksik paketler otomatik kurulur.)*

## Kullanım

1. `baslat.bat` dosyasına çift tıklayın veya terminalde çalıştırın:
   ```bash
   python main.py
   ```
2. Açılan ayar panelinden hassasiyet, hız duyarlılığı ve tuş atamalarını yapılandırın.
3. Oyuna geçin; sol üst köşedeki mini HUD direksiyon açısını ve aktif durumu canlı olarak gösterecektir.

## Sorumluluk Reddi

Bu yazılım yalnızca eğitim ve kişisel kullanım amaçlıdır. Çevrimiçi çok oyunculu oyunlarda üçüncü parti giriş araçlarının kullanımıyla ilgili sorumluluk tamamen kullanıcıya aittir.

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile lisanslanmıştır.
