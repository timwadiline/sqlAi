/* Lot 3 : performance et moteurs non SQL */
const SEARCH = ['opensearch', 'elasticsearch'], NOT_SQL = ['redis', 'mongodb', ...SEARCH];
const isOther = () => NOT_SQL.includes(current()?.cfg.kind);

/* 11. Tableau de bord */
async function dashboard() {
  const id = need(); if (!id) return;
  const body = el('div', {style:'overflow:auto;max-height:65vh;width:85vw'}), auto = el('input', {type:'checkbox'});
  const load = async () => {
    const sections = await api('activity', {id});
    body.replaceChildren(...sections.map(s => {
      const canKill = s.title === 'Requêtes en cours' && s.columns[0] === 'id';
      return el('div', {}, el('h4', {textContent:s.title}), s.rows.length ? el('table', {},
        el('thead', {}, el('tr', {}, ...s.columns.map(c => el('th', {textContent:c})), ...(canKill ? [el('th')] : []))),
        el('tbody', {}, ...s.rows.map(r => el('tr', {}, ...r.map(v => el('td', {textContent:v ?? 'NULL', title:String(v)})),
          ...(canKill ? [el('td', {}, el('button', {textContent:'Arrêter', onclick:guard(async () => { if (await uiConfirm('Arrêter la requête ' + r[0] + ' ?')) { await api('kill', {id, query:r[0]}); await load(); } })}))] : [])))))
        : el('div', {className:'empty', textContent:'Rien à signaler.'}));
    }));
  };
  await load();
  const d = modal('Performance : ' + current().cfg.name, body, el('p', {className:'actions'}, el('label', {className:'check'}, auto, ' Toutes les 5 s'), el('button', {textContent:'Actualiser', onclick:guard(load)}), closeButton()));
  d.style.width = 'auto';
  const timer = setInterval(() => { if (!d.isConnected) return clearInterval(timer); if (auto.checked) load().catch(() => auto.checked = false); }, 5000);
}
addTool('Performance', guard(dashboard), [...SQL_ENGINES, 'redis', 'mongodb', 'opensearch', 'elasticsearch']);

/* Diagnostic : connexions, problèmes, suggestions */
async function diagnostic() {
  const id = need(); if (!id) return;
  const body = el('div', {style:'overflow:auto;max-height:65vh;width:80vw;max-width:900px'});
  let d;
  const colors = {critique:'#dc2626', attention:'#d97706', info:'var(--accent)'};
  const load = async () => {
    const r = await api('diagnose', {id});
    const cards = r.findings.map(f => el('div', {style:`border:1px solid var(--line);border-left:4px solid ${colors[f.level]};border-radius:8px;padding:8px 12px;margin:8px 0`},
      el('b', {textContent:f.level.toUpperCase() + ' · ' + f.title}), el('div', {textContent:f.detail}), el('div', {textContent:'→ ' + f.advice, style:'color:var(--dim)'}),
      ...(f.sql ? [el('code', {textContent:f.sql, style:'display:block;margin:6px 0;white-space:pre-wrap'}),
        el('button', {textContent:'Mettre dans un onglet', onclick:() => { d.close(); addTab(f.sql, 'Diagnostic'); say('Relisez le SQL avant de l’exécuter'); }})] : [])));
    const tables = r.tables.map(t => el('div', {}, el('h4', {textContent:t.title}), el('table', {},
      el('thead', {}, el('tr', {}, ...t.columns.map(c => el('th', {textContent:c})))),
      el('tbody', {}, ...t.rows.map(row => el('tr', {}, ...row.map(v => el('td', {textContent:v ?? 'NULL'}))))))));
    body.replaceChildren(el('h4', {textContent:r.findings.length ? `${r.findings.length} point(s) à examiner` : 'Aucun problème détecté par ces vérifications'}), ...cards, ...tables,
      ...(r.skipped.length ? [el('p', {textContent:'Vérifications impossibles : ' + r.skipped.join(' | '), style:'color:var(--dim)'})] : []));
  };
  await load();
  d = modal('Diagnostic : ' + current().cfg.name, body, el('small', {textContent:'Photo à un instant donné. Les suggestions sont des pistes à vérifier ; rien n’est appliqué automatiquement.', style:'color:var(--dim)'}),
    el('p', {className:'actions'}, el('button', {textContent:'Actualiser', onclick:guard(load)}), closeButton()));
  d.style.width = 'auto';
}
addTool('Diagnostic', guard(diagnostic), SQL_ENGINES);

/* 13. Redis et MongoDB : mêmes écrans, commandes propres à chaque moteur */
const sqlOpen = openTable, sqlRisk = risk, sqlContext = context, baseFields = fields;
openTable = function (t) {
  if (!isOther()) return sqlOpen(t);
  const q = JSON.stringify(t.name);
  if (SEARCH.includes(current().cfg.kind)) { addTab(`GET /${t.name}/_search\n{"size": 100}`, t.name); return run(); }
  const command = current().cfg.kind === 'mongodb' ? `{"find": ${q}, "limit": 100}`
    : ({string:`GET ${q}`, hash:`HGETALL ${q}`, list:`LRANGE ${q} 0 99`, set:`SMEMBERS ${q}`, zset:`ZRANGE ${q} 0 99 WITHSCORES`, stream:`XRANGE ${q} - + COUNT 100`}[t.type] || `TYPE ${q}`);
  addTab(command, t.name); run();
};
risk = function (source, env) {
  const kind = current()?.cfg.kind;
  if (kind === 'redis') {
    if (/^\s*(flushall|flushdb|del|unlink)\b/im.test(source)) return 'Cette commande supprime des données.';
    if (env === 'prod' && /^\s*(set|hset|lpush|rpush|sadd|zadd|expire|rename|config|xadd|incr|decr)/im.test(source)) return 'Écriture sur une base de PRODUCTION.';
  } else if (kind === 'mongodb') {
    if (/^\s*\{\s*"(drop|dropDatabase|delete|findAndModify)"/.test(source)) return 'Cette commande supprime des données.';
    if (env === 'prod' && !/^\s*\{\s*"(find|count|distinct|listCollections)"/.test(source)) return 'Commande potentiellement en écriture sur la PRODUCTION.';
  } else if (SEARCH.includes(kind)) {
    if (/^\s*(delete\s+(?!from\b)\S|post\s+\S*_delete_by_query)/im.test(source) || /^\s*\{\s*"delete"\s*:/m.test(source)) return 'Cette requête supprime des données ou des index.';
    const writes = [...source.matchAll(/^\s*(put|post)\s+(\S+)/gim)].some(m => m[1].toLowerCase() === 'put' || !/(_search|_count|_msearch|_mget|_sql|_ppl|_analyze)(\/|\?|$)/.test(m[2]) || /\/_(doc|create|update)\//.test(m[2]));
    if (env === 'prod' && writes) return 'Écriture sur un cluster de PRODUCTION.';
  } else return sqlRisk(source, env);
};
context = function () {
  sqlContext();
  const other = isOther();
  for (const e of [$('#format'), $('#explain'), ...$$('[data-tx]')]) e.hidden = other;
  $('#sql').placeholder = SEARCH.includes(current()?.cfg.kind) ? 'GET /mon-index/_search puis le JSON, ou SELECT * FROM "mon-index" LIMIT 10' : current()?.cfg.kind === 'redis' ? 'Une commande Redis par ligne, ex. : GET ma_cle' : current()?.cfg.kind === 'mongodb' ? '{"find": "collection", "filter": {}, "limit": 100}' : 'Écrivez votre SQL ici…';
};
fields = function () {
  baseFields();
  const kind = form.kind.value;
  $('#dblabel').textContent = kind === 'sqlite' ? 'Fichier' : kind === 'redis' ? 'N° de base' : SEARCH.includes(kind) ? 'Filtre d’index' : 'Base';
  $$('.search').forEach(e => e.hidden = !SEARCH.includes(kind));
  const ssh = form.querySelector('details.net');
  ssh.hidden = kind === 'sqlite' || NOT_SQL.includes(kind);
  if (ssh.hidden) form.elements.ssh_host.value = '';  // sinon refus pour un champ invisible
  form.database.placeholder = SEARCH.includes(kind) ? 'facultatif, ex. : logs-*' : '';
};
form.kind.onchange = fields;
context();

/* 12. MCP : commande prête à copier */
async function mcpHelp() {
  const info = await api('mcp_info'), q = s => '"' + String(s).replace(/(["\\$`])/g, '\\$1') + '"';
  const boxes = info.names.map(n => el('input', {type:'checkbox', value:n}));
  const out = el('textarea', {readOnly:true, rows:4, style:'width:100%;font:12px ui-monospace,monospace'});
  const draw = () => {
    const chosen = boxes.filter(b => b.checked);
    // Sous Windows, les barres obliques inverses d'un chemin ne doivent pas être doublées.
    const path = p => navigator.platform.startsWith('Win') ? '"' + p + '"' : q(p);
    out.value = chosen.length ? `claude mcp add sqlai -- ${path(info.python)}${info.script ? ' ' + path(info.script) : ''} ${chosen.map(b => '--allow ' + q(b.value)).join(' ')}` : 'Cochez au moins une connexion.';
  };
  boxes.forEach(b => b.onchange = draw); draw();
  modal('Serveur MCP (lecture seule)',
    el('p', {textContent:info.names.length ? 'Connexions que l’assistant pourra lire :' : 'Aucune connexion SQL enregistrée. Connectez-vous avec « Enregistrer » coché, puis revenez ici.'}),
    ...boxes.map(b => el('label', {className:'check'}, b, ' ' + b.value)), out,
    el('p', {textContent:'Collez la commande dans un terminal. Si la base a un mot de passe, définissez SQLAI_PASSWORD.'}),
    el('p', {className:'actions'}, el('button', {textContent:'Copier', onclick:() => copy(out.value)}), closeButton()));
}
addTool('MCP', guard(mcpHelp));

/* Navigation par les clés étrangères, dans les tables ouvertes avec « Ouvrir » */
async function linksOf(c, id) {
  if (!c.links || c.linksFor !== c.schema) { c.linksFor = c.schema; c.links = api('relations', {id}).catch(() => []); }
  return c.links;
}
function literal(kind, value) {
  if (typeof value === 'number') return String(value);
  let text = String(value).replaceAll("'", "''");
  if (kind === 'mysql') text = text.replaceAll('\\', '\\\\');
  return "'" + text + "'";
}
function follow(id, link, value) {
  const c = conns.get(id), target = c.schema.find(t => t.schema === link.ref_schema && t.name === link.ref_table);
  const column = link.ref_column || target?.columns.find(x => x.pk)?.name;
  if (!target || !column || running) return;
  $('#conns').value = id; context();
  addTab('', target.name + ' = ' + String(value).slice(0, 20));
  tabs[active].table = {id, table:target, page:0, where:`${quote(c.cfg.kind, column)} = ${literal(c.cfg.kind, value)}`};
  browse(0);
}
const gridWithoutLinks = grid;
grid = function (res, rows) {
  gridWithoutLinks(res, rows);
  const src = tabs[active].table && tabs[active].data?.source, c = src && conns.get(src.id), body = $('#out tbody');
  if (!c || NOT_SQL.includes(c.cfg.kind)) return;
  linksOf(c, src.id).then(links => {
    if (!body.isConnected) return;
    const mine = links.filter(l => l.schema === src.table.schema && l.table === src.table.name);
    res.columns.forEach((name, i) => {
      const link = mine.find(l => l.column === name); if (!link) return;
      [...body.rows].forEach((tr, n) => {
        const value = rows[n][i]; if (value === null) return;
        tr.cells[i + 1].append(el('button', {className:'fk', textContent:'↗', title:'Voir dans ' + link.ref_table, onclick:e => { e.stopPropagation(); follow(src.id, link, value); }, ondblclick:e => e.stopPropagation()}));
      });
    });
  });
};
document.head.append(el('style', {textContent:'.fk{border:0;background:none;padding:0 0 0 8px;color:var(--accent);line-height:1}'}));
