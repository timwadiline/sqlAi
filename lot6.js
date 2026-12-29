/* Lot 6 : comparer deux bases (structures, résultats d'une requête, données) */
// Lecture seule est cochée par défaut : quand une écriture est refusée, dire comment l'autoriser.
const showPlain = show;
show = function () {
  showPlain();
  if (current()?.cfg.readonly && /read.?only|lecture seule/i.test(tabs[active].error || ''))
    $('#out').append(el('div', {className:'msg', textContent:'Cette connexion est en lecture seule. Pour modifier : bouton ✎, décochez « Lecture seule », puis « Appliquer ».'}));
};
const SAME_ENGINE_NOTE = 'Entre deux moteurs différents, seuls les tables, colonnes, types, NOT NULL, clés, index et présence des vues sont comparés.';
const STRUCTURE_NOTE = 'Comparés : tables, colonnes, types, NOT NULL, valeurs par défaut, clés primaires et étrangères, index, contraintes CHECK et vues.';
const patterns = text => text.split(/[\s,;]+/).filter(Boolean);
const matcher = text => {
  const list = patterns(text).map(p => new RegExp('^' + p.replace(/[.+?^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*') + '$', 'i'));
  return name => list.some(r => r.test(name));
};
function stored(key, value) {  // confort seulement : une saisie retrouvée à la prochaine ouverture
  try {
    if (value === undefined) return localStorage.getItem(key) || '';
    localStorage.setItem(key, value);
  } catch { return ''; }
}

// MySQL montre toutes les bases du serveur : seule celle de la connexion est comparée.
function tablesOf(id) {
  const c = conns.get(id);
  return (c.schema || []).filter(t => c.cfg.kind !== 'mysql' || !c.cfg.database || t.schema === c.cfg.database);
}
const oneLine = text => String(text).replace(/\s+/g, ' ');
const namesOf = id => [...new Set(tablesOf(id).filter(t => t.type === 'table').map(t => t.name))];
// Proposer d'office en B la connexion qui ressemble le plus à A.
function closest(list, first) {
  const mine = new Set(namesOf(first)), shared = id => namesOf(id).filter(n => mine.has(n)).length;
  return list.map(([id]) => id).filter(id => id !== first).sort((a, b) => shared(b) - shared(a))[0];
}
// Sous chaque choix : quelle base est lue, et combien elle a de tables.
function describe(select) {
  const info = el('small', {style:'display:block;overflow-wrap:anywhere'});
  info.update = () => {
    const {cfg} = conns.get(select.value), where = cfg.kind === 'sqlite' ? cfg.database : [cfg.host || 'localhost', cfg.database].filter(Boolean).join(' / ');
    info.textContent = `${cfg.kind} · ${where} · ${namesOf(select.value).length} table(s)`;
  };
  info.update();
  return info;
}

/* Choisir quoi comparer : des cases à cocher et des noms à ignorer (avec *) */
function tablePicker(first, second, types) {
  const unchecked = new Set(), ignore = el('input', {value:stored('sqlai-ignore-tables'), placeholder:'ex. tmp_* log_* sauvegarde'});
  const list = el('div', {style:'max-height:22vh;overflow:auto;columns:200px'}), count = el('summary');
  const names = () => [...new Set([first, second].flatMap(s => tablesOf(s.value).filter(t => types.includes(t.type)).map(t => t.name)))].sort((a, b) => a.localeCompare(b));
  const keep = name => !unchecked.has(name) && !matcher(ignore.value)(name);
  const total = () => { const all = names(); count.textContent = `Tables à comparer : ${all.filter(keep).length} sur ${all.length}`; };
  const fill = () => {
    const skipped = matcher(ignore.value);
    list.replaceChildren(...names().map(name => {
      const box = el('input', {type:'checkbox', checked:keep(name), disabled:skipped(name)});
      box.onchange = () => { box.checked ? unchecked.delete(name) : unchecked.add(name); total(); node.onchoice(); };
      return el('label', {className:'check', style:'break-inside:avoid'}, box, ' ' + name);
    }));
    total();
  };
  const all = value => () => { for (const name of names()) value ? unchecked.delete(name) : unchecked.add(name); fill(); node.onchoice(); };
  ignore.oninput = () => { stored('sqlai-ignore-tables', ignore.value); fill(); node.onchoice(); };
  const node = el('div', {}, el('label', {}, 'Tables à ignorer', ignore), el('details', {}, count,
    el('div', {className:'row'}, el('button', {type:'button', textContent:'Tout cocher', onclick:all(true)}), el('button', {type:'button', textContent:'Tout décocher', onclick:all(false)})), list));
  node.keep = keep; node.names = () => names().filter(keep); node.fill = fill; node.onchoice = () => {};
  fill();
  return node;
}

/* Comparer deux structures et préparer le script */
const EMPTY_STRUCTURE = {indexes:[], foreign_keys:[], columns:[], checks:[], views:[]};
function diffSchemas(a, b, kind, bKind, sa = EMPTY_STRUCTURE, sb = EMPTY_STRUCTURE) {
  // MySQL : le « schéma » est le nom de la base, qui diffère souvent d'un environnement à l'autre.
  const single = s => new Set(s.map(t => t.schema)).size <= 1;
  const byName = kind === 'mysql' && single(a) && single(b), same = kind === bKind;
  const key = t => (byName ? '' : t.schema + '.') + t.name;
  const tables = s => new Map(s.filter(t => t.type === 'table').map(t => [key(t), t]));
  const left = tables(a), right = tables(b), lines = [], script = [], indexScript = [], linkScript = [], checkScript = [], viewScript = [];
  const full = t => (bKind === 'postgresql' ? quote(bKind, t.schema) + '.' : '') + quote(bKind, t.name);
  const q = n => quote(bKind, n), comment = sql => sql.split(/\r\n|\r|\n/).map(l => l.startsWith('--') ? l : '-- ' + l).join('\n');
  const of = (items, t) => items.filter(x => x.table === t.name && x.schema === t.schema);
  // Entre moteurs différents, les définitions ne se comparent pas.
  const indexShape = i => `${i.unique}|${same ? i.signature : i.columns.join(',')}`;
  const linkShape = f => [f.columns, byName ? '' : f.ref_schema, f.ref_table, f.ref_columns, f.on_delete, f.on_update].join('|');
  const indexText = i => `${i.unique ? 'unique ' : ''}(${i.columns.join(', ')})`;
  const linkText = f => `(${f.columns.join(', ')}) → ${f.ref_table}(${f.ref_columns.join(', ')})${f.on_delete !== 'NO ACTION' ? ' ON DELETE ' + f.on_delete : ''}`;
  const checkText = c => c.clause.replace(/\s+/g, ' ');
  const defaultOf = m => m.generated ? 'calculée ' + m.extra : [m.auto ? 'automatique' : m.default ?? 'aucune', m.auto ? '' : m.extra].filter(Boolean).join(' ');

  function objects(label, feminine, name, mine, theirs, shape, text, out) {
    const pool = [...theirs], missing = [], e = feminine ? 'e' : '';
    for (const x of mine) {  // à forme égale, le nom peut différer d'une base à l'autre
      let at = pool.findIndex(y => shape(y) === shape(x) && y.name === x.name);
      if (at < 0) at = pool.findIndex(y => shape(y) === shape(x));
      at < 0 ? missing.push(x) : pool.splice(at, 1);
    }
    for (const x of missing) {
      const at = x.name ? pool.findIndex(y => y.name === x.name) : -1;
      if (at < 0) {
        lines.push([`${label} absent${e} de B`, `${name} · ${x.name || text(x)}`, text(x)]);
        out.push(x.create);
      } else {
        const [y] = pool.splice(at, 1);
        lines.push([`${label} différent${e}`, `${name} · ${x.name}`, `A : ${text(x)} · B : ${text(y)}`]);
        out.push(`-- ${x.name} existe avec une autre définition : retirez-le avant de le recréer.\n${comment(y.drop)}\n${comment(x.create)}`);
      }
    }
    for (const y of pool) {
      lines.push([`${label} en trop dans B`, `${name} · ${y.name || text(y)}`, text(y)]);
      out.push(comment(y.drop));
    }
  }

  function addColumn(t, other, name, c, m) {
    let ddl = same && m ? m.ddl : `${c.type || ''}${m?.notnull ? ' NOT NULL' : ''}`.trim();
    const after = [], fixed = m?.default ?? null;
    if (bKind === 'sqlite' && fixed !== null && /^(\(|current_)/i.test(fixed)) {
      ddl = c.type || '';
      after.push(`-- SQLite ne sait pas ajouter la valeur par défaut ${fixed} à une table existante : reconstruisez ${other.name}.`);
    } else if (m?.notnull && fixed === null && !m.auto && !m.generated) {
      // Une table déjà remplie refuserait la colonne : on l'ajoute facultative, l'obligation vient ensuite.
      ddl = bKind === 'mysql' && same ? ddl.replace(/\bNOT NULL\b/, 'NULL') : ddl.replace(/ ?NOT NULL$/, '');
      after.push(`-- ${other.name}.${c.name} est obligatoire dans la référence : remplissez-la, puis :`);
      if (same && bKind === 'postgresql') after.push(comment(m.alter.notnull));
      else if (same && bKind === 'mysql') after.push(comment(m.alter.modify));
    }
    script.push([`ALTER TABLE ${full(other)} ADD COLUMN ${q(c.name)} ${ddl};`, ...after].join('\n'));
  }

  function columnRules(t, other, name, c, d, m, n) {
    const notnull = !c.pk && !d.pk && m.notnull !== n.notnull, value = same && defaultOf(m) !== defaultOf(n);
    if (notnull) lines.push(['NOT NULL différent', `${name}.${c.name}`, `A : ${m.notnull ? 'obligatoire' : 'facultative'} · B : ${n.notnull ? 'obligatoire' : 'facultative'}`]);
    if (value) lines.push(['Valeur par défaut différente', `${name}.${c.name}`, `A : ${defaultOf(m)} · B : ${defaultOf(n)}`]);
    if (!same || !(notnull || value)) return;
    const column = `${other.name}.${c.name}`;
    if (m.generated || n.generated) script.push(`-- ${column} : colonne calculée différente, à recréer à la main.`);
    else if (bKind === 'sqlite') script.push(`-- SQLite : changer NOT NULL ou la valeur par défaut de ${column} demande de reconstruire la table.`);
    else if (bKind === 'mysql') script.push(`-- MODIFY redéfinit toute la colonne ${column} (commentaire et interclassement compris) : relisez avant d'activer.\n${comment(m.alter.modify)}`);
    else {
      if (value) script.push(m.auto || n.auto ? `-- ${column} : compteur automatique d'un seul côté, à régler à la main.` : m.alter.default);
      if (notnull) script.push((m.notnull ? '-- Échoue s’il reste des valeurs vides.\n' : '') + m.alter.notnull);
    }
  }

  for (const [name, t] of left) {
    const other = right.get(name);
    const info = new Map(of(sa.columns, t).map(c => [c.name, c]));
    if (!other) {
      lines.push(['Table absente de B', name, '']);
      const keys = t.columns.filter(c => c.pk).map(c => q(c.name));
      // SQLite ne sait pas ajouter un lien ou un CHECK après coup : ils sont écrits dans la création.
      const sqlite = bKind === 'sqlite' && same;
      const inline = sqlite ? [...of(sa.foreign_keys, t).map(f => f.clause), ...of(sa.checks, t).map(c => c.inline)] : [];
      const columns = t.columns.map(c => `${q(c.name)} ${(same && info.get(c.name)?.ddl) || `${c.type || ''}${info.get(c.name)?.notnull ? ' NOT NULL' : ''}`}`.trim());
      script.push(`CREATE TABLE ${full(t)} (\n  ${[...columns, ...(keys.length ? [`PRIMARY KEY (${keys.join(', ')})`] : []), ...inline].join(',\n  ')}\n);`);
      for (const i of of(sa.indexes, t)) { lines.push(['Index absent de B', `${name} · ${i.name}`, indexText(i)]); indexScript.push(i.create); }
      for (const f of of(sa.foreign_keys, t)) { lines.push(['Clé étrangère absente de B', `${name} · ${f.name || linkText(f)}`, linkText(f)]); if (!sqlite) linkScript.push(f.create); }
      if (same) for (const c of of(sa.checks, t)) { lines.push(['Contrainte CHECK absente de B', `${name} · ${c.name || checkText(c)}`, checkText(c)]); if (!sqlite) checkScript.push(c.create); }
      continue;
    }
    const theirs = new Map(other.columns.map(c => [c.name, c])), mine = new Set(t.columns.map(c => c.name));
    const their = new Map(of(sb.columns, other).map(c => [c.name, c]));
    for (const c of t.columns) {
      const d = theirs.get(c.name);
      if (!d) {
        lines.push(['Colonne absente de B', `${name}.${c.name}`, c.type]);
        addColumn(t, other, name, c, info.get(c.name));
        continue;
      }
      if ((c.type || '').toLowerCase() !== (d.type || '').toLowerCase()) {
        lines.push(['Type différent', `${name}.${c.name}`, `A : ${c.type} · B : ${d.type}`]);
        script.push(`-- Type à revoir : ${other.name}.${c.name} est « ${d.type} », « ${c.type} » dans la référence.`);
      }
      if (!!c.pk !== !!d.pk) lines.push(['Clé primaire différente', `${name}.${c.name}`, `A : ${c.pk ? 'oui' : 'non'} · B : ${d.pk ? 'oui' : 'non'}`]);
      if (info.has(c.name) && their.has(c.name)) columnRules(t, other, name, c, d, info.get(c.name), their.get(c.name));
    }
    for (const d of other.columns) if (!mine.has(d.name)) {
      lines.push(['Colonne en trop dans B', `${name}.${d.name}`, d.type]);
      script.push(`-- ALTER TABLE ${full(other)} DROP COLUMN ${q(d.name)};  -- détruit les données`);
    }
    objects('Index', false, name, of(sa.indexes, t), of(sb.indexes, other), indexShape, indexText, indexScript);
    objects('Clé étrangère', true, name, of(sa.foreign_keys, t), of(sb.foreign_keys, other), linkShape, linkText, linkScript);
    if (same) objects('Contrainte CHECK', true, name, of(sa.checks, t), of(sb.checks, other), c => c.signature, checkText, checkScript);
  }
  for (const [name, t] of right) if (!left.has(name)) {
    lines.push(['Table en trop dans B', name, '']);
    script.push(`-- DROP TABLE ${full(t)};  -- détruit les données`);
  }

  const views = new Map(sb.views.map(v => [key(v), v]));
  for (const v of sa.views) {  // le serveur les donne dans l'ordre de création
    const name = key(v), other = views.get(name);
    views.delete(name);
    if (!other) { lines.push(['Vue absente de B', name, '']); if (same) viewScript.push(v.create); }
    else if (same && v.signature !== other.signature) {
      lines.push(['Vue différente', name, 'La définition n’est pas la même']);
      viewScript.push(`-- Vue ${v.name} : définition différente. Activez ces lignes pour la remplacer.\n${comment(other.drop)}\n${comment(v.create)}`);
    }
  }
  for (const [name, v] of views) { lines.push(['Vue en trop dans B', name, '']); if (same) viewScript.push(comment(v.drop)); }
  // Tables et colonnes d'abord, puis ce qui en dépend.
  return {lines, script:[...script, ...indexScript, ...linkScript, ...checkScript, ...viewScript].join('\n')};
}
// Une requête à la fois par connexion ; les deux bases sont lues en parallèle.
async function readStructure(id) {
  const schema = await api('schema', {id}), structure = await api('structure', {id});
  return [structure.database ? schema.filter(t => t.schema === structure.database) : schema, structure];
}
// Ne garder que les tables et vues choisies, avec ce qui leur appartient.
function onlyChosen(schema, s, keep) {
  const table = x => keep(x.table);
  return [schema.filter(t => keep(t.name)), {...s, indexes:s.indexes.filter(table), foreign_keys:s.foreign_keys.filter(table),
    columns:s.columns.filter(table), checks:s.checks.filter(table), views:s.views.filter(v => keep(v.name))}];
}
function compareSchemas() {
  const list = needTwo(), first = connectionSelect(list, $('#conns').value), second = connectionSelect(list, closest(list, first.value));
  const aboutA = describe(first), aboutB = describe(second), refresh = () => { aboutA.update(); aboutB.update(); };
  const out = el('div', {style:'max-height:40vh;overflow:auto;margin-top:8px'}), use = el('button', {textContent:'Script dans un onglet', hidden:true}), exports = exportBar();
  const picker = tablePicker(first, second, ['table', 'view']);
  const reset = () => { exports.offer(null); out.replaceChildren(); use.hidden = true; };  // ne pas exporter l'ancienne comparaison
  first.onchange = second.onchange = () => { reset(); refresh(); picker.fill(); };
  picker.onchoice = reset;
  const d = modal('Comparer deux structures', el('label', {}, 'A : référence', first), aboutA, el('label', {}, 'B : à mettre à jour', second), aboutB, picker,
    el('small', {textContent:STRUCTURE_NOTE}), out, exports,
    el('p', {className:'actions'}, closeButton(), use, el('button', {className:'primary', textContent:'Comparer', onclick:guard(async () => {
      if (first.value === second.value) throw new Error('Choisissez deux connexions différentes.');
      reset(); out.textContent = 'Lecture des deux bases…';
      let read;
      try { read = await Promise.all([first.value, second.value].map(readStructure)); } catch (e) { out.textContent = e.message; return; }
      const [[a, sa], [b, sb]] = read.map(([schema, s]) => onlyChosen(schema, s, picker.keep));
      const A = conns.get(first.value).cfg, B = conns.get(second.value).cfg, {lines, script} = diffSchemas(a, b, A.kind, B.kind, sa, sb);
      const scope = picker.names().length, skipped = [...new Set([...read[0][0], ...read[1][0]].map(t => t.name))].filter(n => !picker.keep(n));
      const notes = [STRUCTURE_NOTE, ...(A.kind !== B.kind ? [SAME_ENGINE_NOTE] : []), ...(skipped.length ? ['Non comparées (à votre demande) : ' + skipped.join(', ')] : [])];
      out.replaceChildren(!lines.length ? el('p', {textContent:`✓ Structures identiques sur les points comparés (${scope} tables et vues).`}) : el('table', {},
        el('thead', {}, el('tr', {}, ...['Différence', 'Objet', 'Détail'].map(t => el('th', {textContent:t})))),
        el('tbody', {}, ...lines.map(l => el('tr', {}, ...l.map(v => el('td', {textContent:v, title:v})))))));
      use.hidden = !script || A.kind !== B.kind;
      if (A.kind !== B.kind) out.append(el('p', {textContent:'Moteurs différents : pas de script. ' + SAME_ENGINE_NOTE}));
      const migration = `-- À exécuter sur « ${oneLine(B.name)} » (B) pour se rapprocher de « ${oneLine(A.name)} » (A). Relisez chaque ligne.\n${script}`;
      const columns = ['Différence', 'Objet', 'Détail'];
      exports.offer({name:`structures ${A.name} - ${B.name}`, title:`Comparaison de structures : ${A.name} et ${B.name}`,
        notes:[`A (référence) : ${A.name} (${A.env || 'local'}, ${A.kind}) · B : ${B.name} (${B.env || 'local'}, ${B.kind})`,
          ...notes, ...(lines.length ? [] : ['Structures identiques sur les points comparés.'])],
        columns, rows:lines, sections:[['Différences', columns, lines]], script:script && A.kind === B.kind ? migration : ''});
      use.onclick = () => { d.close(); openScript(second.value, migration, 'Migration'); };
    })})));
  sizable(d, 'structures', 720, out);
}
function openScript(id, sql, title) {
  $('#conns').value = id; context(); show();
  addTab(sql, title);
  say('Connexion active : ' + conns.get(id).cfg.name);
}
const grille = (columns, rows) => el('table', {}, el('thead', {}, el('tr', {}, ...columns.map(c => el('th', {textContent:c})))),
  el('tbody', {}, ...rows.slice(0, 200).map(r => el('tr', {}, ...r.map(v => el('td', {textContent:v ?? 'NULL', title:String(v ?? 'NULL')}))))));
const section = (title, columns, rows, total = rows.length) => !total ? '' : el('div', {}, el('h4', {textContent:`${title} : ${total}`}),
  grille(columns, rows), ...(total > Math.min(rows.length, 200) ? [el('small', {textContent:`${Math.min(rows.length, 200)} affichées sur ${total}.`})] : []));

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
// Une clé n'est utilisable que si elle désigne une seule ligne de chaque côté.
function isKey(result, column) {
  const at = result.columns.indexOf(column), values = result.rows.map(r => r[at]);
  return values.every(v => v !== null) && new Set(values.map(v => JSON.stringify(v))).size === values.length;
}
function pairRows(r, key) {
  const at = r.columns.indexOf(key);
  if (at < 0) return {changed:[], onlyA:r.onlyA, onlyB:r.onlyB};
  const others = new Map(r.onlyB.map(row => [JSON.stringify(row[at]), row])), changed = [], onlyA = [];
  for (const row of r.onlyA) {
    const k = JSON.stringify(row[at]), other = others.get(k);
    if (!other) { onlyA.push(row); continue; }
    others.delete(k);
    changed.push({key:row[at], columns:r.columns.map((c, i) => [c, row[i], other[i]]).filter(([, x, y]) => JSON.stringify(x) !== JSON.stringify(y))});
  }
  return {changed, onlyA, onlyB:[...others.values()]};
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
  const out = el('div', {style:'max-height:45vh;overflow:auto;margin-top:8px'}), exports = exportBar();
  const choice = el('select'), chooser = el('label', {hidden:true}, 'Clé (pour repérer les lignes modifiées)', choice);
  const reset = () => { exports.offer(null); out.replaceChildren(); chooser.hidden = true; };
  first.onchange = second.onchange = reset;
  let found = null;

  function render() {
    const {a, b, r, A, B, sql} = found, key = choice.value, p = pairRows(r, key);
    const equal = !r.onlyA.length && !r.onlyB.length;
    const changed = p.changed.flatMap(c => c.columns.map(([column, x, y]) => [c.key, column, x, y]));
    out.replaceChildren(el('p', {textContent:`A : ${a.rows.length} ligne(s) · B : ${b.rows.length} ligne(s)`}),
      ...(a.truncated || b.truncated ? [el('p', {className:'err', textContent:'Résultat coupé à 5 000 lignes : la comparaison est incomplète. Filtrez la requête.'})] : []),
      ...(r.columnsA.length || r.columnsB.length ? [el('p', {textContent:`Colonnes seulement dans A : ${r.columnsA.join(', ') || '—'} · seulement dans B : ${r.columnsB.join(', ') || '—'}`})] : []),
      ...(equal ? [el('p', {textContent:'✓ Mêmes lignes (ordre ignoré, colonnes communes).'})] : [
        section(`Lignes modifiées (${p.changed.length})`, [key, 'Colonne', `A (${A.name})`, `B (${B.name})`], changed),
        section('Lignes seulement dans A', r.columns, p.onlyA), section('Lignes seulement dans B', r.columns, p.onlyB)]));
    const warnings = [...(a.truncated || b.truncated ? ['ATTENTION : résultat coupé à 5 000 lignes, comparaison incomplète.'] : []),
      ...(r.columnsA.length ? ['Colonnes seulement dans A (non comparées) : ' + r.columnsA.join(', ')] : []),
      ...(r.columnsB.length ? ['Colonnes seulement dans B (non comparées) : ' + r.columnsB.join(', ')] : [])];
    // Les avertissements suivent aussi dans Excel et CSV : un fichier transmis seul ne doit pas tromper.
    const blank = r.columns.map(() => '');
    const rows = [...warnings.map(w => [w, ...blank]),
      ...p.changed.flatMap(c => [['A', `Modifiée · valeurs de A (${A.name})`], ['B', `Modifiée · valeurs de B (${B.name})`]].map(([side, label]) =>
        [label, ...r.columns.map(column => { const d = c.columns.find(x => x[0] === column); return d ? d[side === 'A' ? 1 : 2] : column === key ? c.key : ''; })])),
      ...p.onlyA.map(x => [`Seulement dans A (${A.name})`, ...x]), ...p.onlyB.map(x => [`Seulement dans B (${B.name})`, ...x])];
    if (equal) rows.push(['Mêmes lignes sur les colonnes communes', ...blank]);
    exports.offer({name:`resultats ${A.name} - ${B.name}`, title:`Comparaison de résultats : ${A.name} et ${B.name}`,
      notes:[`A : ${A.name} (${a.rows.length} ligne(s)) · B : ${B.name} (${b.rows.length} ligne(s))`, 'Requête : ' + sql,
        ...(p.changed.length ? [`Clé : ${key}. Pour les lignes modifiées, Excel et CSV ne montrent que la clé et les valeurs qui diffèrent.`] : []), ...warnings,
        ...(equal ? ['Mêmes lignes (ordre ignoré, colonnes communes).'] : [])],
      columns:['Présence', ...r.columns], rows,
      sections:[[`Valeurs modifiées (${A.name} et ${B.name})`, [key || 'Clé', 'Colonne', `A (${A.name})`, `B (${B.name})`], changed],
        [`Lignes seulement dans A (${A.name})`, r.columns, p.onlyA], [`Lignes seulement dans B (${B.name})`, r.columns, p.onlyB]]});
  }
  choice.onchange = render;

  const d = modal('Comparer des résultats', el('label', {}, 'A', first), el('label', {}, 'B', second), el('pre', {textContent:text, style:'max-height:15vh;overflow:auto'}), chooser, out, exports,
    el('p', {className:'actions'}, closeButton(), el('button', {className:'primary', textContent:'Comparer', onclick:guard(async () => {
      if (first.value === second.value) throw new Error('Choisissez deux connexions différentes.');
      const sql = await fillParameters(text, conns.get(first.value).cfg.kind); if (sql === null) return;
      reset(); out.textContent = 'Exécution…';
      try {
        const [a, b] = (await Promise.all([first.value, second.value].map(id => api('query', {id, sql, limit:5000, timeout:+$('#timeout').value})))).map(r => r.results[0]);
        const r = diffRows(a, b);
        found = {a, b, r, sql, A:conns.get(first.value).cfg, B:conns.get(second.value).cfg};
        const usable = r.columns.filter(c => isKey(a, c) && isKey(b, c));
        choice.replaceChildren(new Option('(aucune : comparer les lignes entières)', ''), ...usable.map(c => new Option(c)));
        // Choix d'office seulement quand il est évident : « id », ou la première colonne.
        choice.value = usable.find(c => c.toLowerCase() === 'id') || (usable.includes(r.columns[0]) ? r.columns[0] : '');
        chooser.hidden = !usable.length || (!r.onlyA.length && !r.onlyB.length);
        render();
      } catch (e) { out.textContent = e.message; }
    })})));
  sizable(d, 'resultats', 720, out);
}

/* Comparer les données de toute la base */
// PostgreSQL : deux schémas peuvent avoir une table du même nom, chacune est comparée.
function tableEntries(ids, names) {
  const postgres = ids.every(id => conns.get(id).cfg.kind === 'postgresql');
  return names.flatMap(name => {
    const found = ids.map(id => tablesOf(id).filter(t => t.type === 'table' && t.name === name).map(t => t.schema));
    const schemas = postgres ? [...new Set(found.flat())].sort() : [found[0][0]];
    return schemas.map(schema => ({name, schema, label:postgres && schema !== 'public' ? `${schema}.${name}` : name}));
  });
}
// Les tables référencées passent avant celles qui les référencent.
function parentsFirst(entries, links) {
  const ordered = [], seen = new Set();
  const is = (entry, schema, name) => entry.name === name && (entry.label === name || entry.schema === schema);
  const place = entry => {
    if (seen.has(entry)) return;
    seen.add(entry);
    for (const f of links) if (is(entry, f.schema, f.table)) {
      const parent = entries.find(e => is(e, f.ref_schema, f.ref_table));
      if (parent) place(parent);
    }
    ordered.push(entry.label);
  };
  entries.forEach(place);
  return ordered;
}
function dataScript(results, order, A, B) {
  const done = order.map(name => results.get(name)).filter(r => r?.script);
  const deletes = [...done].reverse().flatMap(r => r.script.delete), inserts = done.flatMap(r => r.script.insert);
  const updates = done.flatMap(r => r.script.update), after = done.flatMap(r => r.script.after);
  if (!deletes.length && !inserts.length && !updates.length) return '';
  return [`-- À exécuter sur « ${oneLine(B.name)} » (B) pour que ses données deviennent celles de « ${oneLine(A.name)} » (A).`,
    `-- ${inserts.length} ajout(s), ${updates.length} modification(s), ${deletes.length} suppression(s). Relisez, et sauvegardez B avant.`,
    ...(deletes.length ? ['-- Les suppressions sont commentées : retirez « -- » pour celles que vous voulez vraiment.'] : []),
    '-- Tout ou rien : en cas d’erreur, faites Rollback.',
    B.kind === 'mysql' ? 'START TRANSACTION;' : 'BEGIN;', ...deletes, ...inserts, ...updates, ...after, 'COMMIT;'].join('\n');
}
function compareData() {
  const list = needTwo(), first = connectionSelect(list, $('#conns').value), second = connectionSelect(list, closest(list, first.value));
  const aboutA = describe(first), aboutB = describe(second), refresh = () => { aboutA.update(); aboutB.update(); };
  const picker = tablePicker(first, second, ['table']);
  const ignored = el('input', {value:stored('sqlai-ignore-columns'), placeholder:'ex. updated_at *_modifie_le'});
  const out = el('div', {style:'max-height:40vh;overflow:auto;margin-top:8px'}), exports = exportBar(), progress = el('p');
  const use = el('button', {textContent:'Script dans un onglet', hidden:true});
  let run = 0;  // un nouveau choix abandonne la comparaison en cours
  const reset = () => { run++; exports.offer(null); out.replaceChildren(); progress.textContent = ''; use.hidden = true; go.disabled = false; };
  first.onchange = second.onchange = () => { reset(); refresh(); picker.fill(); };
  picker.onchoice = reset;
  ignored.oninput = () => { stored('sqlai-ignore-columns', ignored.value); reset(); };

  const details = (name, r, A, B) => {
    const changed = r.changed.flatMap(c => c.columns.map(([column, x, y]) => [c.key.join(', '), column, x, y]));
    const {added, removed} = r.counts;
    return el('details', {}, el('summary', {textContent:`${name} : ${added} seulement dans A, ${removed} seulement dans B, ${r.counts.changed} modifiée(s)`}),
      section(`Lignes modifiées (${r.counts.changed}), valeur par valeur`, [r.key.join(', '), 'Colonne', `A (${A.name})`, `B (${B.name})`], changed, changed.length),
      section('Lignes seulement dans A', r.columns, r.added, added), section('Lignes seulement dans B', r.columns, r.removed, removed));
  };
  const summaryColumns = ['Table', 'Seulement dans A', 'Seulement dans B', 'Modifiées', 'Identiques', 'Remarque'];
  const summaryRow = ([name, r]) => r.skipped ? [name, '', '', '', '', r.skipped]
    : [name, r.counts.added, r.counts.removed, r.counts.changed, r.same, r.notes.join(' ')];

  const go = el('button', {className:'primary', textContent:'Comparer', onclick:guard(async () => {
    if (first.value === second.value) throw new Error('Choisissez deux connexions différentes.');
    const names = picker.names();
    if (!names.length) throw new Error('Aucune table choisie.');
    reset(); const mine = run, ids = [first.value, second.value];
    const A = conns.get(ids[0]).cfg, B = conns.get(ids[1]).cfg, results = new Map(), current = () => mine === run && d.open;
    go.disabled = true;
    const entries = tableEntries(ids, names);
    for (const [i, {name, schema, label}] of entries.entries()) {
      progress.textContent = `Table ${i + 1} sur ${entries.length} : ${label}…`;
      try {
        results.set(label, await api('data_table', {id:ids[0], target:ids[1], table:name, schema, ignore:patterns(ignored.value)}));
      } catch (e) { results.set(label, {skipped:e.message}); }
      if (!current()) return;
    }
    go.disabled = false;
    const all = [...results], compared = all.filter(([, r]) => !r.skipped);
    const different = compared.filter(([, r]) => r.counts.added + r.counts.removed + r.counts.changed);
    const missed = all.length - compared.length;
    progress.textContent = `${compared.length} table(s) comparée(s), ${different.length} avec des différences${missed ? `, ${missed} non comparée(s) (voir la remarque)` : ''}.`;
    const summary = grille(summaryColumns, all.map(summaryRow));
    summary.querySelectorAll('td:last-child').forEach(td => td.style.cssText = 'white-space:normal;min-width:140px');
    // Aucune table en face : le plus souvent, B n'est pas la base voulue.
    const theirs = namesOf(ids[1]), none = !compared.length && !names.some(n => theirs.includes(n));
    out.replaceChildren(...(!different.length && !missed ? [el('p', {textContent:'✓ Mêmes données dans les tables comparées.'})] : []),
      ...(none ? [el('p', {className:'err', textContent:`La base B « ${B.name} » ne contient aucune de ces tables (${theirs.length ? 'elle contient : ' + theirs.slice(0, 10).join(', ') + (theirs.length > 10 ? '…' : '') : 'elle est vide'}). Vérifiez le choix de B. Si elle doit recevoir les tables de A, comparez d’abord les structures et exécutez le script.`})] : []),
      summary, ...different.map(([name, r]) => details(name, r, A, B)));

    let links = [];
    try { links = (await api('structure', {id:ids[1]})).foreign_keys; } catch { /* ordre des tables inchangé */ }
    if (!current()) return;
    const script = dataScript(results, parentsFirst(entries, links), A, B);
    const columns = ['Table', 'Différence', 'Clé', 'Colonne', `A (${A.name})`, `B (${B.name})`];
    const whole = (cols, row) => cols.map((c, i) => `${c}=${row[i] ?? 'NULL'}`).join(' ; ');
    const flat = different.flatMap(([name, r]) => {
      const keyOf = row => r.key.map(k => row[r.columns.indexOf(k)]).join(', ');
      return [...r.changed.flatMap(c => c.columns.map(([column, x, y]) => [name, 'Modifiée', c.key.join(', '), column, x, y])),
        ...r.added.map(row => [name, 'Seulement dans A', keyOf(row), '', whole(r.columns, row), '']),
        ...r.removed.map(row => [name, 'Seulement dans B', keyOf(row), '', '', whole(r.columns, row)])];
    });
    const cut = different.filter(([, r]) => Math.max(r.counts.added, r.counts.removed, r.counts.changed) > 5000).map(([n]) => n);
    const warnings = [...(cut.length ? [`ATTENTION : seules les 5 000 premières différences de chaque sorte sont listées pour ${cut.join(', ')} (le script SQL les contient toutes).`] : []),
      ...all.filter(([, r]) => r.skipped).map(([n, r]) => `Table non comparée : ${n}. ${r.skipped}`)];
    exports.offer({name:`donnees ${A.name} - ${B.name}`, title:`Comparaison de données : ${A.name} et ${B.name}`,
      notes:[`A (référence) : ${A.name} (${A.env || 'local'}, ${A.kind}) · B : ${B.name} (${B.env || 'local'}, ${B.kind})`,
        ...(patterns(ignored.value).length ? ['Colonnes ignorées : ' + patterns(ignored.value).join(', ')] : []), ...warnings],
      columns, rows:[...warnings.map(w => [w, '', '', '', '', '']), ...flat],
      sections:[['Résumé par table', summaryColumns, all.map(summaryRow)], ['Différences', columns, flat]], script});
    // Un très gros script alourdirait les onglets enregistrés : il reste disponible en fichier.
    use.hidden = !script || script.length > 400000;
    if (script.length > 400000) out.prepend(el('p', {textContent:'Script trop long pour un onglet : utilisez « Script SQL » ci-dessous.'}));
    use.onclick = () => { d.close(); openScript(ids[1], script, 'Synchronisation'); };
  })});
  const d = modal('Comparer les données', el('label', {}, 'A : référence', first), aboutA, el('label', {}, 'B : à mettre à jour', second), aboutB, picker,
    el('label', {}, 'Colonnes à ignorer', ignored),
    el('small', {textContent:'Lignes rapprochées par la clé primaire. Jusqu’à 100 000 lignes par table. Rien n’est modifié : le script est seulement proposé.'}),
    progress, out, exports, el('p', {className:'actions'}, closeButton(), use, go));
  sizable(d, 'donnees', 760, out);
}
