/* Lot 5 : comparer, copier, documenter, écritures vérifiées */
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

/* Comparer deux structures et préparer le script */
function diffSchemas(a, b, kind, bKind, sa = {indexes:[], foreign_keys:[]}, sb = {indexes:[], foreign_keys:[]}) {
  // MySQL : le « schéma » est le nom de la base, qui diffère souvent d'un environnement à l'autre.
  const single = s => new Set(s.map(t => t.schema)).size <= 1;
  const byName = kind === 'mysql' && single(a) && single(b), same = kind === bKind;
  const key = t => (byName ? '' : t.schema + '.') + t.name;
  const tables = s => new Map(s.filter(t => t.type === 'table').map(t => [key(t), t]));
  const left = tables(a), right = tables(b), lines = [], script = [], indexScript = [], linkScript = [];
  const full = t => (bKind === 'postgresql' ? quote(bKind, t.schema) + '.' : '') + quote(bKind, t.name);
  const q = n => quote(bKind, n), comment = sql => sql.split('\n').map(l => l.startsWith('--') ? l : '-- ' + l).join('\n');
  const of = (items, t) => items.filter(x => x.table === t.name && x.schema === t.schema);
  // Entre moteurs différents, les définitions ne se comparent pas : on s'en tient aux colonnes.
  const indexShape = i => `${i.unique}|${same ? i.signature : i.columns.join(',')}`;
  const linkShape = f => [f.columns, byName ? '' : f.ref_schema, f.ref_table, f.ref_columns, f.on_delete, f.on_update].join('|');
  const indexText = i => `${i.unique ? 'unique ' : ''}(${i.columns.join(', ')})`;
  const linkText = f => `(${f.columns.join(', ')}) → ${f.ref_table}(${f.ref_columns.join(', ')})${f.on_delete !== 'NO ACTION' ? ' ON DELETE ' + f.on_delete : ''}`;

  function objects(label, name, mine, theirs, shape, text, out) {
    const pool = [...theirs], missing = [];
    for (const x of mine) {  // à forme égale, le nom peut différer d'une base à l'autre
      let at = pool.findIndex(y => shape(y) === shape(x) && y.name === x.name);
      if (at < 0) at = pool.findIndex(y => shape(y) === shape(x));
      at < 0 ? missing.push(x) : pool.splice(at, 1);
    }
    for (const x of missing) {
      const at = x.name ? pool.findIndex(y => y.name === x.name) : -1;
      if (at < 0) {
        lines.push([`${label} absent${label === 'Clé étrangère' ? 'e' : ''} de B`, `${name} · ${x.name || text(x)}`, text(x)]);
        out.push(x.create);
      } else {
        const [y] = pool.splice(at, 1);
        lines.push([`${label} différent${label === 'Clé étrangère' ? 'e' : ''}`, `${name} · ${x.name}`, `A : ${text(x)} · B : ${text(y)}`]);
        out.push(`-- ${x.name} existe avec une autre définition : retirez-le avant de le recréer.\n${comment(y.drop)}\n${comment(x.create)}`);
      }
    }
    for (const y of pool) {
      lines.push([`${label} en trop dans B`, `${name} · ${y.name || text(y)}`, text(y)]);
      out.push(comment(y.drop));
    }
  }

  for (const [name, t] of left) {
    const other = right.get(name);
    if (!other) {
      lines.push(['Table absente de B', name, '']);
      const keys = t.columns.filter(c => c.pk).map(c => q(c.name));
      // SQLite ne sait pas ajouter un lien après coup : il est écrit dans la création.
      const inline = bKind === 'sqlite' && same ? of(sa.foreign_keys, t).map(f => f.clause) : [];
      script.push(`CREATE TABLE ${full(t)} (\n  ${[...t.columns.map(c => `${q(c.name)} ${c.type || ''}`.trim()), ...(keys.length ? [`PRIMARY KEY (${keys.join(', ')})`] : []), ...inline].join(',\n  ')}\n);`);
      for (const i of of(sa.indexes, t)) { lines.push(['Index absent de B', `${name} · ${i.name}`, indexText(i)]); indexScript.push(i.create); }
      for (const f of of(sa.foreign_keys, t)) { lines.push(['Clé étrangère absente de B', `${name} · ${f.name || linkText(f)}`, linkText(f)]); if (!inline.length) linkScript.push(f.create); }
      continue;
    }
    const theirs = new Map(other.columns.map(c => [c.name, c])), mine = new Set(t.columns.map(c => c.name));
    for (const c of t.columns) {
      const d = theirs.get(c.name);
      if (!d) {
        lines.push(['Colonne absente de B', `${name}.${c.name}`, c.type]);
        script.push(`ALTER TABLE ${full(other)} ADD COLUMN ${q(c.name)} ${c.type || ''};`);
      } else if ((c.type || '').toLowerCase() !== (d.type || '').toLowerCase()) {
        lines.push(['Type différent', `${name}.${c.name}`, `A : ${c.type} · B : ${d.type}`]);
        script.push(`-- Type à revoir : ${other.name}.${c.name} est « ${d.type} », « ${c.type} » dans la référence.`);
      }
      if (d && !!c.pk !== !!d.pk) lines.push(['Clé primaire différente', `${name}.${c.name}`, `A : ${c.pk ? 'oui' : 'non'} · B : ${d.pk ? 'oui' : 'non'}`]);
    }
    for (const d of other.columns) if (!mine.has(d.name)) {
      lines.push(['Colonne en trop dans B', `${name}.${d.name}`, d.type]);
      script.push(`-- ALTER TABLE ${full(other)} DROP COLUMN ${q(d.name)};  -- détruit les données`);
    }
    objects('Index', name, of(sa.indexes, t), of(sb.indexes, other), indexShape, indexText, indexScript);
    objects('Clé étrangère', name, of(sa.foreign_keys, t), of(sb.foreign_keys, other), linkShape, linkText, linkScript);
  }
  for (const [name, t] of right) if (!left.has(name)) {
    lines.push(['Table en trop dans B', name, '']);
    script.push(`-- DROP TABLE ${full(t)};  -- détruit les données`);
  }
  // Tables et colonnes d'abord, puis les index, puis les liens qui en ont besoin.
  return {lines, script:[...script, ...indexScript, ...linkScript].join('\n')};
}
// Une requête à la fois par connexion ; les deux bases sont lues en parallèle.
async function readStructure(id) {
  const schema = await api('schema', {id}), structure = await api('structure', {id});
  return [structure.database ? schema.filter(t => t.schema === structure.database) : schema, structure];
}
function compareSchemas() {
  const list = needTwo(), first = connectionSelect(list, $('#conns').value), second = connectionSelect(list, list.find(([id]) => id !== first.value)[0]);
  const out = el('div', {style:'max-height:50vh;overflow:auto;margin-top:8px'}), use = el('button', {textContent:'Script dans un onglet', hidden:true}), exports = exportBar();
  first.onchange = second.onchange = () => { exports.offer(null); out.replaceChildren(); use.hidden = true; };  // ne pas exporter l'ancienne comparaison
  const d = modal('Comparer deux structures', el('label', {}, 'A : référence', first), el('label', {}, 'B : à mettre à jour', second),
    el('small', {textContent:'Compare tables, colonnes, types, clés primaires, index et clés étrangères. Pas les vues, valeurs par défaut, NOT NULL ni contraintes CHECK.'}), out, exports,
    el('p', {className:'actions'}, closeButton(), use, el('button', {className:'primary', textContent:'Comparer', onclick:guard(async () => {
      if (first.value === second.value) throw new Error('Choisissez deux connexions différentes.');
      exports.offer(null);
      const [[a, sa], [b, sb]] = await Promise.all([first.value, second.value].map(readStructure));
      const A = conns.get(first.value).cfg, B = conns.get(second.value).cfg, {lines, script} = diffSchemas(a, b, A.kind, B.kind, sa, sb);
      out.replaceChildren(!lines.length ? el('p', {textContent:'✓ Structures identiques sur les points comparés.'}) : el('table', {},
        el('thead', {}, el('tr', {}, ...['Différence', 'Objet', 'Détail'].map(t => el('th', {textContent:t})))),
        el('tbody', {}, ...lines.map(l => el('tr', {}, ...l.map(v => el('td', {textContent:v, title:v})))))));
      use.hidden = !script || A.kind !== B.kind;
      if (A.kind !== B.kind) out.append(el('p', {textContent:'Moteurs différents : pas de script.'}));
      const migration = `-- À exécuter sur « ${B.name} » (B) pour se rapprocher de « ${A.name} » (A). Relisez chaque ligne.\n${script}`;
      const columns = ['Différence', 'Objet', 'Détail'];
      exports.offer({name:`structures ${A.name} - ${B.name}`, title:`Comparaison de structures : ${A.name} et ${B.name}`,
        notes:[`A (référence) : ${A.name} (${A.env || 'local'}, ${A.kind}) · B : ${B.name} (${B.env || 'local'}, ${B.kind})`,
          'Comparés : tables, colonnes, types, clés primaires, index et clés étrangères. Pas les vues, valeurs par défaut, NOT NULL ni contraintes CHECK.',
          ...(lines.length ? [] : ['Structures identiques sur les points comparés.'])],
        columns, rows:lines, sections:[['Différences', columns, lines]], script:script && A.kind === B.kind ? migration : ''});
      use.onclick = () => {
        d.close(); $('#conns').value = second.value; context(); show();
        addTab(migration, 'Migration');
        say('Connexion active : ' + B.name);
      };
    })})));
  d.style.width = '720px';
}

/* Comparer le résultat d'une même lecture sur deux connexions */
function diffRows(a, b) {
  const columns = a.columns.filter(c => b.columns.includes(c));
  const pick = r => row => JSON.stringify(columns.map(c => row[r.columns.indexOf(c)]));
  const count = new Map();
  for (const k of b.rows.map(pick(b))) count.set(k, (count.get(k) || 0) + 1);
  const onlyA = [];
  for (const k of a.rows.map(pick(a))) count.get(k) ? count.set(k, count.get(k) - 1) : onlyA.push(JSON.parse(k));
  const onlyB = [...count].flatMap(([k, n]) => Array(n).fill(JSON.parse(k)));
  return {columns, onlyA, onlyB, columnsA:a.columns.filter(c => !columns.includes(c)), columnsB:b.columns.filter(c => !columns.includes(c))};
}
function isRead(sql) {
  const bare = sql.replace(LEX, (m, comment, str) => comment ? ' ' : str ? "''" : m).trim().replace(/;\s*$/, '');
  return /^(select|with)\b/i.test(bare) && !bare.includes(';') && !/\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|into)\b/i.test(bare);
}
function compareResults() {
  const list = needTwo(), box = $('#sql');
  const text = box.value.slice(box.selectionStart, box.selectionEnd).trim() || box.value.trim();
  if (!isRead(text)) throw new Error('Écrivez (ou sélectionnez) une seule requête SELECT.');
  const first = connectionSelect(list, $('#conns').value), second = connectionSelect(list, list.find(([id]) => id !== first.value)[0]);
  const out = el('div', {style:'max-height:50vh;overflow:auto;margin-top:8px'}), exports = exportBar();
  first.onchange = second.onchange = () => { exports.offer(null); out.replaceChildren(); };
  const table = (title, columns, rows) => el('div', {}, el('h4', {textContent:`${title} : ${rows.length}`}), rows.length ? el('table', {},
    el('thead', {}, el('tr', {}, ...columns.map(c => el('th', {textContent:c})))),
    el('tbody', {}, ...rows.slice(0, 200).map(r => el('tr', {}, ...r.map(v => el('td', {textContent:v ?? 'NULL', title:String(v)})))))) : '');
  const d = modal('Comparer des résultats', el('label', {}, 'A', first), el('label', {}, 'B', second), el('pre', {textContent:text, style:'max-height:15vh;overflow:auto'}), out, exports,
    el('p', {className:'actions'}, closeButton(), el('button', {className:'primary', textContent:'Comparer', onclick:guard(async () => {
      if (first.value === second.value) throw new Error('Choisissez deux connexions différentes.');
      const sql = await fillParameters(text, conns.get(first.value).cfg.kind); if (sql === null) return;
      out.textContent = 'Exécution…'; exports.offer(null);
      try {
        const [a, b] = (await Promise.all([first.value, second.value].map(id => api('query', {id, sql, limit:5000, timeout:+$('#timeout').value})))).map(r => r.results[0]);
        const r = diffRows(a, b);
        out.replaceChildren(el('p', {textContent:`A : ${a.rows.length} ligne(s) · B : ${b.rows.length} ligne(s)`}),
          ...(a.truncated || b.truncated ? [el('p', {className:'err', textContent:'Résultat coupé à 5 000 lignes : la comparaison est incomplète. Filtrez la requête.'})] : []),
          ...(r.columnsA.length || r.columnsB.length ? [el('p', {textContent:`Colonnes seulement dans A : ${r.columnsA.join(', ') || '—'} · seulement dans B : ${r.columnsB.join(', ') || '—'}`})] : []),
          ...(!r.onlyA.length && !r.onlyB.length ? [el('p', {textContent:'✓ Mêmes lignes (ordre ignoré, colonnes communes).'})] : [table('Lignes seulement dans A', r.columns, r.onlyA), table('Lignes seulement dans B', r.columns, r.onlyB)]));
        const A = conns.get(first.value).cfg, B = conns.get(second.value).cfg;
        const warnings = [...(a.truncated || b.truncated ? ['ATTENTION : résultat coupé à 5 000 lignes, comparaison incomplète.'] : []),
          ...(r.columnsA.length ? ['Colonnes seulement dans A (non comparées) : ' + r.columnsA.join(', ')] : []),
          ...(r.columnsB.length ? ['Colonnes seulement dans B (non comparées) : ' + r.columnsB.join(', ')] : [])];
        // Les avertissements suivent aussi dans Excel et CSV : un fichier transmis seul ne doit pas tromper.
        const rows = [...warnings.map(w => [w, ...r.columns.map(() => '')]), ...r.onlyA.map(x => [`Seulement dans A (${A.name})`, ...x]), ...r.onlyB.map(x => [`Seulement dans B (${B.name})`, ...x])];
        if (!r.onlyA.length && !r.onlyB.length) rows.push(['Mêmes lignes sur les colonnes communes', ...r.columns.map(() => '')]);
        exports.offer({name:`resultats ${A.name} - ${B.name}`, title:`Comparaison de résultats : ${A.name} et ${B.name}`,
          notes:[`A : ${A.name} (${a.rows.length} ligne(s)) · B : ${B.name} (${b.rows.length} ligne(s))`, 'Requête : ' + sql, ...warnings,
            ...(!r.onlyA.length && !r.onlyB.length ? ['Mêmes lignes (ordre ignoré, colonnes communes).'] : [])],
          columns:['Présence', ...r.columns], rows,
          sections:[[`Lignes seulement dans A (${A.name})`, r.columns, r.onlyA], [`Lignes seulement dans B (${B.name})`, r.columns, r.onlyB]]});
      } catch (e) { out.textContent = e.message; }
    })})));
  d.style.width = '720px';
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
  } catch (e) { $('#ferr').textContent = e.message; }
  bDemo.disabled = false;
};

addTool('Comparer', () => {
  const d = modal('Comparer ou copier', el('p', {className:'row', style:'flex-wrap:wrap'},
    ...[['Deux structures', compareSchemas], ['Deux résultats', compareResults], ['Copier une table', copyTable]].map(([label, fn]) =>
      el('button', {textContent:label, onclick:() => { d.close(); guard(fn)(); }}))), el('p', {className:'actions'}, closeButton()));
});
addTool('Documentation', guard(documentation), [...SQL_ENGINES, 'redshift', 'mongodb', 'opensearch', 'elasticsearch']);
(window.extraCommands ||= []).push(['Comparer deux structures', guard(compareSchemas)], ['Comparer deux résultats', guard(compareResults)], ['Copier une table vers une autre connexion', guard(copyTable)], ['Documentation de la base', guard(documentation)]);
