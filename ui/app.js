/* ================================================================
   Forza Fare Direksiyon — PyWebView İstemci Mantığı
   - ~30 Hz canlı durum çekme (`durum_al()`, evaluate_js kilitlenmesi yok)
   - Anında yanıt veren `yakala_tus()` tuş atama + tek tık çakışma takası
   - Her özellik ve her tuş işlemi için bağımsız Aç/Kapat anahtarı
   ================================================================ */

(() => {
  "use strict";

  const DEFAULT_GEARS = [1.0, 0.9, 0.8, 0.7, 0.6, 0.52, 0.48, 0.45];

  const appState = {
    payload: null,
    configVersion: 0,
    activeGear: 1,
    activeProfile: "",
    motorAktif: true,
    steerRaw: 0,
    steerOut: 0,
    capturingAction: null,
    conflictPair: null,   // { from: actionId, other: conflictActionId }
    reloadingPayload: false,
    pollStarted: false,
  };

  const $ = (id) => document.getElementById(id);

  const el = {
    btnMotorToggle: $("btn-motor-toggle"),
    lblMotorDurum: $("lbl-motor-durum"),
    pillForza: $("pill-forza"),
    lblForzaDurum: $("lbl-forza-durum"),
    lblAktifProfil: $("lbl-aktif-profil"),
    pillHassas: $("pill-hassas"),
    btnMiniHud: $("btn-mini-hud"),
    btnVarsayilan: $("btn-varsayilan"),

    lblEtkinHassasiyet: $("lbl-etkin-hassasiyet"),
    lblDireksiyonCikis: $("lbl-direksiyon-cikis"),
    lblDireksiyonHam: $("lbl-direksiyon-ham"),
    btnDireksiyonOrtala: $("btn-direksiyon-ortala"),
    steerCenterZone: $("steer-center-zone"),
    steerFill: $("steer-fill"),
    steerRawMarker: $("steer-raw-marker"),

    lblGaz: $("lbl-gaz"),
    barGaz: $("bar-gaz"),
    markerMaksGaz: $("marker-maks-gaz"),
    lblFren: $("lbl-fren"),
    barFren: $("bar-fren"),

    lblVites: $("lbl-vites"),
    lblVitesCarpani: $("lbl-vites-carpani"),
    btnVitesSifirla: $("btn-vites-sifirla"),

    selectProfil: $("select-profil"),
    btnProfilYeni: $("btn-profil-yeni"),
    btnProfilAdlandir: $("btn-profil-adlandir"),
    btnProfilSil: $("btn-profil-sil"),

    cardDireksiyon: $("card-direksiyon"),
    cardPedallar: $("card-pedallar"),
    cardVites: $("card-vites"),

    chkSesliUyari: $("chk-sesli_uyari"),
    chkMiniHudAktif: $("chk-mini_hud_aktif"),
    inpPencereAdi: $("inp-pencere-adi"),
    btnPencereKaydet: $("btn-pencere-kaydet"),
    lblPencereBasligi: $("lbl-pencere-basligi"),

    curveZoneRect: $("curve-zone-rect"),
    curvePath: $("curve-path"),
    curveDot: $("curve-dot"),

    gearChart: $("gear-chart"),
    gearSliders: $("gear-sliders"),
    btnVitesPresetKademeli: $("btn-vites-preset-kademeli"),
    btnVitesPresetDuz: $("btn-vites-preset-duz"),

    btnOzelTusEkle: $("btn-ozel-tus-ekle"),
    bindingBanner: $("binding-banner"),
    bindingBannerText: $("binding-banner-text"),
    btnSwapConflict: $("btn-swap-conflict"),
    btnCancelCapture: $("btn-cancel-capture"),
    bindingsList: $("bindings-list"),

    btnProfilVarsayilan: $("btn-profil-varsayilan"),
    btnTumuVarsayilan: $("btn-tumu-varsayilan"),

    modalBackdrop: $("modal-backdrop"),
    modalTitle: $("modal-title"),
    modalMessage: $("modal-message"),
    modalInput: $("modal-input"),
    modalExtra: $("modal-extra"),
    modalCancel: $("modal-cancel"),
    modalConfirm: $("modal-confirm"),
    toastContainer: $("toast-container"),
  };

  // ==================== YARDIMCILAR ====================

  function api() {
    return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
  }

  function showToast(message, isError = false) {
    if (!message) return;
    const node = document.createElement("div");
    node.className = "toast" + (isError ? " is-error" : "");
    node.textContent = message;
    el.toastContainer.appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transition = "opacity 0.2s";
      setTimeout(() => node.remove(), 220);
    }, isError ? 4200 : 2400);
  }

  function updateRangeVisual(input) {
    const min = parseFloat(input.min);
    const max = parseFloat(input.max);
    const val = parseFloat(input.value);
    const pct = max > min ? Math.max(0, Math.min(100, ((val - min) / (max - min)) * 100)) : 0;
    input.style.background = `linear-gradient(90deg, var(--accent) 0%, var(--accent) ${pct}%, rgba(148,163,184,0.18) ${pct}%)`;
  }

  function formatFixed(val, decimals) {
    const n = Number(val);
    if (Number.isNaN(n)) return "0";
    return n.toFixed(decimals);
  }

  function computeSteeringOutput(rawAngle, z, g, egri, deadzone) {
    const u = Math.min(1.0, Math.abs(rawAngle));
    if (u <= 1e-9) return 0.0;
    const zone = Math.max(0.0, Math.min(0.5, z));
    const gain = Math.max(0.0, Math.min(1.0, g));
    let y;
    if (zone > 1e-6 && gain < 0.9999) {
      if (u <= zone) {
        y = gain * u;
      } else {
        const t = (u - zone) / (1.0 - zone);
        y = gain * zone + gain * (1.0 - zone) * t + (1.0 - gain) * (t * t);
      }
    } else {
      y = u;
    }
    if (y > 0) y = Math.pow(y, egri);
    if (y > 0 && deadzone > 0) y = deadzone + (1.0 - deadzone) * y;
    y = Math.max(0.0, Math.min(1.0, y));
    return rawAngle >= 0 ? y : -y;
  }

  function getActiveProfileData() {
    if (!appState.payload) return null;
    const cfg = appState.payload.config;
    return cfg.profiller[cfg.aktif_profil] || null;
  }

  // ==================== MODAL DİYALOG ====================

  let modalResolve = null;

  function openModal({
    title,
    message,
    showInput = false,
    defaultValue = "",
    placeholder = "",
    extraHtml = "",
    confirmText = "Onayla",
    danger = false,
  }) {
    el.modalTitle.textContent = title;
    el.modalMessage.textContent = message;
    el.modalConfirm.textContent = confirmText;
    el.modalConfirm.className = danger ? "btn btn-danger-ghost btn-sm" : "btn btn-accent btn-sm";

    if (showInput) {
      el.modalInput.classList.remove("is-hidden");
      el.modalInput.value = defaultValue;
      el.modalInput.placeholder = placeholder;
    } else {
      el.modalInput.classList.add("is-hidden");
      el.modalInput.value = "";
    }

    if (extraHtml) {
      el.modalExtra.innerHTML = extraHtml;
      el.modalExtra.classList.remove("is-hidden");
    } else {
      el.modalExtra.innerHTML = "";
      el.modalExtra.classList.add("is-hidden");
    }

    el.modalBackdrop.classList.remove("is-hidden");
    if (showInput) {
      setTimeout(() => {
        el.modalInput.focus();
        el.modalInput.select();
      }, 20);
    }

    return new Promise((resolve) => {
      modalResolve = resolve;
    });
  }

  function closeModal(result) {
    el.modalBackdrop.classList.add("is-hidden");
    if (modalResolve) {
      const fn = modalResolve;
      modalResolve = null;
      fn(result);
    }
  }

  el.modalCancel.addEventListener("click", () => closeModal(null));
  el.modalConfirm.addEventListener("click", () => {
    const val = el.modalInput.classList.contains("is-hidden") ? true : el.modalInput.value.trim();
    closeModal(val);
  });
  el.modalBackdrop.addEventListener("click", (e) => {
    if (e.target === el.modalBackdrop) closeModal(null);
  });
  el.modalInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") el.modalConfirm.click();
    if (e.key === "Escape") closeModal(null);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !el.modalBackdrop.classList.contains("is-hidden")) {
      closeModal(null);
    }
  });

  // ==================== TEPKİ EĞRİSİ VE TELEMETRİ ====================

  function drawResponseCurve() {
    const prof = getActiveProfileData();
    if (!prof) return;

    const x0 = 20;
    const x1 = 246;
    const y0 = 100;
    const y1 = 10;
    const w = x1 - x0;
    const h = y0 - y1;

    const merkezAktif = Boolean(prof.merkez_yumusatma_aktif ?? true);
    const z = merkezAktif ? Number(prof.merkez_bolgesi || 0) : 0;
    const g = merkezAktif ? Number(prof.merkez_kazanci ?? 1) : 1;
    const egri = Number(prof.egri || 1);
    const dead = Number(prof.olu_bolge_telafi || 0);

    el.curveZoneRect.setAttribute("width", (z * w).toFixed(1));
    el.steerCenterZone.style.width = `${(z * 100).toFixed(1)}%`;
    el.markerMaksGaz.style.left = `${(Number(prof.maks_gaz ?? 1) * 100).toFixed(1)}%`;

    const steps = 48;
    let d = "";
    for (let i = 0; i <= steps; i++) {
      const u = i / steps;
      const y = computeSteeringOutput(u, z, g, egri, dead);
      const px = x0 + u * w;
      const py = y0 - y * h;
      d += (i === 0 ? "M" : "L") + px.toFixed(1) + " " + py.toFixed(1) + " ";
    }
    el.curvePath.setAttribute("d", d.trim());
    updateCurveLiveDot();
  }

  function updateCurveLiveDot() {
    const x0 = 20;
    const w = 226;
    const y0 = 100;
    const h = 90;
    const u = Math.min(1.0, Math.abs(appState.steerRaw));
    const y = Math.min(1.0, Math.abs(appState.steerOut));
    el.curveDot.setAttribute("cx", (x0 + u * w).toFixed(1));
    el.curveDot.setAttribute("cy", (y0 - y * h).toFixed(1));
  }

  function applyState(st) {
    if (!st) return;

    appState.motorAktif = Boolean(st.aktif);
    appState.steerRaw = Number(st.direksiyon_ham || 0);
    appState.steerOut = Number(st.direksiyon_cikis || 0);

    el.btnMotorToggle.classList.toggle("is-on", appState.motorAktif);
    el.btnMotorToggle.classList.toggle("is-off", !appState.motorAktif);
    el.lblMotorDurum.textContent = appState.motorAktif ? "Açık" : "Kapalı";

    el.pillForza.classList.toggle("is-active", Boolean(st.forza_aktif));
    el.lblForzaDurum.textContent = st.forza_aktif ? "Forza Aktif" : "Forza Bekleniyor";

    el.lblAktifProfil.textContent = st.aktif_profil || "-";
    el.pillHassas.classList.toggle("is-active", Boolean(st.hassas_mod_aktif));

    if (st.pencere_basligi) {
      el.lblPencereBasligi.textContent = st.pencere_basligi;
    }

    const outPct = Math.max(-1, Math.min(1, appState.steerOut));
    const rawPct = Math.max(-1, Math.min(1, appState.steerRaw));
    if (outPct >= 0) {
      el.steerFill.style.left = "50%";
      el.steerFill.style.width = `${(outPct * 50).toFixed(2)}%`;
    } else {
      const wPct = Math.abs(outPct) * 50;
      el.steerFill.style.left = `${(50 - wPct).toFixed(2)}%`;
      el.steerFill.style.width = `${wPct.toFixed(2)}%`;
    }
    el.steerRawMarker.style.left = `${(50 + rawPct * 50).toFixed(2)}%`;

    const signOut = outPct > 0.0005 ? "+" : "";
    const signRaw = rawPct > 0.0005 ? "+" : "";
    el.lblDireksiyonCikis.textContent = `${signOut}${(outPct * 100).toFixed(1)}%`;
    el.lblDireksiyonHam.textContent = `${signRaw}${(rawPct * 100).toFixed(1)}%`;

    const hizCarpan = Number(st.hiz_carpani || 1.0);
    let modEtiket;
    if (!st.direksiyon_aktif) modEtiket = "Direksiyon Kapalı";
    else if (st.sol_tik_modu) modEtiket = st.sol_tik_basili ? "Sol Tık Aktif" : "Sol Tık Bekliyor";
    else modEtiket = "Sürekli Fare";
    el.lblEtkinHassasiyet.textContent = `${modEtiket} · Hız ${hizCarpan.toFixed(1)}× · Hassasiyet ${Number(st.etkin_hassasiyet || 0).toFixed(4)}`;

    const gazPct = Math.max(0, Math.min(100, Number(st.gaz || 0) * 100));
    const frenPct = Math.max(0, Math.min(100, Number(st.fren || 0) * 100));
    el.barGaz.style.width = `${gazPct.toFixed(1)}%`;
    el.lblGaz.textContent = `${Math.round(gazPct)}%`;
    el.barFren.style.width = `${frenPct.toFixed(1)}%`;
    el.lblFren.textContent = `${Math.round(frenPct)}%`;

    const newGear = Number(st.vites || 1);
    el.lblVites.textContent = String(newGear);
    el.lblVitesCarpani.textContent = `×${Number(st.vites_carpani || 1).toFixed(2)}`;
    if (newGear !== appState.activeGear) {
      appState.activeGear = newGear;
      highlightActiveGear(newGear);
    }

    updateCurveLiveDot();

    // Oyun içi kısayol (F6/F7/F8) veya Mini HUD ayar değiştirdiyse UI'ı senkronize et
    if (
      st.config_version &&
      st.config_version !== appState.configVersion &&
      !appState.reloadingPayload &&
      !appState.capturingAction
    ) {
      reloadPayloadFromPython();
    }
  }

  window.guncelleDurum = applyState;

  // ~30 Hz güvenli telemetri çekme döngüsü
  function startPolling() {
    if (appState.pollStarted) return;
    appState.pollStarted = true;
    let inFlight = false;

    async function tick() {
      const a = api();
      if (a && !inFlight && !document.hidden) {
        inFlight = true;
        try {
          const st = await a.durum_al();
          if (st) applyState(st);
        } catch (_e) {
          // Pencere geçişinde sessizce devam et
        } finally {
          inFlight = false;
        }
      }
      setTimeout(tick, 33);
    }

    tick();
  }

  // ==================== VERİ YÜKLEME VE RENDER ====================

  async function reloadPayloadFromPython() {
    const a = api();
    if (!a || appState.reloadingPayload) return;
    appState.reloadingPayload = true;
    try {
      const data = await a.baslangic_verisi();
      applyPayload(data);
    } finally {
      appState.reloadingPayload = false;
    }
  }

  function applyPayload(payload) {
    if (!payload || !payload.config) return;
    appState.payload = payload;
    appState.configVersion = payload.config_version || appState.configVersion;

    const cfg = payload.config;
    appState.activeProfile = cfg.aktif_profil;

    renderProfileSelect(cfg);
    renderProfileControls(cfg.profiller[cfg.aktif_profil]);
    renderGearChartAndSliders(cfg.profiller[cfg.aktif_profil].vites_carpanlari);
    renderBindings(payload);
    renderGlobalSettings(cfg);
    drawResponseCurve();

    if (payload.durum) {
      applyState(payload.durum);
    }
  }

  function renderProfileSelect(cfg) {
    const names = Object.keys(cfg.profiller);
    el.selectProfil.innerHTML = "";
    for (const name of names) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      if (name === cfg.aktif_profil) opt.selected = true;
      el.selectProfil.appendChild(opt);
    }
    el.btnProfilSil.disabled = names.length <= 1;
    el.lblAktifProfil.textContent = cfg.aktif_profil;
  }

  function updateSectionDimming(profile) {
    if (!profile) return;
    el.cardDireksiyon.classList.toggle("is-section-off", !Boolean(profile.direksiyon_aktif ?? true));
    el.cardPedallar.classList.toggle("is-section-off", !Boolean(profile.analog_pedal_aktif ?? true));
    el.cardVites.classList.toggle("is-section-off", !Boolean(profile.vites_hassasiyeti_aktif ?? true));
  }

  function renderProfileControls(profile) {
    if (!profile) return;
    const activeEl = document.activeElement;

    document.querySelectorAll(".slider-row[data-param]").forEach((row) => {
      const key = row.dataset.param;
      const decimals = Number(row.dataset.decimals || 2);
      const val = profile[key];
      if (val === undefined) return;

      const rng = row.querySelector('input[type="range"]');
      const num = row.querySelector('input[type="number"]');
      if (rng && activeEl !== rng) {
        rng.value = String(val);
        updateRangeVisual(rng);
      }
      if (num && activeEl !== num) {
        num.value = formatFixed(val, decimals);
      }
    });

    document.querySelectorAll("input[data-bool-param]").forEach((chk) => {
      const key = chk.dataset.boolParam;
      chk.checked = Boolean(profile[key] ?? true);
    });

    updateSectionDimming(profile);
  }

  function renderGlobalSettings(cfg) {
    const activeEl = document.activeElement;
    if (activeEl !== el.inpPencereAdi) {
      el.inpPencereAdi.value = cfg.pencere_adi || "forza";
    }
    el.chkSesliUyari.checked = Boolean(cfg.sesli_uyari);
    el.chkMiniHudAktif.checked = Boolean(cfg.mini_hud_aktif ?? true);

    document.querySelectorAll(".slider-row[data-global]").forEach((row) => {
      const key = row.dataset.global;
      const decimals = Number(row.dataset.decimals || 2);
      const val = cfg[key];
      if (val === undefined) return;

      const rng = row.querySelector('input[type="range"]');
      const num = row.querySelector('input[type="number"]');
      if (rng && activeEl !== rng) {
        rng.value = String(val);
        updateRangeVisual(rng);
      }
      if (num && activeEl !== num) {
        num.value = formatFixed(val, decimals);
      }
    });
  }

  // ==================== VİTES ÇUBUK GRAFİĞİ & KAYDIRICILAR ====================

  function buildGearUiOnce() {
    if (el.gearChart.children.length === 8) return;
    el.gearChart.innerHTML = "";
    el.gearSliders.innerHTML = "";

    for (let i = 0; i < 8; i++) {
      const gearNum = i + 1;

      const col = document.createElement("div");
      col.className = "gear-col" + (gearNum === appState.activeGear ? " is-current" : "");
      col.dataset.gear = String(gearNum);
      col.innerHTML = `
        <span class="gear-bar-val" id="gear-val-${gearNum}">1.00×</span>
        <div class="gear-bar-shell">
          <div class="gear-bar-fill" id="gear-bar-${gearNum}"></div>
        </div>
        <span class="gear-bar-label">${gearNum}. Vites</span>
      `;
      el.gearChart.appendChild(col);

      const card = document.createElement("div");
      card.className = "gear-slider-card" + (gearNum === appState.activeGear ? " is-current" : "");
      card.dataset.gear = String(gearNum);
      card.innerHTML = `
        <div class="gear-slider-top">
          <label for="gear-rng-${gearNum}">${gearNum}. Vites</label>
          <input id="gear-num-${gearNum}" type="number" min="0.10" max="1.50" step="0.02" value="1.00" />
        </div>
        <input id="gear-rng-${gearNum}" type="range" min="0.10" max="1.50" step="0.02" value="1.00" />
      `;
      el.gearSliders.appendChild(card);

      const rng = card.querySelector(`#gear-rng-${gearNum}`);
      const num = card.querySelector(`#gear-num-${gearNum}`);

      rng.addEventListener("input", () => {
        const v = Math.max(0.1, Math.min(1.5, parseFloat(rng.value) || 1.0));
        num.value = v.toFixed(2);
        updateRangeVisual(rng);
        updateGearMultiplierAt(i, v);
      });

      num.addEventListener("change", () => {
        const v = Math.max(0.1, Math.min(1.5, parseFloat(num.value) || 1.0));
        num.value = v.toFixed(2);
        rng.value = v.toFixed(2);
        updateRangeVisual(rng);
        updateGearMultiplierAt(i, v);
      });
    }
  }

  function renderGearChartAndSliders(multipliers) {
    buildGearUiOnce();
    const list = Array.isArray(multipliers) && multipliers.length === 8 ? multipliers : DEFAULT_GEARS;
    const activeEl = document.activeElement;

    for (let i = 0; i < 8; i++) {
      const gearNum = i + 1;
      const v = Number(list[i] ?? 1.0);
      const pct = Math.max(6, Math.min(100, (v / 1.5) * 100));

      const bar = $(`gear-bar-${gearNum}`);
      const lbl = $(`gear-val-${gearNum}`);
      const rng = $(`gear-rng-${gearNum}`);
      const num = $(`gear-num-${gearNum}`);

      if (bar) bar.style.height = `${pct.toFixed(1)}%`;
      if (lbl) lbl.textContent = `${v.toFixed(2)}×`;
      if (rng && activeEl !== rng) {
        rng.value = v.toFixed(2);
        updateRangeVisual(rng);
      }
      if (num && activeEl !== num) {
        num.value = v.toFixed(2);
      }
    }
    highlightActiveGear(appState.activeGear);
  }

  function highlightActiveGear(gearNum) {
    document.querySelectorAll(".gear-col, .gear-slider-card").forEach((node) => {
      node.classList.toggle("is-current", Number(node.dataset.gear) === gearNum);
    });
  }

  async function updateGearMultiplierAt(index, value) {
    const prof = getActiveProfileData();
    if (!prof) return;
    const next = [...prof.vites_carpanlari];
    next[index] = Number(value.toFixed(3));
    prof.vites_carpanlari = next;

    const gearNum = index + 1;
    const bar = $(`gear-bar-${gearNum}`);
    const lbl = $(`gear-val-${gearNum}`);
    if (bar) bar.style.height = `${Math.max(6, Math.min(100, (value / 1.5) * 100)).toFixed(1)}%`;
    if (lbl) lbl.textContent = `${value.toFixed(2)}×`;

    const a = api();
    if (!a) return;
    const res = await a.profil_parametre_guncelle({ vites_carpanlari: next });
    if (res && res.config_version) appState.configVersion = res.config_version;
  }

  // ==================== ESNEK TUŞ & KUMANDA ATAMALARI ====================

  function showBindingBanner(text, { isError = false, showCancel = false, conflictPair = null } = {}) {
    el.bindingBannerText.textContent = text;
    el.bindingBanner.classList.remove("is-hidden");
    el.bindingBanner.classList.toggle("is-error", isError);
    el.btnCancelCapture.classList.toggle("is-hidden", !showCancel);
    appState.conflictPair = conflictPair;
    el.btnSwapConflict.classList.toggle("is-hidden", !conflictPair);
  }

  function hideBindingBanner() {
    el.bindingBanner.classList.add("is-hidden");
    el.bindingBanner.classList.remove("is-error");
    appState.conflictPair = null;
    el.btnSwapConflict.classList.add("is-hidden");
  }

  function refreshListeningButtons() {
    document.querySelectorAll(".keybind-btn").forEach((btn) => {
      const isThis = btn.dataset.action === appState.capturingAction;
      btn.classList.toggle("is-listening", isThis);
      btn.textContent = isThis ? "Tuşa / fareye basın..." : btn.dataset.label;
    });
  }

  function buildBindingRow({
    id,
    label,
    description,
    inputCode,
    keyLabel,
    enabled,
    hasGamepad,
    gamepadButton,
    padOptions,
    editableLabel,
    isCustom = false,
    customMode = "basili_tut",
  }) {
    const row = document.createElement("div");
    row.className = "binding-row" + (enabled ? "" : " is-disabled");

    // 1. Satır Aç/Kapat anahtarı
    const toggleWrap = document.createElement("label");
    toggleWrap.className = "switch";
    toggleWrap.title = enabled ? "Bu işlemi kapat" : "Bu işlemi aç";
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.checked = enabled;
    chk.addEventListener("change", async () => {
      const a = api();
      if (!a) return;
      const res = await a.islem_aktif_ayarla(id, chk.checked);
      if (res && res.payload) applyPayload(res.payload);
      if (res && res.message) showToast(res.message);
    });
    const track = document.createElement("span");
    track.className = "switch-track";
    toggleWrap.appendChild(chk);
    toggleWrap.appendChild(track);

    // 2. Ad + açıklama (düzenlenebilir ad)
    const info = document.createElement("div");
    info.className = "binding-info";
    const nameRow = document.createElement("div");
    nameRow.className = "binding-name-row";
    const strong = document.createElement("strong");
    strong.textContent = label;
    nameRow.appendChild(strong);

    if (editableLabel || isCustom) {
      const renameBtn = document.createElement("button");
      renameBtn.type = "button";
      renameBtn.className = "binding-rename-btn";
      renameBtn.textContent = "Adı değiştir";
      renameBtn.addEventListener("click", async () => {
        const nextName = await openModal({
          title: "İşlem Adını Değiştir",
          message: `'${label}' için yeni bir ad girin:`,
          showInput: true,
          defaultValue: label,
          confirmText: "Kaydet",
        });
        if (!nextName || nextName === label) return;
        const a = api();
        if (!a) return;
        const res = await a.islem_adi_ayarla(id, nextName);
        if (res && res.payload) applyPayload(res.payload);
        showToast(res.message, !res.ok);
      });
      nameRow.appendChild(renameBtn);
    }

    const descSpan = document.createElement("span");
    descSpan.textContent = description;
    info.appendChild(nameRow);
    info.appendChild(descSpan);

    // 3. Klavye / Fare tuş atama kutusu
    const keyCtrl = document.createElement("div");
    keyCtrl.className = "keybind-control";

    const isListening = appState.capturingAction === id;
    const keyBtn = document.createElement("button");
    keyBtn.type = "button";
    keyBtn.className =
      "keybind-btn" +
      (!inputCode ? " is-unassigned" : "") +
      (isListening ? " is-listening" : "");
    keyBtn.dataset.action = id;
    keyBtn.dataset.label = keyLabel;
    keyBtn.textContent = isListening ? "Tuşa / fareye basın..." : keyLabel;
    keyBtn.title = "Tıklayıp yeni klavye tuşu, fare düğmesi veya tekerleğe basın";
    keyBtn.addEventListener("click", () => startCapture(id, label));

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "btn btn-danger-ghost btn-xs keybind-clear";
    clearBtn.textContent = "×";
    clearBtn.title = "Tuş atamasını kaldır";
    clearBtn.disabled = !inputCode;
    clearBtn.addEventListener("click", async () => {
      const a = api();
      if (!a) return;
      const res = await a.tus_temizle(id);
      if (res && res.payload) applyPayload(res.payload);
      showToast(`${label} tuşu temizlendi.`);
    });

    keyCtrl.appendChild(keyBtn);
    keyCtrl.appendChild(clearBtn);

    // 4. Sanal Xbox 360 çıktısı + Test (+ özel tuşlar için mod ve sil)
    const padCol = document.createElement("div");
    padCol.className = "pad-col";

    if (hasGamepad) {
      const sel = document.createElement("select");
      sel.className = "select-input";
      sel.title = "Sanal Xbox 360 düğmesi veya tetiği";
      for (const optDef of padOptions) {
        const opt = document.createElement("option");
        opt.value = optDef.id;
        opt.textContent = optDef.label;
        if (optDef.id === gamepadButton) opt.selected = true;
        sel.appendChild(opt);
      }
      sel.addEventListener("change", async () => {
        const a = api();
        if (!a) return;
        const res = await a.kumanda_dugmesi_ata(id, sel.value);
        if (res && res.payload) applyPayload(res.payload);
        showToast(res.message, !res.ok);
      });
      padCol.appendChild(sel);

      if (isCustom) {
        const modeSel = document.createElement("select");
        modeSel.className = "select-input pad-mode-select";
        modeSel.title = "Basma davranışı";
        modeSel.innerHTML = `
          <option value="basili_tut"${customMode === "basili_tut" ? " selected" : ""}>Basılı Tut</option>
          <option value="tek_basis"${customMode === "tek_basis" ? " selected" : ""}>Tek Basış</option>
        `;
        modeSel.addEventListener("change", async () => {
          const a = api();
          if (!a) return;
          const res = await a.ozel_tus_mod_ayarla(id, modeSel.value);
          if (res && res.payload) applyPayload(res.payload);
        });
        padCol.appendChild(modeSel);
      }

      const testBtn = document.createElement("button");
      testBtn.type = "button";
      testBtn.className = "btn btn-ghost btn-xs";
      testBtn.textContent = "Test";
      testBtn.title = "Bu sanal Xbox düğmesine kısa sinyal gönder";
      testBtn.addEventListener("click", async () => {
        const a = api();
        if (!a) return;
        const res = await a.kumanda_test_et(sel.value);
        showToast(res.message, !res.ok);
      });
      padCol.appendChild(testBtn);

      if (isCustom) {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-danger-ghost btn-xs";
        delBtn.textContent = "Sil";
        delBtn.addEventListener("click", async () => {
          const a = api();
          if (!a) return;
          const res = await a.ozel_tus_sil(id);
          if (res && res.payload) applyPayload(res.payload);
          showToast(res.message);
        });
        padCol.appendChild(delBtn);
      }
    } else {
      const none = document.createElement("span");
      none.className = "pad-none";
      none.textContent = "Uygulama Kısayolu";
      padCol.appendChild(none);
    }

    row.appendChild(toggleWrap);
    row.appendChild(info);
    row.appendChild(keyCtrl);
    row.appendChild(padCol);
    return row;
  }

  function renderBindings(payload) {
    const cfg = payload.config;
    const labels = payload.tus_etiketleri || {};
    const actions = payload.islemler || [];
    const padOptions = payload.kumanda_dugmeleri || [];
    const enabledMap = cfg.islem_aktif || {};
    const customList = cfg.ozel_tuslar || [];

    el.bindingsList.innerHTML = "";

    // Bölüm 1: Sürüş Tuşları (Gaz, Fren, Vites, Debriyaj, El Freni)
    const h1 = document.createElement("div");
    h1.className = "binding-group-title";
    h1.textContent = "Sürüş Tuşları (Sanal Xbox 360 Çıktısı Seçilebilir)";
    el.bindingsList.appendChild(h1);

    for (const act of actions.filter((a) => a.category === "surus")) {
      el.bindingsList.appendChild(
        buildBindingRow({
          id: act.id,
          label: act.label,
          description: act.description,
          inputCode: cfg.tus_atamalari[act.id],
          keyLabel: labels[act.id] || "Atanmamış",
          enabled: Boolean(enabledMap[act.id] ?? true),
          hasGamepad: Boolean(act.has_gamepad_button),
          gamepadButton: cfg.kumanda_atamalari[act.id] || "A",
          padOptions,
          editableLabel: Boolean(act.editable_label),
        })
      );
    }

    // Bölüm 2: Kullanıcının Eklediği Özel Tuşlar
    if (customList.length) {
      const hCustom = document.createElement("div");
      hCustom.className = "binding-group-title";
      hCustom.textContent = "Özel Eklenen Tuşlar";
      el.bindingsList.appendChild(hCustom);

      for (const item of customList) {
        el.bindingsList.appendChild(
          buildBindingRow({
            id: item.id,
            label: item.label,
            description: "Kullanıcı tanımlı sanal kumanda tuşu",
            inputCode: item.input_code,
            keyLabel: labels[item.id] || "Atanmamış",
            enabled: Boolean(item.aktif ?? true),
            hasGamepad: true,
            gamepadButton: item.gamepad_button || "Y",
            padOptions,
            editableLabel: true,
            isCustom: true,
            customMode: item.mode || "basili_tut",
          })
        );
      }
    }

    // Bölüm 3: Uygulama Kısayolları
    const h2 = document.createElement("div");
    h2.className = "binding-group-title";
    h2.textContent = "Uygulama & Profil Kısayolları";
    el.bindingsList.appendChild(h2);

    for (const act of actions.filter((a) => a.category === "kontrol")) {
      el.bindingsList.appendChild(
        buildBindingRow({
          id: act.id,
          label: act.label,
          description: act.description,
          inputCode: cfg.tus_atamalari[act.id],
          keyLabel: labels[act.id] || "Atanmamış",
          enabled: Boolean(enabledMap[act.id] ?? true),
          hasGamepad: false,
          gamepadButton: null,
          padOptions,
          editableLabel: false,
        })
      );
    }
  }

  // Anında yanıt veren senkron tuş yakalama
  async function startCapture(actionId, actionLabel) {
    const a = api();
    if (!a) return;

    if (appState.capturingAction === actionId) {
      await cancelCapture();
      return;
    }

    if (appState.capturingAction) {
      await a.iptal_tus_yakala();
    }

    if (document.activeElement && typeof document.activeElement.blur === "function") {
      document.activeElement.blur();
    }
    appState.capturingAction = actionId;
    refreshListeningButtons();
    showBindingBanner(
      `'${actionLabel}' için yeni klavye tuşuna, fare düğmesine veya tekerleğe basın (Esc: İptal).`,
      { isError: false, showCancel: true }
    );

    try {
      const res = await a.yakala_tus(actionId);
      // Başka bir yakalama başlatıldıysa eski sonucu yoksay
      if (appState.capturingAction !== actionId) return;
      appState.capturingAction = null;

      if (res && res.payload) {
        applyPayload(res.payload);
      } else {
        refreshListeningButtons();
      }

      if (!res || res.cancelled) {
        hideBindingBanner();
      } else if (res.ok) {
        hideBindingBanner();
        showToast(res.message || "Tuş atandı.");
      } else {
        const pair =
          res.conflict && res.conflict_action_id
            ? { from: actionId, other: res.conflict_action_id }
            : null;
        showBindingBanner(res.message || "Tuş çakışması!", {
          isError: true,
          showCancel: false,
          conflictPair: pair,
        });
        showToast(res.message || "Tuş çakışması!", true);
      }
    } catch (_err) {
      appState.capturingAction = null;
      hideBindingBanner();
      refreshListeningButtons();
    }
  }

  async function cancelCapture() {
    appState.capturingAction = null;
    hideBindingBanner();
    refreshListeningButtons();
    const a = api();
    if (a) await a.iptal_tus_yakala();
  }

  window.addEventListener(
    "contextmenu",
    (e) => {
      if (appState.capturingAction) e.preventDefault();
    },
    { capture: true }
  );
  window.addEventListener(
    "wheel",
    (e) => {
      if (appState.capturingAction) e.preventDefault();
    },
    { passive: false, capture: true }
  );

  // ==================== OLAY BAĞLANTILARI ====================

  function wireControls() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (appState.capturingAction) cancelCapture();
        const target = btn.dataset.tab;
        document.querySelectorAll(".tab-btn").forEach((b) => {
          const active = b === btn;
          b.classList.toggle("is-active", active);
          b.setAttribute("aria-selected", String(active));
        });
        document.querySelectorAll(".tab-panel").forEach((panel) => {
          panel.classList.toggle("is-active", panel.id === `panel-${target}`);
        });
      });
    });

    el.btnMiniHud.addEventListener("click", async () => {
      if (appState.capturingAction) await cancelCapture();
      const a = api();
      if (a) await a.mini_hud_ac();
    });

    el.btnMotorToggle.addEventListener("click", async () => {
      const a = api();
      if (a) await a.motor_durumu_ayarla(!appState.motorAktif);
    });

    el.btnVitesSifirla.addEventListener("click", async () => {
      const a = api();
      if (a) await a.vites_sifirla();
    });
    el.btnDireksiyonOrtala.addEventListener("click", async () => {
      const a = api();
      if (a) await a.direksiyon_sifirla();
    });

    // Tüm profil kaydırıcıları
    document.querySelectorAll(".slider-row[data-param]").forEach((row) => {
      const key = row.dataset.param;
      const decimals = Number(row.dataset.decimals || 2);
      const rng = row.querySelector('input[type="range"]');
      const num = row.querySelector('input[type="number"]');
      const minVal = parseFloat(num.min);
      const maxVal = parseFloat(num.max);

      const commit = async (val) => {
        const clamped = Math.max(minVal, Math.min(maxVal, val));
        const prof = getActiveProfileData();
        if (prof) prof[key] = clamped;
        drawResponseCurve();
        const a = api();
        if (!a) return;
        const res = await a.profil_parametre_guncelle({ [key]: clamped });
        if (res && res.config_version) appState.configVersion = res.config_version;
      };

      rng.addEventListener("input", () => {
        const val = parseFloat(rng.value);
        num.value = formatFixed(val, decimals);
        updateRangeVisual(rng);
        commit(val);
      });

      num.addEventListener("change", () => {
        let val = parseFloat(num.value);
        if (Number.isNaN(val)) val = parseFloat(rng.value);
        val = Math.max(minVal, Math.min(maxVal, val));
        num.value = formatFixed(val, decimals);
        rng.value = String(Math.max(parseFloat(rng.min), Math.min(parseFloat(rng.max), val)));
        updateRangeVisual(rng);
        commit(val);
      });
    });

    // Tüm profil özellik aç/kapat anahtarları
    document.querySelectorAll("input[data-bool-param]").forEach((chk) => {
      chk.addEventListener("change", async () => {
        const key = chk.dataset.boolParam;
        const checked = chk.checked;
        const prof = getActiveProfileData();
        if (prof) {
          prof[key] = checked;
          updateSectionDimming(prof);
          drawResponseCurve();
        }
        const a = api();
        if (!a) return;
        const res = await a.profil_parametre_guncelle({ [key]: checked });
        if (res && res.config_version) appState.configVersion = res.config_version;
      });
    });

    // Genel ayar kaydırıcıları
    document.querySelectorAll(".slider-row[data-global]").forEach((row) => {
      const key = row.dataset.global;
      const decimals = Number(row.dataset.decimals || 2);
      const rng = row.querySelector('input[type="range"]');
      const num = row.querySelector('input[type="number"]');
      const minVal = parseFloat(num.min);
      const maxVal = parseFloat(num.max);

      const commit = async (val) => {
        const clamped = Math.max(minVal, Math.min(maxVal, val));
        const a = api();
        if (!a) return;
        const res = await a.genel_ayar_guncelle({ [key]: clamped });
        if (res && res.config_version) appState.configVersion = res.config_version;
      };

      rng.addEventListener("input", () => {
        const val = parseFloat(rng.value);
        num.value = formatFixed(val, decimals);
        updateRangeVisual(rng);
        commit(val);
      });

      num.addEventListener("change", () => {
        let val = parseFloat(num.value);
        if (Number.isNaN(val)) val = parseFloat(rng.value);
        val = Math.max(minVal, Math.min(maxVal, val));
        num.value = formatFixed(val, decimals);
        rng.value = String(Math.max(parseFloat(rng.min), Math.min(parseFloat(rng.max), val)));
        updateRangeVisual(rng);
        commit(val);
      });
    });

    el.chkSesliUyari.addEventListener("change", async () => {
      const a = api();
      if (!a) return;
      const res = await a.genel_ayar_guncelle({ sesli_uyari: el.chkSesliUyari.checked });
      if (res && res.config_version) appState.configVersion = res.config_version;
    });

    el.chkMiniHudAktif.addEventListener("change", async () => {
      const a = api();
      if (!a) return;
      const res = await a.genel_ayar_guncelle({ mini_hud_aktif: el.chkMiniHudAktif.checked });
      if (res && res.config_version) appState.configVersion = res.config_version;
    });

    const saveWindowName = async () => {
      const val = el.inpPencereAdi.value.trim();
      if (!val) {
        showToast("Pencere adı boş olamaz.", true);
        return;
      }
      const a = api();
      if (!a) return;
      const res = await a.genel_ayar_guncelle({ pencere_adi: val });
      if (res && res.config_version) appState.configVersion = res.config_version;
      showToast(`Hedef pencere adı '${val}' olarak kaydedildi.`);
    };
    el.btnPencereKaydet.addEventListener("click", saveWindowName);
    el.inpPencereAdi.addEventListener("keydown", (e) => {
      if (e.key === "Enter") saveWindowName();
    });

    // Vites hazır şablonları
    el.btnVitesPresetKademeli.addEventListener("click", async () => {
      const prof = getActiveProfileData();
      if (!prof) return;
      prof.vites_carpanlari = [...DEFAULT_GEARS];
      renderGearChartAndSliders(prof.vites_carpanlari);
      const a = api();
      if (a) {
        const res = await a.profil_parametre_guncelle({ vites_carpanlari: [...DEFAULT_GEARS] });
        if (res && res.config_version) appState.configVersion = res.config_version;
      }
      showToast("Kademeli vites tablosu uygulandı.");
    });

    el.btnVitesPresetDuz.addEventListener("click", async () => {
      const flat = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0];
      const prof = getActiveProfileData();
      if (!prof) return;
      prof.vites_carpanlari = flat;
      renderGearChartAndSliders(flat);
      const a = api();
      if (a) {
        const res = await a.profil_parametre_guncelle({ vites_carpanlari: flat });
        if (res && res.config_version) appState.configVersion = res.config_version;
      }
      showToast("Tüm vites çarpanları 1.00× yapıldı.");
    });

    // Çakışmada tek tık takas & yakalama iptal
    el.btnCancelCapture.addEventListener("click", cancelCapture);
    el.btnSwapConflict.addEventListener("click", async () => {
      const pair = appState.conflictPair;
      if (!pair) return;
      const a = api();
      if (!a) return;
      const res = await a.tus_takas(pair.from, pair.other);
      hideBindingBanner();
      if (res && res.payload) applyPayload(res.payload);
      showToast(res.message, !res.ok);
    });

    // Yeni özel tuş ekle
    el.btnOzelTusEkle.addEventListener("click", async () => {
      const padOptions = (appState.payload && appState.payload.kumanda_dugmeleri) || [];
      const optsHtml = padOptions
        .map((o) => `<option value="${o.id}">${o.label}</option>`)
        .join("");

      const name = await openModal({
        title: "Yeni Özel Tuş Ekle",
        message: "İstediğiniz adı, sanal Xbox 360 düğmesini ve basma şeklini seçin:",
        showInput: true,
        defaultValue: "",
        placeholder: "Örn. Kamera, Geri Sar, Debriyaj 2",
        extraHtml: `
          <label>Sanal Xbox 360 Çıktısı
            <select id="modal-pad-btn" class="select-input">${optsHtml}</select>
          </label>
          <label>Çalışma Şekli
            <select id="modal-pad-mode" class="select-input">
              <option value="basili_tut">Basılı Tut</option>
              <option value="tek_basis">Tek Basış</option>
            </select>
          </label>
        `,
        confirmText: "Ekle",
      });
      if (!name) return;
      const btnSel = $("modal-pad-btn");
      const modeSel = $("modal-pad-mode");
      const dugme = btnSel ? btnSel.value : "Y";
      const mod = modeSel ? modeSel.value : "basili_tut";

      const a = api();
      if (!a) return;
      const res = await a.ozel_tus_ekle(name, dugme, mod);
      if (res && res.payload) applyPayload(res.payload);
      showToast(res.message, !res.ok);
    });

    // Profil yönetimi
    el.selectProfil.addEventListener("change", async () => {
      const a = api();
      if (!a) return;
      const res = await a.profil_sec(el.selectProfil.value);
      if (res && res.payload) applyPayload(res.payload);
      showToast(`Aktif profil: ${el.selectProfil.value}`);
    });

    el.btnProfilYeni.addEventListener("click", async () => {
      const name = await openModal({
        title: "Yeni Profil Oluştur",
        message: "Aktif profilin ayarları kopyalanarak yeni bir profil oluşturulacaktır.",
        showInput: true,
        defaultValue: "",
        confirmText: "Oluştur",
      });
      if (!name) return;
      const a = api();
      if (!a) return;
      const res = await a.profil_olustur(name, appState.activeProfile);
      if (res.payload) applyPayload(res.payload);
      showToast(res.message, !res.ok);
    });

    el.btnProfilAdlandir.addEventListener("click", async () => {
      const oldName = appState.activeProfile;
      const newName = await openModal({
        title: "Profili Yeniden Adlandır",
        message: `'${oldName}' profili için yeni adı girin.`,
        showInput: true,
        defaultValue: oldName,
        confirmText: "Kaydet",
      });
      if (!newName || newName === oldName) return;
      const a = api();
      if (!a) return;
      const res = await a.profil_yeniden_adlandir(oldName, newName);
      if (res.payload) applyPayload(res.payload);
      showToast(res.message, !res.ok);
    });

    el.btnProfilSil.addEventListener("click", async () => {
      const target = appState.activeProfile;
      const ok = await openModal({
        title: "Profili Sil",
        message: `'${target}' profili kalıcı olarak silinsin mi?`,
        confirmText: "Sil",
        danger: true,
      });
      if (!ok) return;
      const a = api();
      if (!a) return;
      const res = await a.profil_sil(target);
      if (res.payload) applyPayload(res.payload);
      showToast(res.message, !res.ok);
    });

    // Varsayılana dön butonları
    const resetAllHandler = async () => {
      const ok = await openModal({
        title: "Tüm Ayarları Varsayılana Döndür",
        message: "Tüm profiller, direksiyon parametreleri ve tuş atamaları başlangıç değerlerine sıfırlanacaktır.",
        confirmText: "Varsayılana Dön",
        danger: true,
      });
      if (!ok) return;
      const a = api();
      if (!a) return;
      const res = await a.varsayilana_don(false);
      if (res && res.payload) applyPayload(res.payload);
      showToast(res.message);
    };

    el.btnVarsayilan.addEventListener("click", resetAllHandler);
    el.btnTumuVarsayilan.addEventListener("click", resetAllHandler);

    el.btnProfilVarsayilan.addEventListener("click", async () => {
      const ok = await openModal({
        title: "Aktif Profili Sıfırla",
        message: `'${appState.activeProfile}' profilinin tüm ayarları varsayılana dönsün mü?`,
        confirmText: "Sıfırla",
        danger: true,
      });
      if (!ok) return;
      const a = api();
      if (!a) return;
      const res = await a.varsayilana_don(true);
      if (res && res.payload) applyPayload(res.payload);
      showToast(res.message);
    });
  }

  // ==================== BAŞLATMA ====================

  async function init() {
    wireControls();
    buildGearUiOnce();
    if (api()) {
      await reloadPayloadFromPython();
      startPolling();
    }
  }

  if (window.pywebview && window.pywebview.api) {
    init();
  } else {
    window.addEventListener("pywebviewready", init, { once: true });
    document.addEventListener("DOMContentLoaded", () => {
      buildGearUiOnce();
    });
  }
})();
