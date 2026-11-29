const $ = (id) => document.getElementById(id);
const fmt = (v, digits = 6) => v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toLocaleString('de-DE', {minimumFractionDigits: 2, maximumFractionDigits: digits});
const pct = (v) => v == null || !Number.isFinite(Number(v)) ? '—' : `${Number(v) >= 0 ? '+' : ''}${Number(v).toLocaleString('de-DE',{minimumFractionDigits:2,maximumFractionDigits:2})}%`;
const dateFmt = (v) => v ? new Date(v).toLocaleString('de-DE',{dateStyle:'medium',timeStyle:'short'}) : '—';
const scoreLabel = (n) => n == null ? 'NEUTRAL' : n >= 60 ? 'BULLISH' : n <= 40 ? 'BEARISH' : 'NEUTRAL';
const tone = (n) => n == null ? 'neutral' : n >= 60 ? 'positive' : n <= 40 ? 'negative' : 'neutral';
let currentSessionAnalysis = null;

function setTrend(el, scoreEl, item) {
  if (!item || item.score == null) return;
  const word = item.label || scoreLabel(item.score);
  $(el).textContent = word;
  $(el).className = `value ${tone(item.score)}`;
  $(scoreEl).textContent = `${item.score} / 100`;
}

function zoneText(zone, currency = 'USD') {
  if (!zone) return '—';
  if (zone.low != null && zone.high != null && Math.abs(zone.high-zone.low) > 0.00000001) return `${fmt(zone.low)}–${fmt(zone.high)} ${currency}`;
  return `${fmt(zone.price)} ${currency}`;
}

function renderMetrics(d) {
  const i = d.indicators || {};
  const rows = [
    ['RSI (14)', i.rsi14 == null ? null : `${fmt(i.rsi14,2)}`],
    ['MACD / Signal', i.macd ? `${fmt(i.macd.line,6)} / ${fmt(i.macd.signal,6)}` : null],
    ['MACD Histogramm', i.macd?.histogram],
    ['Bollinger (20, 2)', i.bollinger ? `${fmt(i.bollinger.lower)} · ${fmt(i.bollinger.middle)} · ${fmt(i.bollinger.upper)}` : null],
    ['ATR (14)', i.atr14], ['ADX (14)', i.adx14],
    ['Stoch RSI K / D', i.stochRsi ? `${fmt(i.stochRsi.k,2)} / ${fmt(i.stochRsi.d,2)}` : null],
    ['OBV · 20 Kerzen', i.obvTrend || null], ['Volumen · 20er Ø', i.volumeRatio],
    ['RS vs BTC · 14 Kerzen', pct(i.relativeStrength?.btc14dPct)],
    ['RS vs Marktproxy · 14 Kerzen', pct(i.relativeStrength?.market14dPct)],
    ['52W / verfügbare Spanne', i.range52w ? `${i.range52w.label}: ${fmt(i.range52w.low)} – ${fmt(i.range52w.high)}` : null],
    ['Struktur', i.marketStructure || null], ['RSI-Divergenz', i.rsiDivergence || null],
    ['BB-Ausbruch', i.bollinger?.breakout || null], ['ATR / Kurs', pct(i.atrPct)],
    ['Fibonacci · 0.618', i.fibonacci?.level618], ['History', d.historyDays == null ? null : `${d.historyDays} Tage`]
  ];
  $('metrics').innerHTML = rows.map(([name,value]) => `<div class="metric"><div class="label">${name}</div><div class="value">${value == null ? 'n. v.' : value}</div></div>`).join('');
}

function renderHistory(history) {
  const host = $('history-chart');
  if (!Array.isArray(history) || history.length < 2) {
    host.innerHTML = '<div class="history-empty">Der Verlauf beginnt mit dem ersten erfolgreichen Tageslauf. Gespeichert werden Urteil und Trendwert pro Tag.</div>';
    return;
  }
  const data = history.filter(x => Number.isFinite(x.score));
  if (data.length < 2) return;
  const w=720,h=172,left=34,right=8,top=14,bottom=22,innerW=w-left-right,innerH=h-top-bottom;
  const x=(n)=>left+(data.length===1?0:n/(data.length-1))*innerW;
  const y=(v)=>top+(100-Math.max(0,Math.min(100,v)))/100*innerH;
  const pts=data.map((d,i)=>[x(i),y(d.score)]);
  const path=pts.map((p,i)=>`${i?'L':'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const area=`${path} L ${pts.at(-1)[0]},${top+innerH} L ${pts[0][0]},${top+innerH} Z`;
  const ticks=[0,20,40,60,80,100];
  const grid=ticks.map(v=>`<line class="chart-grid" x1="${left}" x2="${w-right}" y1="${y(v)}" y2="${y(v)}"/><text class="axis-label" x="0" y="${y(v)+3}">${v}</text>`).join('');
  const first=new Date(data[0].date),last=new Date(data.at(-1).date);
  host.innerHTML=`<svg class="chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="Historischer Signalwert von 0 bis 100"> <defs><linearGradient id="areaFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stop-color="#b4f266" stop-opacity=".22"/><stop offset="100%" stop-color="#b4f266" stop-opacity="0"/></linearGradient></defs>${grid}<path class="chart-area" d="${area}"/><path class="chart-line" d="${path}"/><text class="axis-label" x="${left}" y="${h-3}">${first.toLocaleDateString('de-DE')}</text><text class="axis-label" text-anchor="end" x="${w-right}" y="${h-3}">${last.toLocaleDateString('de-DE')}</text></svg><div class="model-note">${data.length} tägliche Signale · ${scoreLabel(data.at(-1).score)} zuletzt</div>`;
}

async function load(override = null) {
  try {
    const activeAnalysis = override || currentSessionAnalysis;
    const [latestRes, historyRes] = await Promise.all([
      activeAnalysis ? Promise.resolve(null) : fetch(`data/latest.json?v=${Date.now()}`, {cache:'no-store'}),
      fetch(`data/history.json?v=${Date.now()}`, {cache:'no-store'})
    ]);
    if (!activeAnalysis && !latestRes.ok) throw new Error('Analyse-Datei konnte nicht geladen werden.');
    const d = activeAnalysis || await latestRes.json();
    const history = historyRes.ok ? await historyRes.json() : [];
    if (d.status === 'awaiting_first_run' || d.score == null) {
      $('verdict').textContent='BEREIT'; $('subverdict').textContent='Warte auf erste Datenanalyse';
      $('data-status').textContent=d.message || 'Die tägliche Routine lädt den ersten Datensatz.';
      $('source').textContent=d.source || 'KRAKEN SPOT · NIGHT/USD'; renderHistory(history); return;
    }
    const n=Number(d.score), v=d.verdict || scoreLabel(n), c=tone(n);
    $('arrow').textContent=n>=60?'↑':n<=40?'↓':'→'; $('arrow').className=`arrow ${c}`;
    $('verdict').textContent=v; $('verdict').className=`verdict ${c}`;
    $('subverdict').textContent=n>=80?'Starkes Aufwärtssignal':n>=60?'Trend eher aufwärts':n<=20?'Sehr schwaches Trendbild':n<=40?'Trend eher abwärts':'Keine klare Richtung';
    $('score').textContent=String(n); $('scorefill').style.width=`${Math.max(0,Math.min(100,n))}%`; $('scorefill').style.background=n>=60?'var(--green)':n<=40?'var(--red)':'var(--yellow)';
    $('price').textContent=`${fmt(d.price?.last)} ${d.quoteAsset || 'USD'}`;
    $('day-change').textContent=`24h ${pct(d.price?.change24hPct)}`; $('day-change').className=`delta ${tone(d.price?.change24hPct>=0?65:35)}`;
    $('updated').textContent=dateFmt(d.updatedAt); $('source-time').textContent=`${d.source || 'Kraken Spot'} · ${d.candleBasis || 'abgeschlossene Kerzen'}`;
    $('support').textContent=zoneText(d.support,d.quoteAsset || 'USD'); $('support-meta').textContent=d.support?.touches ? `${d.support.touches} bestätigte Swing-Tiefs` : 'Pivotzone';
    $('resistance').textContent=zoneText(d.resistance,d.quoteAsset || 'USD'); $('resistance-meta').textContent=d.resistance?.touches ? `${d.resistance.touches} bestätigte Swing-Hochs` : 'Pivotzone';
    setTrend('daily-trend','daily-score',d.timeframes?.['1d']); setTrend('weekly-trend','weekly-score',d.timeframes?.['1w']);
    $('data-status').textContent=d.status==='stale'?'Letzter Lauf mit Warnung; zuletzt gespeicherte Analyse angezeigt.':activeAnalysis?'Live-Analyse abgeschlossen · nur in dieser Sitzung':'Tagesanalyse abgeschlossen';
    $('coverage').textContent=d.historyDays==null?'':`Kursverlauf: ${d.historyDays} Tage verfügbar · ${d.coverage?.scoreComponents ?? 0}% Modellabdeckung`;
    $('source').textContent=(d.source || 'KRAKEN SPOT · NIGHT/USD').toUpperCase();
    if (d.marketProxy?.assets) $('model-note').textContent = `Die gewichtete Bewertung verbindet Trend, Momentum, Marktstruktur, Volumen, relative Stärke und Volatilität über 4h, Tages- und Wochenkerzen. Fehlende Werte werden ausgelassen. Der Marktproxy ist gleichgewichtet aus ${d.marketProxy.assets.join(', ')}${d.marketProxy.unavailable && Object.keys(d.marketProxy.unavailable).length ? '; fehlende Benchmark-Paare sind ausgeschlossen' : ''}.`;
    if (d.lastError) $('error').textContent=d.lastError;
    renderMetrics(d); renderHistory(history);
  } catch (e) {
    $('verdict').textContent='OFFLINE'; $('subverdict').textContent='Dashboard bitte über start_dashboard.ps1 öffnen';
    $('data-status').textContent=e.message; $('error').hidden=false;
  }
}

$('run-analysis').addEventListener('click', async () => {
  const button = $('run-analysis');
  const label = button.querySelector('span:last-child');
  button.disabled = true; button.classList.add('running'); label.textContent = 'Analysiere …';
  $('data-status').textContent = 'Hole aktuelle Kraken-Daten und berechne Indikatoren …';
  $('error').hidden = true;
  try {
    if (!window.runKrakenAnalysis) throw new Error('Analysemodul konnte nicht geladen werden.');
    const result = await window.runKrakenAnalysis();
    currentSessionAnalysis = result;
    await load(result);
    $('data-status').textContent = 'Live-Analyse abgeschlossen · nur in dieser Sitzung';
  } catch (e) {
    $('error').textContent = e.message; $('error').hidden = false;
    $('data-status').textContent = 'Aktualisierung fehlgeschlagen · letzte gespeicherte Analyse bleibt sichtbar';
  } finally {
    button.disabled = false; button.classList.remove('running'); label.textContent = 'Analyse jetzt';
  }
});
load();
window.setInterval(load, 60000);
