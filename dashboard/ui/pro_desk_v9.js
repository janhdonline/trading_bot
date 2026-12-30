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
    renderSimpleHero(brief);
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

  function humanizeSession(code) {
    const map = {
      LONDON_NY_OVERLAP: 'London–NY Peak Session (Best Volume)',
      LONDON_OPEN: 'London Session (High Volume)',
      LONDON_KILLZONE: 'London Session (High Volume)',
      NY_AM_KILLZONE: 'New York Open (High Volume)',
      NY_PM: 'New York Afternoon (Slower Move)',
      ASIA_RANGE: 'Asia Session (Low Volume)',
      WEEKEND_CHOP: 'Weekend Market (Choppy — Be Careful)',
      INTER_SESSION: 'Quiet Hours (Low Volume)',
    };
    return map[String(code || '').toUpperCase()] || 'Active Market Session';
  }

  function humanizeVeto(code) {
    const map = {
      VETO_LOW_RR: 'Blocked: Profit target is too small compared to risk',
      VETO_TILT_COOLDOWN: 'Blocked: 4-hour safety cooldown after recent losses',
      VETO_OVERTRADING_CAP: 'Blocked: Daily 3-trade safety limit reached',
      VETO_MACRO_BLACKOUT: 'Blocked: High-impact USD news window — stay out',
      VETO_BLACK_SWAN: 'Blocked: Extreme market shock detected — stay safe',
      VETO_KILL_SWITCH: 'Blocked: Emergency Kill-Switch is active',
      VETO_FOMO_CHASE: 'Wait: Price already moved too fast — avoid chasing',
      VETO_WIDE_SPREAD: 'Wait: Exchange spread is too wide right now',
      VETO_VOLATILITY_SPIKE: 'Wait: Sudden price spike — wait for calm',
      VETO_HIGH_CORRELATION_CLUSTER: 'Blocked: Too much exposure to similar coins',
      RISK_OFF: 'Global markets are cautious (Risk-Off)',
      WEEKEND_CHOP: 'Weekend market is choppy',
      DD_THROTTLE_S_PLUS_ONLY: 'Drawdown protection active — only top setups allowed',
      BTC_BEAR_CASH_MODE: 'Market Downtrend — Staying in Cash (Spot Protection)',
    };
    return map[String(code || '').toUpperCase()] || String(code || '').replace(/_/g, ' ');
  }

  function humanizeMood(mac) {
    const v = Number((mac && mac.fear_greed_value) || 50);
    if (v <= 25) return 'Market Mood: Extreme Fear';
    if (v <= 45) return 'Market Mood: Cautious';
    if (v >= 75) return 'Market Mood: Extreme Greed';
    if (v >= 55) return 'Market Mood: Optimistic';
    return 'Market Mood: Neutral';
  }

  function fmtPrice(v) {
    const n = Number(v);
    if (!Number.isFinite(n) || n <= 0) return '—';
    return '$' + n.toLocaleString(undefined, { minimumFractionDigits: n >= 100 ? 2 : 4, maximumFractionDigits: n >= 100 ? 2 : 4 });
  }

  function buildSimpleReason(brief, modeState) {
    const hard = Array.isArray(brief.hard_vetoes) ? brief.hard_vetoes : [];
    const soft = Array.isArray(brief.soft_downgrades) ? brief.soft_downgrades : [];
    const mac = brief.macro_summary || {};
    if (mac.in_blackout && mac.active_event) {
      return 'High-impact USD news (' + mac.active_event + ') is near — stay out to avoid sudden whipsaws.';
    }
    if (hard.length) {
      return humanizeVeto(hard[0]) + '. Protect capital and wait for the next clean opportunity.';
    }
    if (String(brief.btc_macro_bias || '').toUpperCase() === 'BEARISH' && modeState !== 'go') {
      return 'Market Downtrend — Staying in Cash (Spot Protection). Waiting for Bitcoin trend to turn healthy.';
    }
    if (modeState === 'go') {
      const sideWord = brief.side === 'SHORT' ? 'Sell / Short' : 'Buy / Long';
      return 'Strong high-probability ' + sideWord + ' setup confirmed across trend, structure, and risk shields.';
    }
    if (modeState === 'wait') {
      const softNote = soft.length ? ' (' + humanizeVeto(soft[0]) + ')' : '';
      return 'Setup is forming on ' + (brief.top_symbol || 'BTC/USDT') + ', but waiting for a cleaner entry pullback' + softNote + '.';
    }
    if (soft.length) {
      return humanizeVeto(soft[0]) + '. No high-quality setup right now — staying in cash is the safest move.';
    }
    return 'No high-probability setup meets our safety rules right now. Staying in cash protects your account.';
  }

  const SIMPLE_AGENT_NAMES = ['Macro', 'Scanner', 'Risk', 'Desk', 'Co-Pilot'];
  let activeDotIdx = -1;

  function renderSimpleHero(brief) {
    const card = document.getElementById('simple-hero-card');
    if (!card || !brief) return;

    const act = String(brief.action || 'STAND DOWN');
    const grade = String(brief.setup_grade || 'NO_TRADE');
    const modeState =
      act === 'EXECUTE NOW'
        ? 'go'
        : act === 'ARM TRIGGER' || grade === 'WATCHLIST'
          ? 'wait'
          : 'stop';

    card.className = 'simple-hero-card state-' + modeState;

    const badge = document.getElementById('simple-traffic-badge');
    const badgeTxt = document.getElementById('simple-traffic-text');
    if (badge) badge.className = 'traffic-badge ' + modeState;
    if (badgeTxt) {
      badgeTxt.textContent =
        modeState === 'go'
          ? 'READY TO TRADE'
          : modeState === 'wait'
            ? 'WAIT (WATCHLIST)'
            : 'DO NOT TRADE (STAND DOWN)';
    }

    const coinPill = document.getElementById('simple-coin-pill');
    if (coinPill) coinPill.textContent = brief.top_symbol || 'BTC/USDT';

    const ctxEl = document.getElementById('simple-context-line');
    if (ctxEl) {
      ctxEl.textContent =
        humanizeSession(brief.session_label) +
        ' · ' +
        humanizeMood(brief.macro_summary) +
        ' · ' +
        (brief.timestamp_bst || '');
    }

    const reasonEl = document.getElementById('simple-reason');
    if (reasonEl) reasonEl.textContent = buildSimpleReason(brief, modeState);

    const ticket = document.getElementById('simple-ticket');
    const entry = Number(brief.trigger_price || brief.entry_price || 0);
    const sl = Number(brief.stop_loss || 0);
    const tp1 = Number(brief.take_profit_1 || 0);
    const tp2 = Number(brief.take_profit_2 || 0);
    const showTicket = (modeState === 'go' || modeState === 'wait') && entry > 0 && sl > 0 && tp1 > 0;
    if (ticket) {
      ticket.classList.toggle('hidden', !showTicket);
      if (showTicket) {
        const sideLabel =
          brief.side === 'LONG' ? 'BUY / LONG' : brief.side === 'SHORT' ? 'SELL / SHORT' : 'WATCHING';
        const riskDist = Math.abs(entry - sl);
        const rewardDist = Math.abs((tp2 > 0 ? tp2 : tp1) - entry);
        const rr = riskDist > 0 ? (rewardDist / riskDist).toFixed(1) : '—';
        const setT = function (id, val) {
          const el = document.getElementById(id);
          if (el) el.textContent = val;
        };
        setT('st-coin-side', (brief.top_symbol || 'BTC/USDT') + ' · ' + sideLabel);
        setT('st-entry', fmtPrice(entry));
        setT('st-sl', fmtPrice(sl));
        setT('st-tp1', fmtPrice(tp1));
        setT('st-tp2', fmtPrice(tp2));
        setT('st-rr', rr !== '—' ? '1 : ' + rr : '—');
      }
    }

    const dotsEl = document.getElementById('simple-agent-dots');
    const detailEl = document.getElementById('simple-agent-detail');
    if (dotsEl && Array.isArray(brief.agent_heartbeats)) {
      dotsEl.innerHTML = '';
      brief.agent_heartbeats.forEach(function (hb, idx) {
        const st = String(hb.status || 'OK').toUpperCase();
        const bulbCls = st === 'OK' ? 'ok' : st === 'WARN' ? 'warn' : 'veto';
        const label = SIMPLE_AGENT_NAMES[idx] || String(hb.name || 'Check').replace(/^\d+\.\s*/, '');
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'simple-dot-btn' + (activeDotIdx === idx ? ' active' : '');
        btn.title = (hb.name || label) + ': ' + (hb.headline || st);
        btn.innerHTML = '<span class="simple-dot-bulb ' + bulbCls + '"></span><span>' + esc(label) + '</span>';
        btn.addEventListener('click', function () {
          if (!detailEl) return;
          if (activeDotIdx === idx && detailEl.classList.contains('open')) {
            activeDotIdx = -1;
            detailEl.classList.remove('open');
            btn.classList.remove('active');
            return;
          }
          activeDotIdx = idx;
          dotsEl.querySelectorAll('.simple-dot-btn').forEach(function (b) {
            b.classList.remove('active');
          });
          btn.classList.add('active');
          detailEl.textContent = (hb.name || label) + ' (' + st + '): ' + (hb.headline || 'Running normally.');
          detailEl.classList.add('open');
        });
        dotsEl.appendChild(btn);
      });
    }

    const primaryBtn = document.getElementById('btn-simple-primary');
    if (primaryBtn) {
      primaryBtn.className = 'btn-simple-primary ' + modeState;
      primaryBtn.dataset.modeState = modeState;
      if (modeState === 'go') {
        primaryBtn.textContent =
          brief.execution_mode && brief.execution_mode !== 'PAPER'
            ? 'Execute Live Spot (PIN)'
            : 'Log Paper Trade';
      } else if (modeState === 'wait') {
        primaryBtn.textContent = 'Auto-Buy at Entry Price';
      } else {
        primaryBtn.textContent = 'Refresh Decision';
      }
    }
  }

  let dataIsStale = false;

  async function refreshFreshnessAndBalance() {
    try {
      const rh = await fetch('/api/health', { credentials: 'same-origin' });
      if (rh.ok) {
        const h = await rh.json();
        dataIsStale = Boolean(h.data_stale);
        const staleEl = document.getElementById('stale-data-banner');
        if (staleEl) staleEl.classList.toggle('open', dataIsStale);
        const pBtn = document.getElementById('btn-simple-primary');
        if (pBtn && pBtn.dataset.modeState !== 'stop') {
          pBtn.disabled = dataIsStale;
        }
        const tnEl = document.getElementById('testnet-plumbing-banner');
        const tnTxt = document.getElementById('testnet-banner-txt');
        if (tnEl) {
          tnEl.classList.toggle('open', Boolean(h.testnet_plumbing_banner));
          if (tnTxt && h.testnet_plumbing_banner) tnTxt.textContent = h.testnet_plumbing_banner;
        }
        const safeEl = document.getElementById('simple-safety-pill');
        if (safeEl) {
          const isAct = String(h.kill_switch || 'ACTIVE') === 'ACTIVE';
          safeEl.className = 'tag ' + (isAct ? 'green' : 'red');
          const txtNode = safeEl.firstChild;
          if (txtNode && txtNode.nodeType === 3) {
            txtNode.textContent = isAct ? 'Safety Lock: Ready ' : 'Safety Lock: STOPPED ';
          }
        }
      }
    } catch (_) {}

    try {
      const rs = await fetch('/api/state', { credentials: 'same-origin' });
      if (rs.ok) {
        const st = await rs.json();
        const acc = st.account || {};
        const setTxt = function (id, txt) {
          const el = document.getElementById(id);
          if (el) el.textContent = txt;
        };
        setTxt('simple-bal-total', '$' + fmtNum(acc.current_equity_usd != null ? acc.current_equity_usd : st.equity_usd, 2));
        setTxt('simple-bal-free', '$' + fmtNum(acc.available_cash_usd != null ? acc.available_cash_usd : st.equity_usd, 2));
        const net = Number(acc.net_pnl_usd || 0);
        setTxt('simple-bal-net', (net >= 0 ? '+$' : '-$') + fmtNum(Math.abs(net), 2));
        latestAccountSummary = acc;
        renderSimpleOpenPositions(st.open_positions || []);
      }
    } catch (_) {}
  }

  let latestAccountSummary = { current_equity_usd: 10000, available_cash_usd: 10000 };

  function renderSimpleOpenPositions(openPositions) {
    const box = document.getElementById('simple-positions-cards');
    if (!box) return;
    if (!Array.isArray(openPositions) || !openPositions.length) {
      box.innerHTML = '';
      return;
    }
    box.innerHTML = '';
    openPositions.forEach(function (p) {
      const entry = Number(p.entry_price || 0);
      const sl = Number(p.stop_loss || 0);
      const tp = Number(p.take_profit_2 || p.take_profit_1 || 0);
      const cur = Number(p.mark_price || entry);
      const notional = Number(p.notional_usd || 0);
      const grossUpnl = Number(p.unrealized_pnl_usd || 0);
      const estFees = notional * 0.002;
      const netUpnl = grossUpnl - estFees;
      const span = Math.abs(tp - sl);
      const pct = span > 0 ? Math.max(0, Math.min(100, ((cur - sl) / (tp - sl)) * 100)) : 50;

      const card = document.createElement('div');
      card.className = 'pos-prog-card';
      card.innerHTML =
        '<div class="pos-prog-top">' +
        '<div><strong>' + esc(p.symbol) + '</strong> <span class="tag ' + (p.side === 'SHORT' ? 'red' : 'green') + '">' + esc(p.side || 'LONG') + '</span> <span class="mono" style="color:var(--muted);">$' + fmtNum(notional, 2) + '</span></div>' +
        '<div style="display:flex;align-items:center;gap:8px;">' +
        '<strong class="mono ' + (netUpnl >= 0 ? 'pos' : 'neg') + '">Net: ' + (netUpnl >= 0 ? '+$' : '-$') + fmtNum(Math.abs(netUpnl), 2) + '</strong>' +
        '<button class="preset-btn btn-close-pos-now" type="button">Close Now</button>' +
        '</div></div>' +
        '<div class="pos-track-wrap">' +
        '<span class="mono">SL ' + fmtPrice(sl) + '</span>' +
        '<div class="pos-track"><div class="pos-track-dot" style="left:' + pct.toFixed(1) + '%;"></div></div>' +
        '<span class="mono">TP ' + fmtPrice(tp) + '</span>' +
        '</div>';

      const closeBtn = card.querySelector('.btn-close-pos-now');
      if (closeBtn) {
        let armedClose = false;
        closeBtn.addEventListener('click', async function () {
          if (!armedClose) {
            armedClose = true;
            closeBtn.textContent = 'Confirm Close?';
            closeBtn.style.borderColor = '#ef4444';
            return;
          }
          closeBtn.disabled = true;
          closeBtn.textContent = 'Closing...';
          try {
            const r = await fetch('/api/positions/' + encodeURIComponent(p.id) + '/close', {
              method: 'POST',
              headers: CSRF_HEADERS,
              credentials: 'same-origin',
            });
            if (r.ok) {
              await refreshFreshnessAndBalance();
            } else {
              closeBtn.disabled = false;
              closeBtn.textContent = 'Failed — Retry';
            }
          } catch (_) {
            closeBtn.disabled = false;
            closeBtn.textContent = 'Failed — Retry';
          }
        });
      }
      box.appendChild(card);
    });
  }

  function openPreTradePreview() {
    const modal = document.getElementById('pretrade-preview-modal');
    if (!modal) return;
    const b = latestBrief || {};
    const sym = b.top_symbol || 'BTC/USDT';
    const entry = Number(b.trigger_price || b.entry_price || 50000);
    const sl = Number(b.stop_loss || entry * 0.98);
    const tp = Number(b.take_profit_2 || b.take_profit_1 || entry * 1.04);
    const eq = Number(latestAccountSummary.current_equity_usd || 50);
    const freeCash = Number(latestAccountSummary.available_cash_usd != null ? latestAccountSummary.available_cash_usd : eq);
    const riskPct = Number(b.recommended_risk_pct || 0.01) || 0.01;
    const slDist = Math.abs(entry - sl) / Math.max(entry, 1e-9);
    const buyAmt = Math.min(freeCash, slDist > 0 ? (eq * riskPct) / slDist : eq * 0.5);
    const remCash = Math.max(0, freeCash - buyAmt);
    const maxLoss = buyAmt * slDist;
    const maxLossPct = eq > 0 ? (maxLoss / eq) * 100 : 0;
    const tpDist = Math.abs(tp - entry) / Math.max(entry, 1e-9);
    const netProfit = buyAmt * Math.max(0, tpDist - 0.002);
    const isMicroSingle = (buyAmt / 2) * (1 - slDist) < 10.5;

    const setT = function (id, txt) {
      const el = document.getElementById(id);
      if (el) el.textContent = txt;
    };
    setT('pretrade-subtitle', sym + ' · Entry ' + fmtPrice(entry) + ' · SL ' + fmtPrice(sl) + ' · TP ' + fmtPrice(tp));
    setT('pv-buy-amt', '$' + fmtNum(buyAmt, 2) + ' of ' + sym.split('/')[0]);
    setT('pv-free-after', '$' + fmtNum(remCash, 2));
    setT('pv-max-loss', '-$' + fmtNum(maxLoss, 2) + ' (-' + fmtNum(maxLossPct, 1) + '%)');
    setT('pv-net-profit', '+$' + fmtNum(netProfit, 2));
    const badge = document.getElementById('pretrade-order-mode-badge');
    if (badge) {
      badge.textContent = isMicroSingle ? 'Micro-Order: Single TP/SL' : 'Split 2× OCO';
      badge.className = 'tag ' + (isMicroSingle ? 'cyan' : 'green');
    }
    const isLive = b.execution_mode && b.execution_mode !== 'PAPER';
    const pinWrap = document.getElementById('pv-pin-wrap');
    if (pinWrap) pinWrap.style.display = isLive ? 'block' : 'none';
    setT('pv-status', '');
    modal.classList.add('open');
  }

  function closePreTradePreview() {
    const modal = document.getElementById('pretrade-preview-modal');
    if (modal) modal.classList.remove('open');
  }

  async function confirmPreTradePreview() {
    const stEl = document.getElementById('pv-status');
    const b = latestBrief || {};
    const isLive = b.execution_mode && b.execution_mode !== 'PAPER';
    if (isLive) {
      const pin = (document.getElementById('pv-live-pin') || {}).value || '';
      if (!pin.trim()) {
        if (stEl) stEl.textContent = 'Enter your 6-digit Live Trade PIN.';
        return;
      }
      const lp = document.getElementById('live-exec-pin');
      if (lp) lp.value = pin;
      closePreTradePreview();
      await submitLiveSpotOrder();
      return;
    }
    closePreTradePreview();
    await handleSimplePrimaryAction();
    await refreshFreshnessAndBalance();
  }

  function openEstopModal() {
    const m = document.getElementById('estop-confirm-modal');
    const st = document.getElementById('estop-status');
    const btn = document.getElementById('btn-estop-confirm');
    if (st) st.textContent = '';
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Confirm Emergency Stop';
    }
    if (m) m.classList.add('open');
  }

  async function confirmEmergencyStop() {
    const st = document.getElementById('estop-status');
    const btn = document.getElementById('btn-estop-confirm');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Stopping...';
    }
    if (st) st.textContent = 'Stopping...';
    try {
      const r = await fetch('/api/kill-switch', {
        method: 'POST',
        headers: CSRF_HEADERS,
        credentials: 'same-origin',
        body: JSON.stringify({ action: 'SOFT' }),
      });
      if (r.ok) {
        if (st) st.textContent = 'STOPPED (Confirmed) — All new trades blocked.';
        if (btn) btn.textContent = 'STOPPED (Confirmed)';
        await refreshFreshnessAndBalance();
      } else {
        const d = await r.json().catch(function () { return {}; });
        if (st) st.textContent = 'Failed — Retry (' + (d.detail || r.status) + ')';
        if (btn) {
          btn.disabled = false;
          btn.textContent = 'Failed — Retry';
        }
      }
    } catch (_) {
      if (st) st.textContent = 'Failed — Retry (Network error)';
      if (btn) {
        btn.disabled = false;
        btn.textContent = 'Failed — Retry';
      }
    }
  }

  async function resetPaperCapital(capUsd) {
    const stEl = document.getElementById('simple-action-status');
    if (stEl) stEl.textContent = 'Resetting paper account to $' + capUsd + '...';
    try {
      const r = await fetch('/api/paper/reset', {
        method: 'POST',
        headers: CSRF_HEADERS,
        credentials: 'same-origin',
        body: JSON.stringify({ starting_capital_usd: Number(capUsd) }),
      });
      const d = await r.json();
      if (!r.ok) {
        if (stEl) stEl.textContent = d.detail || 'Could not reset balance';
        return;
      }
      if (stEl) stEl.textContent = 'Fresh $' + Number(capUsd).toFixed(0) + ' paper ledger started! Old trades archived.';
      await refreshFreshnessAndBalance();
      refreshLabMetrics();
    } catch (_) {
      if (stEl) stEl.textContent = 'Network error while resetting balance.';
    }
  }

  async function handleSimplePrimaryAction() {
    const btn = document.getElementById('btn-simple-primary');
    const stEl = document.getElementById('simple-action-status');
    const modeState = (btn && btn.dataset.modeState) || 'stop';
    if (!latestBrief || modeState === 'stop') {
      if (stEl) stEl.textContent = 'Checking latest market setup...';
      await refreshProDesk(true);
      if (stEl) stEl.textContent = 'Updated just now.';
      return;
    }
    if (modeState === 'go' && latestBrief.execution_mode && latestBrief.execution_mode !== 'PAPER') {
      openPinModal();
      return;
    }
    const sym = latestBrief.top_symbol || 'BTC/USDT';
    const side = latestBrief.side === 'SHORT' ? 'SHORT' : 'LONG';
    const entry = Number(latestBrief.trigger_price || latestBrief.entry_price || 0);
    const sl = Number(latestBrief.stop_loss || 0);
    const tp1 = Number(latestBrief.take_profit_1 || 0);
    const tp2 = Number(latestBrief.take_profit_2 || 0) || tp1;
    const riskPct = Number(latestBrief.recommended_risk_pct || 0.005) || 0.005;

    if (modeState === 'wait') {
      if (stEl) stEl.textContent = 'Arming ' + sym + ' setup...';
      try {
        const r = await fetch('/api/orders/arm', {
          method: 'POST',
          headers: CSRF_HEADERS,
          credentials: 'same-origin',
          body: JSON.stringify({
            symbol: sym,
            side: side,
            trigger_price: entry,
            stop_loss: sl,
            take_profit_1: tp1,
            take_profit_2: tp2,
            risk_pct: riskPct,
            note: 'Simple Mode Armed Setup',
          }),
        });
        const d = await r.json();
        if (stEl) stEl.textContent = r.ok ? 'Setup armed for ' + sym + ' @ ' + fmtPrice(entry) : (d.detail || 'Could not arm setup');
      } catch (_) {
        if (stEl) stEl.textContent = 'Network error while arming setup.';
      }
      return;
    }

    if (stEl) stEl.textContent = 'Logging paper trade for ' + sym + '...';
    try {
      const r = await fetch('/api/paper/open', {
        method: 'POST',
        headers: CSRF_HEADERS,
        credentials: 'same-origin',
        body: JSON.stringify({
          symbol: sym,
          side: side,
          entry_price: entry,
          stop_loss: sl,
          take_profit_1: tp1,
          take_profit_2: tp2,
          risk_pct: riskPct,
        }),
      });
      const d = await r.json();
      if (stEl) stEl.textContent = r.ok ? 'Paper trade logged for ' + sym + '!' : (d.detail || 'Blocked by safety shield');
    } catch (_) {
      if (stEl) stEl.textContent = 'Network error while logging trade.';
    }
  }

  const CLEAN_CHART_OVERLAY_IDS = [
    'tog-ema20',
    'tog-ema50',
    'tog-ema200',
    'tog-bb',
    'tog-vwap',
    'tog-vp',
    'tog-fvg',
    'tog-sr',
  ];

  function applyUiMode(mode) {
    const isSimple = mode !== 'pro';
    document.body.classList.toggle('simple-mode', isSimple);
    const btnS = document.getElementById('btn-mode-simple');
    const btnP = document.getElementById('btn-mode-pro');
    if (btnS) btnS.classList.toggle('active', isSimple);
    if (btnP) btnP.classList.toggle('active', !isSimple);
    try {
      localStorage.setItem('aql_ui_mode_v9', isSimple ? 'simple' : 'pro');
    } catch (_) {}

    // Keep chart ultra-clean in Simple Mode (Price + Entry/SL/TP only)
    CLEAN_CHART_OVERLAY_IDS.forEach(function (id) {
      const el = document.getElementById(id);
      if (!el) return;
      if (isSimple && el.classList.contains('on')) {
        el.dataset.restoreInPro = '1';
        el.click();
      } else if (!isSimple && el.dataset.restoreInPro === '1' && !el.classList.contains('on')) {
        delete el.dataset.restoreInPro;
        el.click();
      }
    });

    setTimeout(function () {
      window.dispatchEvent(new Event('resize'));
    }, 60);
  }

  function initProDeskV9() {
    try {
      const savedMode = localStorage.getItem('aql_ui_mode_v9') || 'simple';
      applyUiMode(savedMode);
    } catch (_) {
      applyUiMode('simple');
    }

    const btnSimple = document.getElementById('btn-mode-simple');
    const btnPro = document.getElementById('btn-mode-pro');
    if (btnSimple) btnSimple.addEventListener('click', function () { applyUiMode('simple'); });
    if (btnPro) btnPro.addEventListener('click', function () { applyUiMode('pro'); });

    const btnPrimary = document.getElementById('btn-simple-primary');
    if (btnPrimary) btnPrimary.addEventListener('click', handleSimplePrimaryAction);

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

    document.querySelectorAll('[data-reset-cap]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        resetPaperCapital(Number(btn.getAttribute('data-reset-cap') || 50));
      });
    });

    document.querySelectorAll('.help-q').forEach(function (qBtn) {
      qBtn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        const msg = qBtn.getAttribute('data-help') || '';
        const det = document.getElementById('simple-agent-detail');
        if (det && msg) {
          det.textContent = msg;
          det.classList.add('open');
        }
      });
    });

    const staleRetry = document.getElementById('btn-stale-retry');
    if (staleRetry) {
      staleRetry.addEventListener('click', function () {
        refreshProDesk(true);
        refreshFreshnessAndBalance();
      });
    }

    const mobTrades = document.getElementById('mob-nav-trades');
    if (mobTrades) {
      mobTrades.addEventListener('click', function () {
        setTimeout(function () {
          const el = document.getElementById('positions-wrap');
          if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }, 60);
      });
    }

    const btnPreview = document.getElementById('btn-simple-preview');
    if (btnPreview) btnPreview.addEventListener('click', openPreTradePreview);
    const btnPvCancel = document.getElementById('btn-pv-cancel');
    if (btnPvCancel) btnPvCancel.addEventListener('click', closePreTradePreview);
    const btnPvConfirm = document.getElementById('btn-pv-confirm');
    if (btnPvConfirm) btnPvConfirm.addEventListener('click', confirmPreTradePreview);

    const btnEstop = document.getElementById('btn-simple-estop');
    if (btnEstop) btnEstop.addEventListener('click', openEstopModal);
    const btnEstopCancel = document.getElementById('btn-estop-cancel');
    if (btnEstopCancel) {
      btnEstopCancel.addEventListener('click', function () {
        const m = document.getElementById('estop-confirm-modal');
        if (m) m.classList.remove('open');
      });
    }
    const btnEstopConfirm = document.getElementById('btn-estop-confirm');
    if (btnEstopConfirm) btnEstopConfirm.addEventListener('click', confirmEmergencyStop);

    const btn90d = document.getElementById('btn-run-90d-edge');
    if (btn90d) btn90d.addEventListener('click', run90dEdgeTest);

    refreshProDesk(false);
    refreshLabMetrics();
    refreshFreshnessAndBalance();
    refreshStudyDiagnostics();
    setInterval(refreshFreshnessAndBalance, 30000);
  }

  async function refreshStudyDiagnostics() {
    try {
      const r = await fetch('/api/study/diagnostics', { credentials: 'same-origin' });
      if (!r.ok) return;
      const d = await r.json();

      const lockBadge = document.getElementById('live-lock-badge');
      if (lockBadge) {
        if (d.live_locked) {
          lockBadge.className = 'tag red';
          lockBadge.textContent = 'LIVE LOCKED: HTTP 403 SANDBOX';
          lockBadge.title = (d.live_lock_reasons || []).join(', ');
        } else {
          lockBadge.className = 'tag green';
          lockBadge.textContent = 'HOST HARDENED (READY)';
        }
      }

      const kpiEl = document.getElementById('study-perf-kpis');
      if (kpiEl) {
        const net = Number(d.fee_adjusted_net_pnl_usd || 0);
        const netCls = net >= 0 ? 'pos' : 'neg';
        const cards = [
          ['Closed Trades', String(d.closed_trades || 0) + ' / ' + String(d.min_closed_trades || 25) + ' min', ''],
          ['Study Days', String(d.study_days || 0) + ' / ' + String(d.min_study_days || 14) + ' min', ''],
          ['Win Rate', Number(d.win_rate_pct || 0).toFixed(1) + '%', ''],
          ['Expectancy', (Number(d.expectancy_usd || 0) >= 0 ? '+$' : '-$') + Math.abs(Number(d.expectancy_usd || 0)).toFixed(2) + '/trade', netCls],
          ['Profit Factor', Number(d.profit_factor || 0).toFixed(2), ''],
          ['Net PnL (After Fees)', (net >= 0 ? '+$' : '-$') + Math.abs(net).toFixed(2), netCls],
          ['Max Drawdown', Number(d.max_drawdown_pct || 0).toFixed(2) + '%', Number(d.max_drawdown_pct || 0) >= 10 ? 'neg' : ''],
        ];
        kpiEl.innerHTML = cards
          .map(function (c) {
            return (
              '<div class="kpi"><span class="k">' +
              esc(c[0]) +
              '</span><span class="v mono ' +
              c[2] +
              '">' +
              esc(c[1]) +
              '</span></div>'
            );
          })
          .join('');
      }

      const vetoEl = document.getElementById('veto-breakdown-body');
      if (vetoEl && d.veto_breakdown_7d) {
        const entries = Object.entries(d.veto_breakdown_7d);
        let html = entries
          .map(function (kv) {
            return (
              '<div style="display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--border);">' +
              '<span>' + esc(kv[0]) + '</span>' +
              '<span class="mono" style="font-weight:700;">' + esc(String(kv[1])) + '</span>' +
              '</div>'
            );
          })
          .join('');
        const losses = d.loss_reasons ? Object.entries(d.loss_reasons) : [];
        if (losses.length) {
          html +=
            '<div style="margin-top:8px;font-size:11px;color:var(--muted);">Loss Reasons: ' +
            losses
              .map(function (kv) {
                return esc(kv[0] + ' (' + kv[1] + ')');
              })
              .join(' · ') +
            '</div>';
        }
        vetoEl.innerHTML = html;
      }

      const chkEl = document.getElementById('launch-checklist-body');
      if (chkEl && Array.isArray(d.launch_checklist)) {
        chkEl.innerHTML = d.launch_checklist
          .map(function (s) {
            const ok = Boolean(s.passed);
            const cls = ok ? 'pos' : 'neg';
            const icon = ok ? 'PASS' : 'LOCKED';
            return (
              '<div style="display:flex;justify-content:space-between;gap:8px;padding:5px 0;border-bottom:1px solid var(--border);">' +
              '<div><strong>' + esc(String(s.step) + '. ' + s.label) + '</strong>' +
              '<div style="font-size:11px;color:var(--muted);">' + esc(s.detail || '') + '</div></div>' +
              '<span class="mono ' + cls + '" style="font-weight:700;white-space:nowrap;">' + icon + '</span>' +
              '</div>'
            );
          })
          .join('');
      }
    } catch (_) {}
  }

  async function run90dEdgeTest() {
    const btn = document.getElementById('btn-run-90d-edge');
    const box = document.getElementById('edge-test-90d-box');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Running 90D Test...';
    }
    if (box) box.textContent = 'Running 90-day hourly walk-forward test with 0.25% round-trip friction...';
    try {
      const r = await fetch('/api/study/edge-test-90d', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'quant-ui' },
        body: JSON.stringify({ symbol: 'BTC/USDT' }),
      });
      const d = await r.json().catch(function () { return {}; });
      if (!r.ok) {
        if (box) box.innerHTML = '<span class="neg">Edge test failed: ' + esc(d.detail || ('HTTP ' + r.status)) + '</span>';
      } else if (box) {
        const warnHtml = d.warning
          ? '<div style="margin-top:8px;padding:10px 12px;border-radius:8px;background:rgba(248,113,113,0.14);border:1px solid rgba(248,113,113,0.5);color:#fca5a5;font-weight:800;">' +
            esc(d.warning) +
            '</div>'
          : '<div style="margin-top:8px;padding:10px 12px;border-radius:8px;background:rgba(16,185,129,0.14);border:1px solid rgba(16,185,129,0.45);color:#34d399;font-weight:800;">POSITIVE FEE-ADJUSTED EDGE OBSERVED (Continue Paper Study)</div>';
        box.innerHTML =
          '<div class="mono" style="font-size:12px;">' +
          '<strong>' + esc(d.symbol || 'BTC/USDT') + '</strong> · Bars: ' + esc(String(d.bars_tested || 0)) +
          ' · Trades: ' + esc(String(d.trades_simulated || 0)) +
          ' · Win Rate: ' + Number(d.win_rate_pct || 0).toFixed(1) + '%' +
          ' · Expectancy: ' + Number(d.expectancy_pct || 0).toFixed(3) + '%' +
          ' · PF: ' + Number(d.profit_factor || 0).toFixed(2) +
          ' · Friction: ' + esc(d.fee_model || '0.25%') +
          '</div>' +
          warnHtml;
      }
    } catch (e) {
      if (box) box.innerHTML = '<span class="neg">Network error running 90D edge test.</span>';
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = 'Run 90D Fee-Adjusted Edge Test';
      }
    }
  }

  window.ProDeskV9 = {
    refreshProDesk: refreshProDesk,
    refreshLabMetrics: refreshLabMetrics,
    refreshStudyDiagnostics: refreshStudyDiagnostics,
    applyFocusMode: applyFocusMode,
    applyUiMode: applyUiMode,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initProDeskV9);
  } else {
    initProDeskV9();
  }
})();
