/* Lot 3 : performance et moteurs non SQL */
const isOther = () => ['redis', 'mongodb'].includes(current()?.cfg.kind);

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
addTool('Performance', guard(dashboard));

/* 13. Redis et MongoDB : mêmes écrans, commandes propres à chaque moteur */
const sqlOpen = openTable, sqlRisk = risk, sqlContext = context, baseFields = fields;
openTable = function (t) {
  if (!isOther()) return sqlOpen(t);
  const q = JSON.stringify(t.name);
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
  } else return sqlRisk(source, env);
};
context = function () {
  sqlContext();
  const other = isOther();
  for (const e of [$('#format'), $('#explain'), ...$$('[data-tx]')]) e.hidden = other;
  $('#sql').placeholder = current()?.cfg.kind === 'redis' ? 'Une commande Redis par ligne, ex. : GET ma_cle' : current()?.cfg.kind === 'mongodb' ? '{"find": "collection", "filter": {}, "limit": 100}' : 'Écrivez votre SQL ici…';
};
fields = function () {
  baseFields();
  const kind = form.kind.value;
  $('#dblabel').textContent = kind === 'sqlite' ? 'Fichier' : kind === 'redis' ? 'N° de base' : 'Base';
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
    out.value = chosen.length ? `claude mcp add sql-atelier -- ${path(info.python)}${info.script ? ' ' + path(info.script) : ''} ${chosen.map(b => '--allow ' + q(b.value)).join(' ')}` : 'Cochez au moins une connexion.';
  };
  boxes.forEach(b => b.onchange = draw); draw();
  modal('Serveur MCP (lecture seule)',
    el('p', {textContent:info.names.length ? 'Connexions que l’assistant pourra lire :' : 'Aucune connexion SQL enregistrée. Connectez-vous avec « Enregistrer » coché, puis revenez ici.'}),
    ...boxes.map(b => el('label', {className:'check'}, b, ' ' + b.value)), out,
    el('p', {textContent:'Collez la commande dans un terminal. Si la base a un mot de passe, définissez SQL_ATELIER_PASSWORD.'}),
    el('p', {className:'actions'}, el('button', {textContent:'Copier', onclick:() => copy(out.value)}), closeButton()));
}
addTool('MCP', guard(mcpHelp));
