/* Lot 5 : copier, documenter, écritures vérifiées (la comparaison est dans lot6.js) */
const sqlConnections = () => [...conns].filter(([, c]) => ['sqlite', 'postgresql', 'mysql'].includes(c.cfg.kind));
const connectionSelect = (list, chosen) => el('select', {}, ...list.map(([id, c]) => new Option(`${c.cfg.name} (${c.cfg.env || 'local'})`, id, false, id === chosen)));
function needTwo() {
  const list = sqlConnections();
  if (list.length < 2) throw new Error('Ouvrez deux connexions SQL (bouton « + Connexion »), puis recommencez.');
  return list;
}

/* Exporter une comparaison : Excel, CSV, rapport HTML (imprimable en PDF) et, pour les structures, le script */
function exportBar() {
  const bar = el('div', {className:'row', hidden:true, style:'flex-wrap:wrap;margin-top:8px'});
  // report : {name, title, notes, columns, rows, sections:[[titre, colonnes, lignes]], script}
  bar.offer = report => {
    bar.hidden = !report;
    if (!report) return bar.replaceChildren();
    const now = new Date(), day = new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    const file = ext => `${report.name} ${day}`.replace(/[^\p{L}\p{N} ._-]+/gu, '-') + '.' + ext;
    const button = (label, action) => el('button', {textContent:label, onclick:guard(action)});
    bar.replaceChildren(el('span', {textContent:'Exporter :'}),
      button('Excel', async () => {
        const {data} = await api('xlsx', {columns:report.columns, rows:report.rows});
        await download(file('xlsx'), new Blob([Uint8Array.from(atob(data), ch => ch.charCodeAt(0))]));
      }),
      button('CSV', () => download(file('csv'), '\ufeff' + [report.columns, ...report.rows].map(r => r.map(csvCell).join(',')).join('\r\n'), 'text/csv')),
      button('Rapport HTML', () => download(file('html'), htmlReport(report, now), 'text/html')),
      ...(report.script ? [button('Script SQL', () => download(file('sql'), report.script, 'application/sql'))] : []));
  };
  return bar;
}
// Tout passe par textContent : les noms et les données des bases ne peuvent pas injecter de HTML.
function htmlReport({title, notes, sections, script}, now) {
  const row = (tag, values) => el('tr', {}, ...values.map(v => el(tag, {textContent:v === null || v === undefined ? 'NULL' : String(v)})));
  const body = el('body', {}, el('h1', {textContent:title}), el('p', {textContent:'Le ' + now.toLocaleString('fr-FR')}), ...notes.map(n => el('p', {textContent:n})),
    ...sections.flatMap(([heading, columns, rows]) => [el('h2', {textContent:`${heading} : ${rows.length}`}),
      ...(rows.length ? [el('table', {}, el('thead', {}, row('th', columns)), el('tbody', {}, ...rows.map(r => row('td', r))))] : [])]),
    ...(script ? [el('h2', {textContent:'Script proposé (à relire)'}), el('pre', {textContent:script})] : []));
  const head = el('head', {}, el('meta'), el('title', {textContent:title}), el('style', {textContent:'body{font:14px system-ui,sans-serif;margin:24px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccc;padding:4px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#f2f2f7}pre{background:#f6f6f9;padding:12px;white-space:pre-wrap}@media print{body{margin:0}tr{break-inside:avoid}}'}));
  head.firstChild.setAttribute('charset', 'utf-8');
  return '<!doctype html>\n<html lang="fr">' + head.outerHTML + body.outerHTML + '</html>';
}

/* Copier une table vers une autre connexion */
function copyTable() {
  const id = need(); if (!id) return;
  const list = sqlConnections(), source = conns.get(id);
  if (!list.some(([i]) => i === id)) throw new Error('Disponible pour SQLite, PostgreSQL et MySQL/MariaDB.');
  const tables = source.schema || [];
  if (!tables.length) throw new Error('Aucune table.');
  const table = el('select', {}, ...tables.map((t, i) => new Option((source.cfg.kind === 'sqlite' ? '' : t.schema + '.') + t.name, i)));
  const target = connectionSelect(list, list.find(([i]) => i !== id)?.[0] || id), name = el('input', {value:tables[0].name});
  const create = el('input', {type:'checkbox', checked:true}), info = el('div', {style:'white-space:pre-wrap;margin:8px 0'});
  table.onchange = () => name.value = tables[table.value].name;
  const go = el('button', {className:'primary', textContent:'Copier', onclick:async () => {
    const t = tables[table.value], destination = conns.get(target.value);
    if (!await uiConfirm(`Copier ${t.name} de « ${source.cfg.name} » vers ${name.value} sur « ${destination.cfg.name} »${destination.cfg.env === 'prod' ? ' (PRODUCTION)' : ''} ?`)) return;
    go.disabled = true; info.textContent = 'Copie en cours…';
    try {
      const r = await api('copy_table', {id, schema:t.schema, table:t.name, target:target.value, name:name.value, create:create.checked});
      info.textContent = `✓ ${r.count} ligne(s) copiée(s).${r.warning ? '\n' + r.warning : ''}`; loadSchema(target.value);
    } catch (e) { info.textContent = e.message; }
    go.disabled = false;
  }});
  modal('Copier une table depuis « ' + source.cfg.name + ' »', el('label', {}, 'Table', table), el('label', {}, 'Vers', target), el('label', {}, 'Nom à l’arrivée', name),
    el('label', {className:'check'}, create, ' Créer la table (sinon les lignes sont ajoutées)'),
    el('small', {textContent:'Jusqu’à 200 000 lignes, tout ou rien. Colonnes, types et clé primaire seulement : ni index, ni liens, ni valeurs par défaut. Entre deux moteurs, les types sont approchés.'}),
    info, el('p', {className:'actions'}, closeButton(), go));
}

/* Documentation de la base : descriptions gardées par connexion, et fournies à l'IA */
function documentation() {
  const id = need(); if (!id) return;
  const c = current(), schema = c.schema || [], notes = {...(read('descriptions', {})[c.cfg.name] || {})};
  if (!schema.length) throw new Error('Aucune table à décrire.');
  const inputs = new Map();
  const field = (key, placeholder) => { const i = el('input', {value:notes[key] || '', placeholder, style:'flex:1'}); inputs.set(key, i); return i; };
  const body = el('div', {style:'max-height:55vh;overflow:auto'}, ...schema.map(t => {
    const key = `${t.schema}.${t.name}`;
    return el('details', {open:schema.length <= 3}, el('summary', {textContent:key}),
      el('div', {className:'row', style:'margin:4px 0'}, field(key, 'À quoi sert cette table ?')),
      ...t.columns.map(col => el('div', {className:'row', style:'margin:2px 0 2px 16px'}, el('span', {textContent:col.name, style:'width:160px;overflow:hidden;text-overflow:ellipsis'}), field(`${key}.${col.name}`, col.type))));
  }));
  const info = el('div');
  const collect = () => Object.fromEntries([...inputs].map(([k, i]) => [k, i.value.trim()]).filter(([, v]) => v));
  const save = () => { write('descriptions', {...read('descriptions', {}), [c.cfg.name]:collect()}); info.textContent = '✓ Enregistré'; side(); };
  const suggest = el('button', {textContent:'✨ Proposer avec l’IA', hidden:!aiOn || !isSql(c.cfg.kind), onclick:async () => {
    suggest.disabled = true; info.textContent = 'Réflexion en cours…';
    try {
      const {answer} = await api('ai', {id, task:'document'});
      const proposed = JSON.parse(answer.match(/```(?:json)?\s*([\s\S]*?)```/)?.[1] || answer);
      let n = 0;
      for (const [key, value] of Object.entries(proposed)) { const i = inputs.get(key); if (i && !i.value && typeof value === 'string') { i.value = value; n++; } }
      info.textContent = `${n} proposition(s) dans les champs vides. Relisez, puis enregistrez.`;
    } catch (e) { info.textContent = e instanceof SyntaxError ? 'Réponse de l’IA illisible : réessayez.' : e.message; }
    suggest.disabled = false;
  }});
  const d = modal('Documentation : ' + c.cfg.name, body, info, el('p', {className:'actions'}, suggest,
    el('button', {textContent:'Exporter en Markdown', onclick:() => {
      const all = collect(), cell = v => String(v || '').replace(/\|/g, '\\|');
      download('documentation.md', `# ${c.cfg.name}\n\n` + schema.map(t => `## ${t.schema}.${t.name}\n\n${all[`${t.schema}.${t.name}`] || ''}\n\n| Colonne | Type | Description |\n|---|---|---|\n` + t.columns.map(col => `| ${cell(col.name)}${col.pk ? ' (clé)' : ''} | ${cell(col.type)} | ${cell(all[`${t.schema}.${t.name}.${col.name}`])} |`).join('\n')).join('\n\n'), 'text/markdown');
    }}), closeButton(), el('button', {className:'primary', textContent:'Enregistrer', onclick:save})));
  d.style.width = '720px';
}
const sideBeforeNotes = side;
side = function () {
  sideBeforeNotes();
  const c = current();
  if (view !== 'tables' || !c) return;
  const notes = read('descriptions', {})[c.cfg.name]; if (!notes) return;
  $$('#side details').forEach(d => {
    const summary = d.querySelector('summary'), name = summary.textContent.replace(/^[◫▦] /, '').replace(/Ouvrir$/, '');
    const t = (c.schema || []).find(t => `${t.schema}.${t.name}` === name || t.name === name);
    if (t) summary.title = notes[`${t.schema}.${t.name}`] || '';
  });
};

/* En production : exécuter dans une transaction, montrer le nombre de lignes, puis valider ou annuler */
runChecked = async function (id, sql, cfg) {
  if (cfg.env !== 'prod' || cfg.readonly || !['sqlite', 'postgresql', 'mysql'].includes(cfg.kind)) return false;
  if (ambiguous(sql, cfg.kind)) return false;  // confirmation ordinaire, texte envoyé tel quel
  const statements = splitStatements(sql).map(s => s.text);
  const bare = s => s.replace(LEX, (m, comment, str) => comment ? ' ' : str ? "''" : m).trim();
  if (!statements.length || !statements.every(s => /^(insert|update|delete|replace)\b/i.test(bare(s)) && !/\breturning\b/i.test(bare(s)))) return false;
  const tab = tabs[active];
  running = id; busy(true); say('Essai dans une transaction…');
  let handled = true;
  try {
    const r = await api('safe_begin', {id, statements});
    if (r.skipped) handled = false;
    else {
      const lines = statements.map((s, i) => `• ${bare(s).replace(/\s+/g, ' ').slice(0, 70)} → ${r.counts[i]} ligne(s)`);
      const unfiltered = statements.some(s => /^(update|delete)\b/i.test(bare(s)) && !/\bwhere\b/i.test(bare(s)));
      const commit = await ui(`PRODUCTION « ${cfg.name} » — rien n’est encore validé.\n\n${lines.join('\n')}${unfiltered ? '\n\n⚠ Sans WHERE : toute la table est touchée.' : ''}\n\nOK : valider (COMMIT). Annuler : ne rien changer.\nAnnulation automatique après ${r.seconds} s.`, undefined, true, true);
      await api('safe_end', {id, ticket:r.ticket, commit});
      tab.error = null; tab.index = 0;
      tab.data = commit ? {results:r.counts.map(n => ({columns:[], rows:[], affected:n})), ms:0} : null;
      running = null; busy(false); show();
      say(commit ? '✓ Modifications validées' : 'Annulé : rien n’a changé');
    }
  } catch (e) { tab.data = null; tab.error = e.message; running = null; busy(false); show(); }
  running = null; busy(false);
  return handled;
};

/* Bases d'exemple : « Démo » et sa version de test, en retard, pour essayer la comparaison */
const bDemo = el('button', {type:'button', textContent:'Essayer avec des bases d’exemple'});
$('#form h3').after(el('p', {}, bDemo));
bDemo.onclick = async () => {
  bDemo.disabled = true;
  try {
    const paths = await api('demo');
    let first = null;
    for (const [name, database, env] of [['Démo', paths.demo, 'local'], ['Démo test', paths['demo-test'], 'test']]) {
      let id = [...conns].find(([, c]) => c.cfg.database === database)?.[0];
      if (!id) {
        const cfg = {name, kind:'sqlite', database, env, color:ENV_COLORS[env]};
        ({id} = await api('connect', cfg));
        conns.set(id, {cfg}); $('#conns').append(new Option(name, id));
        await loadSchema(id);
      }
      first ||= id;
    }
    $('#dlg').close(); $('#conns').value = first; context(); show();
    say('Deux bases d’exemple ouvertes : essayez Outils > Comparer');
  } catch (e) { formStatus(e.message); }
  bDemo.disabled = false;
};

addTool('Comparer', () => {
  const d = modal('Comparer ou copier', el('p', {className:'row', style:'flex-wrap:wrap'},
    ...[['Deux structures', compareSchemas], ['Deux bases (données)', compareData], ['Deux résultats', compareResults], ['Copier une table', copyTable]].map(([label, fn]) =>
      el('button', {textContent:label, onclick:() => { d.close(); guard(fn)(); }}))), el('p', {className:'actions'}, closeButton()));
});
addTool('Documentation', guard(documentation), [...SQL_ENGINES, 'redshift', 'mongodb', 'opensearch', 'elasticsearch']);
(window.extraCommands ||= []).push(['Comparer deux structures', guard(() => compareSchemas())], ['Comparer les données de deux bases', guard(() => compareData())], ['Comparer deux résultats', guard(() => compareResults())], ['Copier une table vers une autre connexion', guard(copyTable)], ['Documentation de la base', guard(documentation)]);
