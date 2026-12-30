/* ApexQuantLab v9.0.0 — Autonomous 5-Agent Pro Decision Desk & Live Binance Spot Co-Pilot */
(function () {
  'use strict';

  const CSRF_HEADERS = {
    'Content-Type': 'application/json',
    'X-Requested-With': 'quant-ui',
  };

  let latestBrief = null;
  let currentExecMode = 'PAPER';
  let currentRegionOk = true;

  function esc(val) {
    return String(val == null ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtNum(n, digits) {
    const v = Number(n);
    if (!Number.isFinite(v)) return '—';
    return v.toFixed(digits == null ? 2 : digits);
  }

  function updateExecModePill(mode, regionOk) {
    currentExecMode = String(mode || 'PAPER').toUpperCase();
    currentRegionOk = regionOk !== false;
    const el = document.getElementById('exec-mode-tag');
    if (!el) return;
    if (!currentRegionOk) {
      el.textContent = 'REGION BLOCKED (451)';
      el.className = 'tag red';
      return;
    }
    if (currentExecMode === 'LIVE_SPOT') {
      el.textContent = 'MODE: LIVE SPOT';
      el.className = 'tag gold';
    } else if (currentExecMode === 'BINANCE_TESTNET') {
      el.textContent = 'MODE: TESTNET';
      el.className = 'tag cyan';
    } else {
      el.textContent = 'MODE: PAPER';
      el.className = 'tag green';
    }
  }

  function applyFocusMode(enabled) {
    document.body.classList.toggle('focus-mode', Boolean(enabled));
    const btn = document.getElementById('btn-focus-mode');
    if (btn) {
      btn.classList.toggle('on', Boolean(enabled));
      const lbl = document.getElementById('focus-mode-lbl');
      if (lbl) lbl.textContent = enabled ? 'Focus: ON' : 'Focus';
    }
    try {
      localStorage.setItem('aql_focus_mode_v9', enabled ? '1' : '0');
    } catch (_) {}
  }

  function renderProBrief(brief) {
    if (!brief || typeof brief !== 'object') return;
    latestBrief = brief;
    updateExecModePill(brief.execution_mode, currentRegionOk);

    const actEl = document.getElementById('pro-action-badge');
    if (actEl) {
      const act = String(brief.action || 'STAND DOWN');
      actEl.textContent = act;
      actEl.className =
        'tag ' +
        (act === 'EXECUTE NOW' ? 'green' : act === 'ARM TRIGGER' ? 'cyan' : 'gold');
    }

    const pickEl = document.getElementById('pro-top-pick');
    if (pickEl) {
      const sideTxt = brief.side && brief.side !== 'NONE' ? brief.side : 'WAIT';
      pickEl.textContent =
        (brief.top_symbol || 'BTC/USDT') +
        ' · ' +
        sideTxt +
        ' · ' +
        (brief.setup_grade || 'NO_TRADE') +
        ' (' +
        fmtNum(brief.confluence_score, 0) +
        '/100)';
    }

    const metaEl = document.getElementById('pro-desk-meta');
    if (metaEl) {
      const mac = brief.macro_summary || {};
      const fngNote = mac.fng_is_fallback
        ? ' · F&G: ' + esc(mac.fear_greed_value || 50) + ' (Cached/Fallback)'
        : (mac.fear_greed_value != null ? ' · F&G: ' + esc(mac.fear_greed_value) : '');
      metaEl.textContent =
        (brief.session_label || 'SESSION') +
        ' · Macro: ' +
        (brief.macro_stance || 'NEUTRAL') +
        fngNote +
        ' · Risk: ' +
        fmtNum(Number(brief.recommended_risk_pct || 0.005) * 100, 2) +
        '% · ' +
        (brief.timestamp_bst || '');
    }

    const linesEl = document.getElementById('pro-brief-lines');
    if (linesEl && Array.isArray(brief.brief_lines)) {
      linesEl.innerHTML = brief.brief_lines
        .slice(0, 4)
        .map(function (ln) {
          return '<div class="pro-brief-line">' + esc(ln) + '</div>';
        })
        .join('');
    }

    const invEl = document.getElementById('pro-early-inv');
    if (invEl) {
      const spotWarn = brief.spot_short_warning
        ? ' | Spot Note: ' + brief.spot_short_warning
        : '';
      invEl.textContent =
        'Early Invalidation: ' + (brief.early_invalidation || '—') + spotWarn;
    }

    const stripEl = document.getElementById('pro-agents-strip');
    if (stripEl && Array.isArray(brief.agent_heartbeats)) {
      stripEl.innerHTML = brief.agent_heartbeats
        .map(function (hb) {
          const st = String(hb.status || 'OK').toUpperCase();
          const cls =
            st === 'VETO' || st === 'ERROR'
              ? 'red'
              : st === 'WARN'
                ? 'gold'
                : 'green';
          const shortName = String(hb.name || hb.agent_id || 'Agent').replace(
            /^\d+\.\s*/,
            ''
          );
          return (
            '<div class="agent-pill ' +
            cls +
            '" title="' +
            esc(hb.headline || '') +
            '">' +
            '<span class="agent-dot"></span>' +
            '<span class="agent-name">' +
            esc(shortName) +
            '</span>' +
            '<span class="agent-st mono">' +
            esc(st) +
            '</span>' +
            '</div>'
          );
        })
        .join('');
    }

    const advEl = document.getElementById('pro-advisories');
    if (advEl) {
      const advs = Array.isArray(brief.active_trade_advisories)
        ? brief.active_trade_advisories
        : [];
      if (!advs.length) {
        advEl.style.display = 'none';
        advEl.innerHTML = '';
      } else {
        advEl.style.display = 'block';
        advEl.innerHTML = advs
          .map(function (a) {
            return (
              '<div class="pro-adv-item"><strong>' +
              esc(a.code || 'CO-PILOT') +
              ':</strong> ' +
              esc(a.message || '') +
              '</div>'
            );
          })
          .join('');
      }
    }
  }

  function renderReadiness(rd) {
    const box = document.getElementById('readiness-body');
    const badge = document.getElementById('readiness-badge');
    if (!box || !rd) return;
    if (badge) {
      badge.textContent = (rd.status || 'COLLECTING_DATA') + ' · ' + (rd.score || 0) + '%';
      badge.className =
        'tag ' +
        (rd.ready_for_live ? 'green' : rd.ready_for_testnet ? 'cyan' : 'gold');
    }
    const gatesHtml = (rd.gates || [])
      .map(function (g) {
        return (
          '<div class="gate-chip ' +
          (g.ok ? 'ok' : 'wait') +
          '">' +
          '<span class="gate-lbl">' +
          (g.ok ? 'PASS' : 'WAIT') +
          ' · ' +
          esc(g.label) +
          '</span> ' +
          '<strong class="gate-val mono">' +
          esc(g.detail) +
          '</strong></div>'
        );
      })
      .join('');
    box.innerHTML =
      '<div style="font-size:12px;margin-bottom:8px;color:var(--text);">' +
      esc(rd.headline || '') +
      '</div>' +
      '<div class="heat-track" style="height:8px;margin-bottom:10px;">' +
      '<div class="heat-fill" style="width:' +
      Math.max(4, Math.min(100, Number(rd.score || 0))) +
      '%;background:var(--green);"></div></div>' +
      '<div class="gate-grid">' +
      gatesHtml +
      '</div>';
  }

  function renderWeeklyAudit(au) {
    const box = document.getElementById('weekly-audit-body');
    if (!box || !au) return;
    box.innerHTML =
      '<div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;font-size:12px;">' +
      '<span><strong>' +
      esc(au.status) +
      ':</strong> ' +
      esc(au.summary || '') +
      '</span> ' +
      '<span class="mono" style="color:var(--muted);">' +
      esc(au.timestamp_bst || '') +
      '</span></div>' +
      '<div class="weekly-kpi-grid">' +
      '<div class="weekly-kpi"><span class="lbl">7D Closed</span> <span class="val mono">' +
      esc(au.closed_trades_7d) +
      ' / ' +
      esc(au.minimum_required) +
      '</span></div>' +
      '<div class="weekly-kpi"><span class="lbl">7D Win Rate</span> <span class="val mono">' +
      fmtNum(au.win_rate_pct, 1) +
      '%</span></div>' +
      '<div class="weekly-kpi"><span class="lbl">7D Profit Factor</span> <span class="val mono">' +
      fmtNum(au.profit_factor, 2) +
      '</span></div>' +
      '<div class="weekly-kpi"><span class="lbl">7D Net PnL</span> <span class="val mono">$' +
      fmtNum(au.net_pnl_usd, 2) +
      '</span></div>' +
      '</div>';
  }

  async function refreshProDesk(force) {
    try {
      const url = force ? '/api/pro-brief?refresh=true' : '/api/pro-brief';
      const r = await fetch(url, { credentials: 'same-origin' });
      if (r.ok) {
        const brief = await r.json();
        renderProBrief(brief);
      }
    } catch (_) {}
  }

  async function refreshLabMetrics() {
    try {
      const [r1, r2, r3] = await Promise.all([
        fetch('/api/readiness', { credentials: 'same-origin' }),
        fetch('/api/audit/weekly', { credentials: 'same-origin' }),
        fetch('/api/live/account', { credentials: 'same-origin' }),
      ]);
      if (r1.ok) renderReadiness(await r1.json());
      if (r2.ok) renderWeeklyAudit(await r2.json());
      if (r3.ok) {
        const acc = await r3.json();
        updateExecModePill(acc.execution_mode, acc.region_ok);
        const bnMask = document.getElementById('bn-key-masked');
        if (bnMask && acc.binance_api_key_masked) {
          bnMask.textContent = acc.binance_api_key_masked;
        }
        const intBox = document.getElementById('live-intents-preview');
        if (intBox && Array.isArray(acc.live_intents)) {
          if (!acc.live_intents.length) {
            intBox.textContent = 'No live/testnet Spot order intents recorded yet.';
          } else {
            intBox.innerHTML = acc.live_intents
              .slice(0, 5)
              .map(function (it) {
                return (
                  '<div class="mono" style="font-size:11px;padding:3px 0;border-bottom:1px solid var(--border);">' +
                  esc(it.symbol) +
                  ' · ' +
                  esc(it.mode) +
                  ' · $' +
                  fmtNum(it.quote_order_qty, 2) +
                  ' · <strong>' +
                  esc(it.status) +
                  '</strong></div>'
                );
              })
              .join('');
          }
        }
      }
    } catch (_) {}
  }

  function openPinModal() {
    const modal = document.getElementById('live-pin-modal');
    if (!modal) return;
    const sym = (latestBrief && latestBrief.top_symbol) || 'BTC/USDT';
    const entry = Number((latestBrief && latestBrief.entry_price) || 0);
    const sl =
      Number((latestBrief && latestBrief.stop_loss) || 0) ||
      (entry > 0 ? Number((entry * 0.98).toFixed(4)) : 0);
    const tp1 =
      Number((latestBrief && latestBrief.take_profit_1) || 0) ||
      (entry > 0 ? Number((entry * 1.02).toFixed(4)) : 0);
    const tp2 =
      Number((latestBrief && latestBrief.take_profit_2) || 0) ||
      (entry > 0 ? Number((entry * 1.05).toFixed(4)) : 0);

    document.getElementById('live-exec-symbol').value = sym;
    if (sl > 0) document.getElementById('live-exec-sl').value = sl;
    if (tp1 > 0) document.getElementById('live-exec-tp1').value = tp1;
    if (tp2 > 0) document.getElementById('live-exec-tp2').value = tp2;
    document.getElementById('live-exec-pin').value = '';
    const stEl = document.getElementById('live-exec-status');
    if (stEl) {
      stEl.textContent =
        'Active Mode: ' +
        currentExecMode +
        ' · Long-Only Spot Market Buy + v3 Split-OCO + Emergency SL Fail-Safe';
    }
    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');
  }

  function closePinModal() {
    const modal = document.getElementById('live-pin-modal');
    if (!modal) return;
    const pinInput = document.getElementById('live-exec-pin');
    if (pinInput) pinInput.value = '';
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
  }

  async function submitLiveSpotOrder() {
    const stEl = document.getElementById('live-exec-status');
    const pinInput = document.getElementById('live-exec-pin');
    const pinVal = pinInput ? pinInput.value.trim() : '';
    if (pinInput) pinInput.value = '';

    const payload = {
      pin: pinVal,
      symbol: document.getElementById('live-exec-symbol').value.trim() || 'BTC/USDT',
      dossier_id: (latestBrief && latestBrief.dossier_id) || null,
      quote_usdt: Number(document.getElementById('live-exec-usdt').value || 50),
      stop_loss: Number(document.getElementById('live-exec-sl').value || 0) || null,
      take_profit_1: Number(document.getElementById('live-exec-tp1').value || 0) || null,
      take_profit_2: Number(document.getElementById('live-exec-tp2').value || 0) || null,
    };

    if (stEl) stEl.textContent = 'Submitting signed Spot Co-Pilot intent...';
    try {
      const r = await fetch('/api/live/execute', {
        method: 'POST',
        headers: CSRF_HEADERS,
        credentials: 'same-origin',
        body: JSON.stringify(payload),
      });
      const body = await r.json();
      if (!r.ok) {
        if (stEl) stEl.textContent = 'Blocked (' + r.status + '): ' + (body.detail || 'Error');
        return;
      }
      if (stEl) {
        stEl.textContent =
          'Executed ' +
          (body.oco_mode || body.status || 'OK') +
          ' · Net Qty: ' +
          fmtNum(body.net_qty, 5) +
          ' @ $' +
          fmtNum(body.entry_price, 4);
      }
      refreshLabMetrics();
    } catch (err) {
      if (stEl) stEl.textContent = 'Network error: ' + String(err);
    }
  }

  function initProDeskV9() {
    try {
      const savedFocus = localStorage.getItem('aql_focus_mode_v9') === '1';
      if (savedFocus) applyFocusMode(true);
    } catch (_) {}

    const btnFocus = document.getElementById('btn-focus-mode');
    if (btnFocus) {
      btnFocus.addEventListener('click', function () {
        applyFocusMode(!document.body.classList.contains('focus-mode'));
      });
    }

    const btnRefresh = document.getElementById('btn-refresh-brief');
    if (btnRefresh) {
      btnRefresh.addEventListener('click', function () {
        refreshProDesk(true);
      });
    }

    const btnLiveOpen = document.getElementById('btn-live-exec');
    if (btnLiveOpen) btnLiveOpen.addEventListener('click', openPinModal);

    const btnLiveClose = document.getElementById('btn-live-cancel');
    if (btnLiveClose) btnLiveClose.addEventListener('click', closePinModal);

    const btnLiveConfirm = document.getElementById('btn-live-confirm');
    if (btnLiveConfirm) btnLiveConfirm.addEventListener('click', submitLiveSpotOrder);

    refreshProDesk(false);
    refreshLabMetrics();
  }

  window.ProDeskV9 = {
    refreshProDesk: refreshProDesk,
    refreshLabMetrics: refreshLabMetrics,
    applyFocusMode: applyFocusMode,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initProDeskV9);
  } else {
    initProDeskV9();
  }
})();
