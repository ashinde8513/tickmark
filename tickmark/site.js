// Shared script for the static pages. Everything it does is an extra: each page reads fine without it.
{
const $ = s => document.querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = (v, d=2) => v == null || Math.abs(v) >= 1e21 ? '–' : v.toFixed(d).replace('-', '−');
const pct = v => v == null || Math.abs(v * 100) >= 1e21 ? '–' : `${(v*100).toFixed(1)}%`.replace('-', '−');
// Search keys, the same in site.js: NFKC, curly apostrophe to straight, punctuation dropped, whitespace (no-break spaces
// too) collapsed. Tickers also match with spaces dropped (brk b, brk.b, BRK-B), and every other ticker SEC lists counts.
const norm = v => String(v ?? '').normalize('NFKC').toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/[^\p{L}\p{N}\s]/gu, '').replace(/\s+/g, ' ').trim();
const keyed = x => ({...x, k: norm(x.t).replace(/ /g, ''), nn: norm(x.n), nc: norm(x.n).replace(/ /g, ''), a: (x.a || []).map(t => norm(t).replace(/ /g, ''))});
const rank = (x, s) => { const c = s.replace(/ /g, ''); return x.k === c || x.a.includes(c) ? 0 : (x.nn + ' ').startsWith(s + ' ') || (s.length >= 4 && x.nn.startsWith(s)) ? 1 : x.k.startsWith(c) || x.a.some(a => a.startsWith(c)) ? 2 : x.nn.startsWith(s) ? 3 : x.nn.includes(s) ? 4 : x.nc.includes(c) ? 5 : 9; };
// An empty figure: a dash on screen, words for a screen reader. The same markup as the static pages.
const DASH = '<span aria-hidden="true">–</span><span class="sr">no data</span>';
const cell = v => `<td>${v === '–' ? DASH : v}</td>`;
const LV = {red: 'red flag', amber: 'look closer', green: 'no flag', none: 'no findings'};
const fy = e => { let y = +e.slice(0,4); if (e.slice(5,7) === '01' && +e.slice(8,10) <= 15) y--; return `FY${String(y).slice(2)}`; };

// A table region that does not scroll is not a Tab stop. The same line is in template.html.
const stops = () => document.querySelectorAll('.scroll[role=region]').forEach(s => { const o = s.scrollWidth > s.clientWidth; o ? s.setAttribute('tabindex', '0') : s.removeAttribute('tabindex'); const b = s.dataset.label || (s.dataset.label = s.getAttribute('aria-label').replace(/, scrolls sideways$/, '')); s.setAttribute('aria-label', o ? b + ', scrolls sideways' : b); });
// Also when a late font or a resize changes either width; an observer reports each element once when it starts.
const fit = new ResizeObserver(stops); document.querySelectorAll('.scroll[role=region], .scroll[role=region] > table').forEach(e => fit.observe(e));

// Header search: company name or ticker, arrow keys + Enter, opens the company's page.
const find = $('[data-find]');
if (find) {
  const root = find.dataset.find, q = $('#q'), ql = $('#ql');
  let entries = null, hits = [], sel = 0;
  const load = () => entries || fetch(root + 'data/index.json').then(r => r.json())
    .then(rows => { entries = rows.map(([t, n, , lv, s, a]) => keyed({t, n, lv, s, a})); return entries; }).catch(() => (entries = []));
  const go = x => { if (x) location.href = `${root}c/${x.s}/`; };
  const close = () => { ql.hidden = true; q.setAttribute('aria-expanded', 'false'); q.removeAttribute('aria-activedescendant'); };
  const paint = () => {
    ql.innerHTML = hits.map((x, i) => `<li role="option" id="o${i}" aria-selected="${i === sel}" data-i="${i}"><span><span class="dot ${esc(x.lv)}" aria-hidden="true"></span> ${esc(x.n)}</span><b>${esc(x.t)}</b><span class="sr">, ${LV[x.lv] || ''}</span></li>`).join('')
      || '<li class="empty" role="option" id="o0" aria-disabled="true" aria-selected="false">No Tickmark page matches that name or ticker. Search reads current SEC names and tickers, so former names such as Google or Facebook are not matched.</li>';
    ql.hidden = false; q.setAttribute('aria-expanded', 'true'); q.setAttribute('aria-activedescendant', 'o' + sel);
  };
  q.addEventListener('input', async () => {
    const s = norm(q.value); sel = 0;
    if (!q.value.trim()) return close();
    const all = s ? await load() : [], r = [];  // only punctuation: nothing can match
    for (const x of all) { const k = rank(x, s); if (k < 9) r.push([k, x]); }
    hits = r.sort((a, b) => a[0] - b[0]).slice(0, 12).map(h => h[1]);
    if (norm(q.value) === s) paint();
  });
  q.addEventListener('focus', load, {once: true});
  q.addEventListener('keydown', e => {
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && hits.length) { e.preventDefault(); sel = (sel + (e.key === 'ArrowDown' ? 1 : -1) + hits.length) % hits.length; paint(); }
    else if (e.key === 'Enter') { e.preventDefault(); go(hits[sel]); }
    else if (e.key === 'Escape') { e.preventDefault(); close(); }  // one press: the browser would also clear the box
  });
  ql.addEventListener('mousedown', e => { const li = e.target.closest('li[data-i]'); if (li) { e.preventDefault(); go(hits[+li.dataset.i]); } });
  q.addEventListener('blur', () => setTimeout(close, 100));
}

// Ranking pages: load every scored company from one JSON, then sort and filter in the browser.
const box = $('[data-screen]');
if (box) {
  const tbody = $('#rows'), count = $('#count'), filter = $('#filter'), lvl = $('#lvl');
  let sortK = box.dataset.key, desc = box.dataset.desc === '1', rows = [];
  const draw = () => {
    const s = filter.value.trim().toLowerCase(), l = lvl.value;
    const view = rows.filter(r => r[sortK] != null && (!l || r.lv === l) && (!s || r.t.toLowerCase().includes(s) || r.n.toLowerCase().includes(s)));
    // An Altman Z'' below −100 means nothing (total assets near zero): those rows go last, as on the static page.
    const low = r => sortK === 'z' && r.z < -100;
    view.sort((a, b) => { const x = a[sortK], y = b[sortK]; return low(a) - low(b) || (typeof x === 'string' ? x.localeCompare(y) : x - y) * (desc ? -1 : 1) || a.n.localeCompare(b.n); });
    tbody.innerHTML = view.map((r, i) => `<tr><td>${i + 1}</td><th scope="row"><a href="../../c/${esc(r.s)}/">${esc(r.n)}</a></th>${[esc(r.t), fy(r.end), num(r.m), r.z != null && r.z < -100 ? 'below −100' : num(r.z), num(r.f, 0), num(r.cc), pct(r.acc)].map(cell).join('')}</tr>`).join('');
    const n = `${view.length.toLocaleString()} compan${view.length === 1 ? 'y' : 'ies'}`;
    if (count.textContent !== n) count.textContent = n;  // a live region: speak only a change
    document.querySelectorAll('th[scope=col]').forEach(th => { const b = th.querySelector('button'); if (b && b.dataset.k === sortK) th.setAttribute('aria-sort', desc ? 'descending' : 'ascending'); else th.removeAttribute('aria-sort'); });
  };
  fetch(box.dataset.src).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(d => {
    rows = d.rows.map(r => Object.fromEntries(d.cols.map((c, i) => [c, r[i]])));
    filter.hidden = lvl.hidden = false;
    filter.addEventListener('input', draw); lvl.addEventListener('change', draw);
    document.querySelector('thead').addEventListener('click', e => {
      const b = e.target.closest('button[data-k]'); if (!b) return;
      if (b.dataset.k === sortK) desc = !desc; else { sortK = b.dataset.k; desc = false; }
      draw();
    });
    draw();
  }).catch(() => { count.textContent = 'The full list did not load; the first rows are shown. Reload to try again.'; });
}
}
