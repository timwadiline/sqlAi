/* Lot 4 : paramètres, instruction sous le curseur, colonnes des résultats, bibliothèque de requêtes */
const isSql = kind => ['sqlite', 'postgresql', 'mysql', 'redshift'].includes(kind);

/* Découpage en instructions : les « ; » des chaînes et des commentaires ne comptent pas */
function splitStatements(sql) {
  const found = [];
  let start = 0, code = false;
  const push = end => { if (code) found.push({start, end, text:sql.slice(start, end).trim()}); start = end; code = false; };
  for (const m of sql.matchAll(LEX)) {
    const [t, comment, , , , , space] = m;
    if (t === ';') push(m.index + 1);
    else if (!comment && !space) code = true;
  }
  push(sql.length);
  return found;
}

// « # » (commentaire MySQL) et « \' » peuvent tromper le découpage : ne rien exécuter par morceaux.
const ambiguous = (sql, kind) => kind === 'mysql' ? /#|\\['"]/.test(sql) : kind === 'postgresql' && /\\'|\/\*(?:(?!\*\/)[\s\S])*\/\*/.test(sql);

/* Paramètres :nom (ni « ::type » ni « tableau[1:n] ») */
function findParameters(sql) {
  const found = [], tokens = [...sql.matchAll(LEX)];
  tokens.forEach((m, i) => {
    const next = tokens[i + 1];
    if (m[0] !== ':' || !next?.[5] || /[\w:\])]/.test(sql[m.index - 1] || '')) return;
    found.push({name:next[5], start:m.index, end:next.index + next[0].length});
  });
  return found;
}
const parameterValues = new Map();
function askParameters(names) {
  return new Promise(done => {
    let answer = null;
    const inputs = names.map(name => {
      const [text, nul] = parameterValues.get(name) || ['', false];
      const input = el('input', {value:text, name}), box = el('input', {type:'checkbox', checked:nul});
      input.oninput = () => box.checked = false;
      return {name, input, box};
    });
    const formEl = el('form', {}, ...inputs.map(x => el('label', {}, x.name, el('span', {className:'row'}, x.input, x.box, 'NULL'))),
      el('p', {className:'actions'}, closeButton(), el('button', {className:'primary', textContent:'Exécuter'})));
    const d = modal('Paramètres de la requête', formEl);
    formEl.onsubmit = e => {
      e.preventDefault();
      answer = new Map(inputs.map(x => [x.name, x.box.checked ? null : x.input.value]));
      inputs.forEach(x => parameterValues.set(x.name, [x.input.value, x.box.checked]));
      d.close();
    };
    d.addEventListener('close', () => done(answer));
    inputs[0].input.focus();
  });
}
fillParameters = async function (sql, kind) {
  const parameters = isSql(kind) ? findParameters(sql) : [];
  if (!parameters.length) return sql;
  const values = await askParameters([...new Set(parameters.map(p => p.name))]);
  if (!values) return null;
  // Un nombre reste un nombre ; « 007 » ou « 1e3 » restent du texte.
  const write_ = v => v === null ? 'NULL' : /^-?(0|[1-9]\d{0,14})(\.\d+)?$/.test(v) ? (v[0] === '-' ? `(${v})` : v) : literal(kind, v);
  for (const p of [...parameters].reverse()) sql = sql.slice(0, p.start) + write_(values.get(p.name)) + sql.slice(p.end);
  return sql;
};

/* Ctrl/Cmd + Maj + Entrée : l'instruction sous le curseur */
function statementAtCursor() {
  const box = $('#sql'), sql = box.value, at = box.selectionStart, kind = current()?.cfg.kind;
  // Corps de déclencheur ou de fonction : un découpage pourrait n'en exécuter qu'un morceau.
  if (/\bcreate\b[^;]*\b(trigger|procedure|function|event)\b|\bdelimiter\b/i.test(sql)) throw new Error('Ce texte contient un déclencheur ou une fonction : sélectionnez ce que vous voulez exécuter.');
  if (ambiguous(sql, kind)) throw new Error('Commentaire ou guillemet ambigu : sélectionnez l’instruction à exécuter.');
  const all = splitStatements(sql);
  // Après le « ; » final, sur la même ligne, le curseur désigne encore l'instruction qui précède.
  return all.find((s, i) => at <= s.end || !sql.slice(s.end, at).includes('\n') && !(all[i + 1] && at > all[i + 1].start && sql.slice(all[i + 1].start, at).trim())) || all.at(-1);
}
const runStatement = guard(async () => {
  if (!current()) return openDialog();
  if (!isSql(current().cfg.kind)) throw new Error('Disponible pour les bases SQL. Sélectionnez le texte à exécuter.');
  const statement = statementAtCursor(); if (!statement) return;
  const box = $('#sql');
  box.focus(); box.setSelectionRange(statement.start, statement.end);  // montre ce qui part
  await run();
});
$('#sql').addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key === 'Enter') { e.preventDefault(); e.stopImmediatePropagation(); runStatement(); }
}, true);
const plainKeys = $('#sql').onkeydown;
$('#sql').onkeydown = e => { if (!(e.shiftKey && e.key === 'Enter' && (e.ctrlKey || e.metaKey))) plainKeys(e); };
$('#run').title = 'Ctrl/Cmd + Entrée : tout ou la sélection. Avec Maj : l’instruction sous le curseur.';

/* Colonnes : filtrer, masquer, redimensionner */
let filtersOn = false;
function matches(value, filter) {
  const f = filter.trim().toLowerCase(), v = value === null ? 'null' : String(value).toLowerCase();
  if (!f) return true;
  if (f === 'null') return value === null;
  if (f[0] === '=') return v === f.slice(1);
  if (f[0] === '!') return !v.includes(f.slice(1));
  const compare = f.match(/^([<>]=?)\s*(.+)$/);
  if (compare) {
    if (value === null) return false;
    const [, op, right] = compare;
    const d = isNum(value) && isNum(right) ? value - right : v.localeCompare(right, 'fr', {numeric:true});
    return op === '>' ? d > 0 : op === '<' ? d < 0 : op === '>=' ? d >= 0 : d <= 0;
  }
  return v.includes(f);
}
const visibleAnywhere = visible;
visible = function (res) {
  const rows = visibleAnywhere(res), active_ = Object.entries(res.filters || {}).filter(([, f]) => f.trim());
  return active_.length ? rows.filter(r => active_.every(([i, f]) => matches(r[i], f))) : rows;
};
exported = function (res) {
  const keep = res.columns.map((_, i) => i).filter(i => !res.hidden?.has(i));
  return {columns:keep.map(i => res.columns[i]), rows:visible(res).map(r => keep.map(i => r[i]))};
};
const columnStyle = el('style');
document.head.append(columnStyle, el('style', {textContent:'#out thead{position:sticky;top:0;z-index:1}#out thead th{position:relative;top:auto}.grip{position:absolute;right:0;top:0;bottom:0;width:6px;cursor:col-resize}.colfilter{width:100%;min-width:60px;padding:1px 6px;font:inherit}'}));
function styleColumns(res) {
  const rule = (i, css) => `#out table tr>*:nth-child(${i + 2}){${css}}`;
  columnStyle.textContent = [...(res.hidden || [])].map(i => rule(i, 'display:none')).join('')
    + Object.entries(res.widths || {}).map(([i, w]) => rule(+i, `width:${w}px;min-width:${w}px;max-width:${w}px`)).join('');
}
const gridBeforeColumns = grid;
grid = function (res, rows) {
  gridBeforeColumns(res, rows);
  res.widths ||= {}; res.filters ||= {}; res.hidden ||= new Set();
  styleColumns(res);
  const head = $('#out thead tr'); if (!head) return;
  [...head.cells].slice(1).forEach((th, i) => {
    const grip = el('span', {className:'grip', title:'Glisser pour redimensionner', onclick:e => e.stopPropagation()});
    grip.onpointerdown = e => {
      e.preventDefault(); e.stopPropagation(); grip.setPointerCapture(e.pointerId);
      const from = e.clientX, width = th.getBoundingClientRect().width;
      grip.onpointermove = m => { res.widths[i] = Math.max(40, Math.round(width + m.clientX - from)); styleColumns(res); };
      grip.onpointerup = () => grip.onpointermove = null;
    };
    th.append(grip);
  });
  if (!filtersOn) return;
  head.after(el('tr', {}, el('th'), ...res.columns.map((c, i) => el('th', {}, el('input', {className:'colfilter', value:res.filters[i] || '', placeholder:'filtrer', title:'texte, =exact, !exclu, >10, <=5, NULL',
    oninput:e => {
      res.filters[i] = e.target.value;
      const at = e.target.selectionStart, scroll = $('#out').scrollLeft;
      show();
      const again = $$('.colfilter')[i]; again?.focus(); again?.setSelectionRange(at, at); $('#out').scrollLeft = scroll;
    }})))));
};
const bFilters = el('button', {textContent:'Filtres', title:'Filtrer colonne par colonne'}), bColumns = el('button', {textContent:'Colonnes'});
toolbar(bFilters, bColumns);
bFilters.onclick = () => {
  filtersOn = !filtersOn; bFilters.classList.toggle('primary', filtersOn);
  if (!filtersOn && result()) result().filters = {};
  show();
};
bColumns.onclick = () => {
  const res = result(); if (!res?.columns.length) return;
  res.hidden ||= new Set();
  const boxes = res.columns.map((c, i) => el('input', {type:'checkbox', checked:!res.hidden.has(i), onchange:e => { e.target.checked ? res.hidden.delete(i) : res.hidden.add(i); styleColumns(res); }}));
  modal('Colonnes affichées', el('small', {textContent:'Les colonnes masquées ne sont pas exportées.'}), ...boxes.map((b, i) => el('label', {className:'check'}, b, ' ' + res.columns[i])),
    el('p', {className:'actions'}, el('button', {textContent:'Tout afficher', onclick:() => { res.hidden.clear(); boxes.forEach(b => b.checked = true); styleColumns(res); }}), closeButton()));
};

/* Bibliothèque : favoris nommés « Dossier/Nom », exportables */
const sideBeforeLibrary = side, openFolders = new Set();
side = function () {
  if (view !== 'saved') return sideBeforeLibrary();
  const box = $('#side'), f = $('#filter').value.toLowerCase(), all = read('favorites', []);
  box.replaceChildren();
  const list = all.filter(x => (x.name + x.sql).toLowerCase().includes(f)).sort((a, b) => a.name.localeCompare(b.name, 'fr'));
  const item = x => el('div', {className:'item'}, el('button', {textContent:'★ ' + x.name.slice(x.name.lastIndexOf('/') + 1), title:x.sql, onclick:() => addTab(x.sql, x.name)}),
    el('button', {className:'flat', textContent:'×', title:'Supprimer', onclick:async () => { if (await uiConfirm('Supprimer « ' + x.name + ' » ?')) { write('favorites', read('favorites', []).filter(y => y.name !== x.name)); side(); } }}));
  const folders = new Map();
  for (const x of list) {
    const at = x.name.lastIndexOf('/'), folder = at > 0 ? x.name.slice(0, at) : '';
    folders.has(folder) ? folders.get(folder).push(x) : folders.set(folder, [x]);
  }
  for (const [folder, items] of folders) {
    if (!folder) { box.append(...items.map(item)); continue; }
    const d = el('details', {open:!!f || openFolders.has(folder)}, el('summary', {textContent:'📁 ' + folder}), el('div', {style:'padding-left:12px'}, ...items.map(item)));
    d.ontoggle = () => d.open ? openFolders.add(folder) : openFolders.delete(folder);
    box.append(d);
  }
  if (!list.length) box.append(el('div', {className:'empty', textContent:'Aucun favori. Utilisez ☆ Favori au-dessus de l’éditeur ; « Dossier/Nom » le range dans un dossier.'}));
  box.append(el('div', {className:'row'},
    el('button', {className:'flat', textContent:'Exporter', onclick:() => download('favoris-sqlai.json', JSON.stringify(read('favorites', []), null, 2), 'application/json')}),
    el('button', {className:'flat', textContent:'Importer', onclick:() => pickFile('.json', guard(async (name, text) => {
      const items = JSON.parse(text);
      if (!Array.isArray(items) || !items.every(x => typeof x?.name === 'string' && typeof x?.sql === 'string')) throw new Error('Fichier de favoris invalide.');
      const names = new Set(items.map(x => x.name)), current_ = read('favorites', []), replaced = current_.filter(x => names.has(x.name)).length;
      if (replaced && !await uiConfirm(`${replaced} favori(s) du même nom seront remplacés. Continuer ?`)) return;
      write('favorites', [...items.map(({name, sql}) => ({name, sql})), ...current_.filter(x => !names.has(x.name))]); side();
    }))})));
};
$('#filter').oninput = () => side();
(window.extraCommands ||= []).push(['Exécuter l’instruction sous le curseur', runStatement, 'Ctrl+Maj+Entrée']);
