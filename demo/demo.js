/* Drishti demo shim. Loaded before the dashboard's own script on GitHub Pages.
 * It answers the dashboard's /api/* calls from demo/fixtures.json and replays two scripted PM + crew runs.
 * Nothing runs and nothing leaves the page; all names and numbers in the runs are synthetic. */
(() => {
  const realFetch = window.fetch.bind(window);
  const FIXTURES = realFetch(new URL('fixtures.json', document.currentScript.src)).then(r => r.json());
  const SPEED = Number(new URLSearchParams(location.search).get('speed')) || 1;   // ?speed=3 plays faster
  const json = (obj, status = 200) => new Response(JSON.stringify(obj), {status, headers: {'content-type': 'application/json'}});
  const text = (s, status = 200) => new Response(s, {status, headers: {'content-type': 'text/plain'}});
  const sleep = ms => new Promise(r => setTimeout(r, ms / SPEED));
  const now = () => Date.now() / 1000;

  const RUNS = {};
  let F = null, seq = 0, directives = null;

  const newRun = (id, title, kind, project) => ({id, title, created: now(), status: 'idle', project: project || null, tasks: [], pending: null,
    rounds: 0, kind, messages: [], pm_busy: false, hours: 0, gpu_build: false, gate: null});
  const push = (r, from, kind, text, data = null) => r.messages.push({i: r.messages.length, ts: now(), from, kind, text, data});

  function agents(r) {
    return F.roster.map(role => {
      const mine = r.tasks.filter(t => t.role === role.key);
      const pick = s => mine.find(t => t.status === s);
      const t = pick('running') || pick('needs_ok') || pick('asking');
      let state = 'idle', task = null;
      if (pick('running')) { state = 'working'; task = t; }
      else if (t) { state = 'waiting'; task = t; }
      else if (mine.length && mine.every(x => x.status === 'done')) { state = 'done'; task = mine[mine.length - 1]; }
      else if (mine.some(x => x.status === 'pending')) state = 'queued';
      return {key: role.key, name: role.name, engine: role.engine, mode: role.mode, state, task};
    });
  }

  function snapshot(id, since) {
    const r = RUNS[id]; if (!r) return null;
    return {id: r.id, title: r.title, created: r.created, status: r.status, project: r.project, tasks: r.tasks, pending: r.pending,
      rounds: r.rounds, kind: r.kind, messages: r.messages.slice(since), total: r.messages.length, agents: agents(r),
      pm_busy: r.pm_busy, hours: Math.round(r.hours * 10) / 10, engines: F.engines, gpu_build: r.gpu_build};
  }

  function apply(r, s) {
    for (const m of [].concat(s.msg || [])) push(r, m.from, m.kind, m.text, m.data || null);
    if (s.tasks) r.tasks = s.tasks.map(t => ({...t}));
    for (const p of [].concat(s.task || [])) {
      const t = r.tasks.find(x => x.id === p.id); if (!t) continue;
      if (p.status === 'running' && t.status !== 'running') t.started = now();
      Object.assign(t, p);
    }
    for (const k of ['pending', 'pm_busy', 'status', 'hours', 'gpu_build']) if (k in s) r[k] = s[k];
  }

  async function play(r, steps) {
    for (const s of steps) {
      if (s.delay) await sleep(s.delay);
      if (s.gate) await new Promise(res => {
        r.gate = res;
        setTimeout(() => { if (r.gate === res) { r.gate = null; push(r, 'system', 'text', 'Demo: no answer received, continuing with the recommended choice.'); res(); } }, s.auto_ms / SPEED);
      });
      apply(r, s);
    }
  }

  function classify(t) {
    if (/\bgpu|vram\b/i.test(t)) return 'gpu';
    if (/priorit/i.test(t)) return 'priorities';
    if (/what can run|both (deepx|npu)/i.test(t)) return 'both';
    if (/drop|frames|gate pipeline|incident|latency/i.test(t)) return 'triage';
    if (/retrain|ppe|compile|benchmark|train|yolo|detector|deepx|sima|npu/i.test(t)) return 'ppe';
    return 'fallback';
  }

  async function send(body) {
    const {run_id: rid, text} = body, cur = rid && RUNS[rid];
    if (cur && cur.kind !== 'home') {
      push(cur, 'user', 'text', text);
      if (cur.gate) { const g = cur.gate; cur.gate = null; g(); }
      else push(cur, 'pm', 'text', 'Noted. This is a recorded demo, so the crew keeps to its script and I cannot change the plan mid-run.');
      return {run_id: cur.id, inline: false};
    }
    const intent = classify(text);
    if (intent === 'ppe' || intent === 'triage') {
      const sc = F.scenarios[intent], id = `demo-${++seq}`, r = RUNS[id] = newRun(id, sc.title, 'run', sc.project);
      push(r, 'user', 'text', text); play(r, sc.steps);
      return {run_id: id, inline: false};
    }
    const home = RUNS.home; push(home, 'user', 'text', text);
    push(home, 'pm', 'text', F.quick[intent], {tier: intent === 'both' ? 2 : 1});
    return {run_id: 'home', inline: true};
  }

  function hub() {
    const runs = Object.values(RUNS).sort((a, b) => (a.kind === 'home' ? -1 : b.kind === 'home' ? 1 : b.created - a.created));
    return {roster: F.roster, runs: runs.map(r => ({id: r.id, title: r.title, created: r.created, status: r.status, kind: r.kind,
      waiting: !!r.pending, tasks: r.tasks.length, done: r.tasks.filter(t => t.status === 'done').length})),
      projects: {}, skills: F.skills.length, engines: F.engines};
  }

  function state() {
    const s = JSON.parse(JSON.stringify(F.state)), t = new Date();
    const next = (h, m, dow) => { const d = new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth(), t.getUTCDate(), h, m)); do d.setUTCDate(d.getUTCDate() + 1); while (dow != null && d.getUTCDay() !== dow); return d.toISOString(); };
    s.now = t.toISOString();
    s.schedule[0].next = next(6, 30); s.schedule[1].next = next(18, 0, 4);
    const building = Object.values(RUNS).some(r => r.gpu_build), g = s.gpu[0], j = () => Math.random() * 6 - 3;
    g.util = building ? 96 + j() / 3 : Math.max(8, 31 + j() * 2); g.mem_used = building ? 5400 : 3380; g.temp = building ? 78 : 61;
    if (building) s.ollama.loaded = [];
    s.directives = directives; return s;
  }

  window.fetch = async (url, opts = {}) => {
    const u = new URL(typeof url === 'string' ? url : url.url, location.href);
    if (!u.pathname.includes('/api/')) return realFetch(url, opts);
    if (!F) { F = await FIXTURES; directives = F.state.directives; RUNS.home = newRun('home', 'Quick chat', 'home'); }
    const p = u.pathname.slice(u.pathname.indexOf('/api/')), method = (opts.method || 'GET').toUpperCase();
    const body = opts.body ? JSON.parse(opts.body) : {};
    let m;
    if (p === '/api/state') return json(state());
    if (p === '/api/hub') return json(hub());
    if (p === '/api/hub/skills') return json(F.skills);
    if (p === '/api/hub/send') return json(await send(body));
    if ((m = p.match(/^\/api\/hub\/runs\/([^/]+)\/cancel$/))) return json(snapshot(m[1], 0) || {});
    if ((m = p.match(/^\/api\/hub\/runs\/([^/]+)$/))) { const s = snapshot(m[1], Number(u.searchParams.get('since') || 0)); return s ? json(s) : json({detail: 'no such run'}, 404); }
    if (p === '/api/directives' && method === 'POST') { directives = directives.concat({line: 100 + directives.length, done: false, text: String(body.text || '').slice(0, 200)}); return json(directives); }
    if ((m = p.match(/^\/api\/directives\/toggle\/(\d+)$/))) { directives = directives.map(d => d.line === Number(m[1]) ? {...d, done: !d.done} : d); return json(directives); }
    if (p === '/api/report') return text(F.reports[u.searchParams.get('path')] || 'Not part of the demo.');
    return json({detail: 'Not available in the demo'}, 404);
  };

  document.addEventListener('DOMContentLoaded', () => {
    document.title = 'Drishti · demo';
    const b = document.createElement('a');
    b.href = 'https://github.com/rafi0020/Drishti'; b.target = '_blank'; b.rel = 'noopener';
    b.textContent = 'Demo · scripted replay with synthetic data · source on GitHub';
    b.style.cssText = 'position:fixed;right:12px;bottom:10px;z-index:99;font:11px/1.3 system-ui,sans-serif;color:#cfd6ff;background:rgba(20,24,44,.92);border:1px solid #39407a;border-radius:999px;padding:6px 12px;text-decoration:none';
    document.body.appendChild(b);
  });
})();
