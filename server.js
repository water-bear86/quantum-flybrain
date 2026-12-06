'use strict';
/*
 * QUANTUM FLYBRAIN — dual-chain pool balancing engine
 * Two constant-product AMM pools:  SOL/USDG  and  ELY/USDG
 * Live cross-chain flow pushes them off parity; a resonance-triggered
 * rebalance restores harmonic 50/50 by moving USDG heavy -> light
 * (two constant-product swaps, k preserved on both sides).
 *
 * Zero dependencies.  node server.js   ->  http://localhost:4317
 */

const http = require('http');
const fs = require('fs');
const path = require('path');
const https = require('https');

const PORT = process.env.PORT ? +process.env.PORT : 4317;
const ROOT = __dirname;

/* ------------------------------------------------------------------ *
 *  CONSTANT-PRODUCT POOL
 *  quote = USDG (numeraire).  k = base * quote  (grows only by fees)
 * ------------------------------------------------------------------ */
class Pool {
  constructor(name, baseSym, base, quote, fee = 0.003) {
    this.name = name;
    this.baseSym = baseSym;
    this.base = base;
    this.quote = quote;
    this.fee = fee;
    this.k = base * quote;
  }
  get price() { return this.quote / this.base; }              // USDG per base
  get value() { return this.quote; }                          // USDG side value
  // quote -> base  (in: USDG, out: base).  k preserved (+fee).
  quoteInBaseOut(usdgIn) {
    const inAmt = usdgIn * (1 - this.fee);
    const newBase = this.k / (this.quote + inAmt);
    return this.base - newBase;
  }
  // base -> quote  (in: base, out: USDG).  k preserved (+fee).
  baseInQuoteOut(baseIn) {
    const inAmt = baseIn * (1 - this.fee);
    const newQuote = this.k / (this.base + inAmt);
    return this.quote - newQuote;
  }
  commitQuoteIn(usdgIn) { const out = this.quoteInBaseOut(usdgIn); this.quote += usdgIn; this.base -= out; this.k = this.base * this.quote; return out; }
  commitBaseIn(baseIn)  { const out = this.baseInQuoteOut(baseIn);  this.base  += baseIn; this.quote -= out; this.k = this.base * this.quote; return out; }
}

/* ------------------------------------------------------------------ *
 *  ENGINE
 * ------------------------------------------------------------------ */
class Engine {
  constructor() {
    this.S = new Pool('SOLANA', 'SOL', 1000, 200000);   // $200 / SOL
    this.E = new Pool('ELYSIUM', 'ELY', 100000, 200000); // $2   / ELY
    this.V0 = this.S.value + this.E.value;               // 400,000 USDG
    this.phase = 0;
    this.f0 = 432.0;
    this.dnp09 = 120;
    this.coherence = 99.4;
    this.boost = 0;            // decays; drives 3D bloom
    this.collapseFlash = 0;    // 0..1, decays
    this.commits = 0;
    this.sugar = 0;
    this.shock = 0;
    this.lastCollapseAgo = 12;
    this.tape = [];
    this.books = {
      trader: { name: 'QUANTUM TRADER', realized: 0, exposure: 0.15, eq: 10000, pnl: 0 },
      blind:  { name: 'DECOHERED',      realized: 0, exposure: 1.00, eq: 10000, pnl: 0 },
      random: { name: 'RANDOM COLLAPSE',realized: 0, exposure: 0.55, eq: 10000, pnl: 0 },
      hold:   { name: 'DUAL HOLD',      realized: 0, exposure: 0.35, eq: 10000, pnl: 0 },
    };
    this._last = Date.now();
    this._flowAcc = 0;
    this._pushAcc = 0;
    this.listeners = new Set();
    this.seedTape();
  }

  seedTape() {
    const now = new Date();
    const t = (s) => new Date(now - s * 1000).toISOString().slice(11, 19);
    this.tape = [
      { time: t(4),  fly: 'Q-TRADER', action: 'REBAL', branch: 'SOL ⇄ ELY', reason: 'DNp09 214Hz collapse' },
      { time: t(26), fly: 'Q-TRADER', action: 'SWAP',  branch: 'SOLANA',    reason: 'Parity drift +0.018%' },
      { time: t(55), fly: 'RANDOM',   action: 'SHADOW',branch: 'ELYSIUM',   reason: 'Coin-flip branch' },
      { time: t(88), fly: 'Q-TRADER', action: 'PASS',  branch: 'SUPERPOS',  reason: 'DNp09 < 200Hz' },
    ];
  }

  drift() {
    const tot = this.S.value + this.E.value;
    return (this.S.value - this.E.value) / tot;      // -1..1, 0 = parity
  }

  /* random cross-chain flow: swaps land on each chain, pushing parity apart */
  flow(dt) {
    this._flowAcc += dt;
    const step = 0.10;
    while (this._flowAcc >= step) {
      this._flowAcc -= step;
      for (const P of [this.S, this.E]) {
        if (Math.random() < 0.55) {
          const notional = 400 + Math.random() * 5200;          // USDG
          if (Math.random() < 0.5) P.commitQuoteIn(notional);   // buy base
          else {
            const baseAmt = notional / P.price;
            P.commitBaseIn(baseAmt);                            // sell base
          }
        }
      }
    }
  }

  /* harmonic resonance oscillator + DNp09 stop neuron */
  resonance(dt) {
    this.phase += dt * (2 * Math.PI * 0.5);
    const d = Math.abs(this.drift());
    this.f0 = 432.0 + Math.sin(this.phase * 0.6) * 0.42 + this.boost * 1.8;
    // DNp09 fires harder the further the pools are from parity
    this.dnp09 = 100 + d * 1500 + Math.max(0, Math.sin(this.phase)) * 8;
    this.coherence = Math.max(90, 99.4 - d * 55);
    if (this.dnp09 >= 200 || d >= 0.12) this.collapse(false);
    this.boost = Math.max(0, this.boost - dt * 0.9);
    this.collapseFlash = Math.max(0, this.collapseFlash - dt * 1.6);
    this.lastCollapseAgo += dt;
  }

  /* the rebalance: move USDG from heavy pool to light pool, k preserved */
  rebalance() {
    const heavy = this.S.value >= this.E.value ? this.S : this.E;
    const light = heavy === this.S ? this.E : this.S;
    const excess = heavy.value - light.value;
    if (excess <= 1) return 0;
    const t1 = excess / 2;                 // USDG to move (exact quote shift)
    // solve the base deposit into heavy that emits exactly t1 USDG out
    let lo = 0, hi = heavy.base * 4 + 1e6;
    for (let i = 0; i < 80; i++) {
      const mid = (lo + hi) / 2;
      if (heavy.baseInQuoteOut(mid) < t1) lo = mid; else hi = mid;
    }
    const baseDep = (lo + hi) / 2;
    const midPriceHeavy = heavy.price;     // USDG per base before the swap
    // leg 1: heavy base -> USDG  (heavy.quote -= t1, heavy.base += baseDep)
    heavy.commitBaseIn(baseDep);
    // leg 2: light USDG -> base  (light.quote += t1, light.base -= baseOut)
    const baseOutLight = light.commitQuoteIn(t1);
    // paper cost = leg-1 slippage + bridge + gas
    const slipHeavy = Math.max(0, baseDep * midPriceHeavy - t1);
    const bridge = 1.2 + excess * 0.0004;
    const cost = Math.max(0.5, slipHeavy + bridge);
    // realized arb profit: mean-reversion capture, slippage-limited
    const V = this.S.value + this.E.value;
    const profit = Math.max(0, (excess * excess) / (4 * V) * 0.5 - cost);
    return { profit, cost, moved: t1, excess, baseOutLight };
  }

  collapse(manual) {
    const r = this.rebalance();
    this.commits++;
    this.sugar++;
    this.collapseFlash = 1;
    this.boost = Math.max(this.boost, 0.9);
    this.lastCollapseAgo = 0;
    const profit = r ? r.profit : 0;
    this.books.trader.realized += profit;
    if (Math.random() < 0.5) this.books.random.realized += profit * (0.4 + Math.random() * 0.4);
    const t = new Date().toISOString().slice(11, 19);
    const branch = Math.random() > 0.5 ? 'SOL ⇄ ELY' : (Math.random() > 0.5 ? 'SOLANA' : 'ELYSIUM');
    this.tape.unshift({
      time: t, fly: 'Q-TRADER', action: 'REBAL', branch,
      reason: manual ? 'Manual collapse' : `DNp09 ${Math.round(this.dnp09)}Hz collapse`
    });
    if (this.tape.length > 12) this.tape.pop();
    this._push(true);
  }

  pulse() { this.boost = 1.0; this._push(true); }

  markBooks() {
    const V = this.S.value + this.E.value;
    const dV = V - this.V0;
    for (const b of Object.values(this.books)) {
      b.eq = 10000 + b.realized + b.exposure * dV;
      b.pnl = (b.eq / 10000 - 1) * 100;
    }
  }

  snapshot() {
    this.markBooks();
    const V = this.S.value + this.E.value;
    const solShare = this.S.value / V * 100;
    return {
      ts: Date.now(),
      market: Market.data,
      marketVelocity: Market.velocity || {},
      marketTs: Market.ts,
      pools: {
        sol: { name: 'SOLANA', baseSym: 'SOL', base: this.S.base, quote: this.S.quote, price: this.S.price, k: this.S.k, value: this.S.value, share: solShare },
        ely: { name: 'ELYSIUM', baseSym: 'ELY', base: this.E.base, quote: this.E.quote, price: this.E.price, k: this.E.k, value: this.E.value, share: 100 - solShare },
      },
      invariant: this.S.k, invariantE: this.E.k,
      totalValue: V, drift: this.drift(), parity: 1 - Math.abs(this.drift()),
      resonance: { f0: this.f0, dnp09: this.dnp09, phase: this.phase, coherence: this.coherence, boost: this.boost, flash: this.collapseFlash },
      commits: this.commits, sugar: this.sugar, shock: this.shock,
      lastCollapseAgo: this.lastCollapseAgo,
      books: Object.fromEntries(Object.entries(this.books).map(([k, b]) => [k, { name: b.name, eq: b.eq, pnl: b.pnl }])),
      tape: this.tape.slice(0, 8),
      activeAsset: ['QFLY-LP', 'SOL-USDC', 'ELY-USDG', 'BONK-ELY', 'JUP-SOL', 'WIF-ELY', 'RAY-SOL', 'ORCA-LP', 'PYTH-ELY', 'JTO-SOL', 'RNDR-LP'][this.commits % 11],
    };
  }

  _push(force) {
    const s = this.snapshot();
    const data = 'data: ' + JSON.stringify(s) + '\n\n';
    for (const res of this.listeners) { try { res.write(data); } catch (_) {} }
  }

  tick() {
    const now = Date.now();
    let dt = (now - this._last) / 1000;
    this._last = now;
    dt = Math.min(dt, 0.5);
    this.flow(dt);
    this.resonance(dt);
    this._pushAcc += dt;
    if (this._pushAcc >= 0.1) { this._pushAcc = 0; this._push(false); }
  }
}

const engine = new Engine();

/* ------------------------------------------------------------------ *
 *  REAL MARKET FEED (DexScreener) — drives the flybrain's firing
 *  The fly "smells" live Solana flow: price, volume, txn delta.
 * ------------------------------------------------------------------ */
const Market = {
  watch: ['SOL/USDC', 'SOL/USDT', 'BONK/USDC'],
  data: {},
  lastPrice: {},
  lastTxns: {},
  ts: 0,
  _busy: false,
};

function getJson(url) {
  return new Promise((resolve, reject) => {
    https.get(url, { headers: { 'User-Agent': 'quantum-flybrain/1.0' } }, (res) => {
      let buf = '';
      res.on('data', (c) => (buf += c));
      res.on('end', () => { try { resolve(JSON.parse(buf)); } catch (e) { reject(e); } });
    }).on('error', reject);
  });
}

async function pollMarket() {
  if (Market._busy) return;
  Market._busy = true;
  try {
    const out = {};
    for (const sym of Market.watch) {
      const q = sym.replace('/', '%2F').replace(' ', '%20');
      const d = await getJson(`https://api.dexscreener.com/latest/dex/search?q=${q}`);
      for (const p of d.pairs || []) {
        const key = `${p.baseToken.symbol}/${p.quoteToken.symbol}`;
        if (key !== sym) continue;
        if (out[key]) continue;
        const price = parseFloat(p.priceUsd) || 0;
        const vol24 = parseFloat(p.volume?.h24) || 0;
        const liq = parseFloat(p.liquidity?.usd) || 0;
        const h1 = parseFloat(p.priceChange?.h1) || 0;
        const h24 = parseFloat(p.priceChange?.h24) || 0;
        const txns = (p.txns?.h24?.buys || 0) + (p.txns?.h24?.sells || 0);
        out[key] = { price, vol24, liq, h1, h24, txns };
        break;
      }
    }
    Market.data = out;
    Market.ts = Date.now();

    Market.velocity = {};
    for (const [k, v] of Object.entries(out)) {
      const dp = Market.lastPrice[k] !== undefined ? v.price - Market.lastPrice[k] : 0;
      const dt = Market.lastTxns[k] !== undefined ? v.txns - Market.lastTxns[k] : 0;
      Market.velocity[k] = { dp, dt };
      Market.lastPrice[k] = v.price;
      Market.lastTxns[k] = v.txns;
    }
  } catch (e) { /* feed down: keep last */ }
  Market._busy = false;
}
setInterval(pollMarket, 3000);
pollMarket();

/* ------------------------------------------------------------------ *
 *  HTTP SERVER
 * ------------------------------------------------------------------ */
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json' };

const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  const p = u.pathname;

  if (p === '/api/state') {
    res.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
    res.end(JSON.stringify(engine.snapshot()));
    return;
  }
  if (p === '/events') {
    res.writeHead(200, {
      'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache',
      Connection: 'keep-alive', 'Access-Control-Allow-Origin': '*'
    });
    res.write('retry: 2000\n\n');
    engine.listeners.add(res);
    res.write('data: ' + JSON.stringify(engine.snapshot()) + '\n\n');
    const ping = setInterval(() => { try { res.write(': ping\n\n'); } catch (_) {} }, 15000);
    req.on('close', () => { clearInterval(ping); engine.listeners.delete(res); });
    return;
  }
  if (p === '/api/collapse' && req.method === 'POST') {
    engine.collapse(true);
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true, commits: engine.commits }));
    return;
  }
  if (p === '/api/pulse' && req.method === 'POST') {
    engine.pulse();
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true }));
    return;
  }

  // static
  let file = p === '/' ? '/dashboard.html' : p;
  const fp = path.join(ROOT, path.normalize(file));
  if (!fp.startsWith(ROOT)) { res.writeHead(403); res.end('forbidden'); return; }
  fs.readFile(fp, (err, buf) => {
    if (err) { res.writeHead(404); res.end('not found'); return; }
    res.writeHead(200, { 'Content-Type': MIME[path.extname(fp)] || 'application/octet-stream' });
    res.end(buf);
  });
});

setInterval(() => engine.tick(), 100);

server.listen(PORT, () => {
  const url = `http://localhost:${PORT}`;
  console.log(`\n  QUANTUM FLYBRAIN balancing engine`);
  console.log(`  SOL/USDG  +  ELY/USDG   ·   harmonic parity control`);
  console.log(`  dashboard  ${url}`);
  console.log(`  3D scene   ${url}/scene3d.html`);
  console.log(`  api        ${url}/api/state   ·   events ${url}/events\n`);
  if (!process.argv.includes('--no-open')) {
    setTimeout(() => { try { require('child_process').exec(`open "${url}"`); } catch (_) {} }, 700);
  }
});