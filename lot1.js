/* Lot 1 : lignes, import, Excel, test de connexion, palette, profils */
function modal(title, ...content) {
  const d = el('dialog', {className:'modal'}, el('h3', {textContent:title}), ...content);
  d.onclose = () => d.remove(); document.body.append(d); d.showModal(); return d;
}
const closeButton = () => el('button', {type:'button', textContent:'Fermer', onclick:e => e.target.closest('dialog').close()});
function toolbar(...items) { $('#rset').parentNode.querySelector('.push').before(...items); }
function pickFile(accept, done) {
  const i = el('input', {type:'file', accept, onchange:async () => i.files[0] && done(i.files[0].name, await i.files[0].text())});
  i.click();
}
const saveBlob = (name, blob) => download(name, blob);
const guard = fn => async (...a) => { try { await fn(...a); } catch (e) { await uiAlert(e.message); } };

/* 1. Ajouter, dupliquer, supprimer des lignes */
let chosen = new Set(), chosenFor = null;
const tableCtx = () => {
  const src = tabs[active].table && tabs[active].data?.source, c = src && conns.get(src.id);
  return c && !c.cfg.readonly && src.table.type === 'table' ? {src, c, res:result()} : null;
};
const ref = src => ({id:src.id, schema:src.table.schema, table:src.table.name});
const confirmProd = c => c.cfg.env !== 'prod' || uiConfirm('Écriture sur une base de PRODUCTION. Continuer ?');
const bAdd = el('button', {textContent:'+ Ligne'}), bDup = el('button', {textContent:'Dupliquer'}), bDel = el('button', {textContent:'Supprimer'}), bImp = el('button', {textContent:'Importer'});
toolbar(bAdd, bDup, bDel, bImp);
function rowButtons() {
  const t = tableCtx();
  for (const b of [bAdd, bDup, bDel, bImp]) b.hidden = !t;
  bDup.disabled = chosen.size !== 1; bDel.disabled = !chosen.size || !t?.src.table.columns.some(c => c.pk);
}
const baseGrid = grid, baseShow = show;
grid = function (res, rows) {
  baseGrid(res, rows);
  if (!tableCtx()) return;
  $$('#out tbody tr').forEach((tr, n) => {
    const row = rows[n], cell = tr.firstChild;
    const mark = () => tr.style.outline = chosen.has(row) ? '2px solid var(--accent)' : '';
    cell.title = 'Cliquer pour sélectionner la ligne'; cell.style.cursor = 'pointer';
    cell.onclick = () => { chosen.has(row) ? chosen.delete(row) : chosen.add(row); mark(); rowButtons(); };
    mark();
  });
};
show = function () {
  if (chosenFor !== result()) { chosen = new Set(); chosenFor = result(); }
  baseShow(); rowButtons();
};
function reload() { browse(tabs[active].table.page); }
function rowForm(source) {
  const {src, c} = tableCtx(), cols = src.table.columns, res = result(), err = el('div', {className:'err'});
  const inputs = cols.map(col => {
    const v = source && !col.pk ? source[res.columns.indexOf(col.name)] : undefined;
    const input = el('input', {placeholder:'valeur par défaut', value:v ?? ''});
    const nul = el('input', {type:'checkbox', checked:v === null, title:'NULL'});
    input.oninput = () => nul.checked = false;
    return {col, input, nul, keep:v === ''};
  });
  const form = el('form', {}, ...inputs.map(x => el('label', {}, (x.col.pk ? '⚷ ' : '') + x.col.name,
    el('span', {className:'row'}, x.input, x.nul, 'NULL'))), err,
    el('p', {className:'actions'}, closeButton(), el('button', {className:'primary', textContent:'Insérer'})));
  const d = modal('Nouvelle ligne : ' + src.table.name, form);
  form.onsubmit = async e => {
    e.preventDefault();
    const values = Object.fromEntries(inputs.filter(x => x.nul.checked || x.input.value !== '' || x.keep).map(x => [x.col.name, x.nul.checked ? null : x.input.value]));
    if (!await confirmProd(c)) return;
    try { await api('insert_row', {...ref(src), values}); d.close(); reload(); } catch (x) { err.textContent = x.message; }
  };
}
bAdd.onclick = () => rowForm();
bDup.onclick = () => rowForm([...chosen][0]);
bDel.onclick = guard(async () => {
  const {src, c, res} = tableCtx(), keys = src.table.columns.filter(k => k.pk);
  if (!await uiConfirm(`Supprimer définitivement ${chosen.size} ligne(s) de ${src.table.name} ?`) || !await confirmProd(c)) return;
  await api('delete_rows', {...ref(src), keys:[...chosen].map(r => Object.fromEntries(keys.map(k => [k.name, r[res.columns.indexOf(k.name)]])))});
  reload();
});

/* 2. Import CSV/JSON et export Excel */
bImp.onclick = () => {
  const {src, c} = tableCtx();
  pickFile('.csv,.tsv,.json', guard(async (name, text) => {
    if (!await uiConfirm(`Importer « ${name} » dans ${src.table.name} ? Les champs CSV vides deviennent NULL.`) || !await confirmProd(c)) return;
    const r = await api('import_file', {...ref(src), text, format:name.toLowerCase().endsWith('.json') ? 'json' : 'csv'});
    reload(); await uiAlert(r.count + ' ligne(s) importée(s).');
  }));
};
const bXlsx = el('button', {textContent:'Excel', disabled:true});
$('#json').after(bXlsx);
new MutationObserver(() => bXlsx.disabled = $('#json').disabled).observe($('#json'), {attributes:true});
bXlsx.onclick = guard(async () => {
  const r = exported(result()), {data} = await api('xlsx', {columns:r.columns, rows:r.rows});
  saveBlob('resultat.xlsx', new Blob([Uint8Array.from(atob(data), ch => ch.charCodeAt(0))]));
});

/* 3. Tester la connexion */
function formConfig() {
  const cfg = Object.fromEntries(new FormData(form));
  for (const k of ['create', 'readonly', 'save', 'vault']) cfg[k] = form.elements[k].checked;
  return cfg;
}
const bTest = el('button', {type:'button', textContent:'Tester'});
$('#form .actions').prepend(bTest);
bTest.onclick = async () => {
  $('#ferr').textContent = 'Test en cours…';
  try { await api('test', formConfig()); $('#ferr').textContent = '✓ Connexion réussie'; } catch (e) { $('#ferr').textContent = e.message; }
};

/* 4. Palette de commandes et raccourcis */
const commands = () => [
  ['Exécuter la requête', () => run(), 'Ctrl+Entrée'], ['Nouvel onglet', () => addTab(), 'Alt+T'], ['Fermer l’onglet', closeTab, 'Alt+W'],
  ['Formater le SQL', () => $('#format').click()], ['Explain', () => $('#explain').click()], ['Ajouter aux favoris', star],
  ['Nouvelle connexion', openDialog], ['Actualiser le schéma', () => $('#refresh').click()], ['Changer de thème', () => $('#theme').click()],
  ...(window.extraCommands || []).filter(c => !c[3] || !current() || c[3].includes(current().cfg.kind)),
  ...(current()?.schema || []).map(t => ['Ouvrir la table ' + t.name, () => openTable(t)]),
  ...read('favorites', []).map(f => ['Favori : ' + f.name, () => addTab(f.sql, f.name)])];
function closeTab() { if (tabs.length > 1) { tabs.splice(active, 1); select(Math.min(active, tabs.length - 1)); persist(); } }
function palette() {
  const input = el('input', {placeholder:'Tapez une commande ou un nom de table…', style:'width:100%'}), list = el('div', {style:'max-height:50vh;overflow:auto;margin-top:8px'});
  const d = modal('Commandes', input, list);
  let found = [], n = 0;
  const go = i => { const f = found[i]; if (f) { d.close(); d.remove(); f[1](); } };
  const draw = () => list.replaceChildren(...found.map((f, i) => el('div', {className:'item'}, el('button', {className:i === n ? 'primary' : 'flat', textContent:f[0] + (f[2] ? '  ·  ' + f[2] : ''), onclick:() => go(i)}))));
  const search = () => { found = commands().filter(f => f[0].toLowerCase().includes(input.value.toLowerCase())).slice(0, 40); n = 0; draw(); };
  input.oninput = search;
  input.onkeydown = e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); n = (n + (e.key === 'ArrowDown' ? 1 : -1) + found.length) % (found.length || 1); draw(); list.children[n]?.scrollIntoView({block:'nearest'}); }
    if (e.key === 'Enter') { e.preventDefault(); go(n); }
  };
  search();
}
document.addEventListener('keydown', e => {
  if ($('dialog[open]')) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); palette(); }
  if (e.altKey && e.code === 'KeyT') { e.preventDefault(); addTab(); }
  if (e.altKey && e.code === 'KeyW') { e.preventDefault(); closeTab(); }
});

/* 5. Import et export des profils */
const bOut = el('button', {type:'button', textContent:'Exporter les profils'}), bIn = el('button', {type:'button', textContent:'Importer des profils'});
$('#form .actions').before(el('p', {className:'row'}, bOut, bIn));
bOut.onclick = guard(async () => saveBlob('profils-sqlai.json', new Blob([JSON.stringify(await api('saved'), null, 2)], {type:'application/json'})));
bIn.onclick = () => pickFile('.json', guard(async (name, text) => {
  const r = await api('import_profiles', {profiles:JSON.parse(text)});
  $('#dlg').close(); await openDialog(); $('#ferr').textContent = r.count + ' profil(s) importé(s).';
}));
document.head.append(el('style', {textContent:'.modal{max-height:90vh;overflow:auto}.modal .row input:not([type=checkbox]){flex:1;min-width:0}'}));
rowButtons();
