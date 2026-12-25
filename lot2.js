/* Lot 2 : diagramme, EXPLAIN visuel, sauvegarde, concepteur */
const need = () => { if (!current()) { openDialog(); return null; } return $('#conns').value; };
const toolRow = el('div', {className:'row', style:'flex-wrap:wrap'});
$('#filter').before(toolRow);
function addTool(label, action) {
  toolRow.append(el('button', {textContent:label, onclick:action}));
  (window.extraCommands ||= []).push([label, action]);
}

/* 6. Diagramme des relations */
async function diagram() {
  const id = need(); if (!id) return;
  const links = await api('relations', {id}), c = current(), all = (c.schema || []).filter(t => t.type === 'table');
  const key = (s, t) => s + '\u0000' + t, byKey = new Map(all.map(t => [key(t.schema, t.name), t]));
  const depth = new Map(all.map(t => [key(t.schema, t.name), 0]));
  for (let i = 0; i < all.length; i++) for (const l of links) {
    const a = key(l.schema, l.table), b = key(l.ref_schema, l.ref_table);
    if (a !== b && depth.has(a) && depth.has(b)) depth.set(a, Math.min(all.length, Math.max(depth.get(a), depth.get(b) + 1)));
  }
  const levels = [...new Set(depth.values())].sort((a, b) => a - b), pos = new Map(), W = 210, ROW = 17;
  let width = 0, height = 0;
  levels.forEach((level, x) => {
    let y = 20;
    for (const [k, d] of depth) if (d === level) { const h = 28 + byKey.get(k).columns.length * ROW; pos.set(k, {x:20 + x * (W + 90), y, h}); y += h + 30; }
    height = Math.max(height, y); width = 40 + (x + 1) * (W + 90);
  });
  const rowY = (k, column) => pos.get(k).y + 28 + Math.max(0, byKey.get(k).columns.findIndex(x => x.name === column)) * ROW + 8;
  let svg = '';
  for (const l of links) {
    const a = key(l.schema, l.table), b = key(l.ref_schema, l.ref_table); if (!pos.has(a) || !pos.has(b)) continue;
    const from = pos.get(a), to = pos.get(b), right = from.x > to.x;
    const x1 = from.x + (right ? 0 : W), x2 = to.x + W, y1 = rowY(a, l.column), y2 = rowY(b, l.ref_column || byKey.get(b).columns.find(x => x.pk)?.name), bend = right ? (x1 + x2) / 2 : Math.max(x1, x2) + 50;
    svg += `<path d="M${x1} ${y1} C${bend} ${y1},${bend} ${y2},${x2} ${y2}" fill="none" stroke="var(--accent)" stroke-width="1.5"/><circle cx="${x2}" cy="${y2}" r="4" fill="var(--accent)"/>`;
  }
  for (const [k, p] of pos) {
    const t = byKey.get(k);
    svg += `<g data-table="${all.indexOf(t)}" style="cursor:pointer"><rect x="${p.x}" y="${p.y}" width="${W}" height="${p.h}" rx="8" fill="var(--panel)" stroke="var(--line)"/><text x="${p.x + 10}" y="${p.y + 18}" font-weight="700" fill="var(--text)">${esc(t.name)}</text>`
      + t.columns.map((col, i) => `<text x="${p.x + 10}" y="${p.y + 40 + i * ROW}" font-size="11" fill="var(--dim)">${col.pk ? '⚷ ' : ''}${esc((col.name + '  ' + (col.type || '')).slice(0, 30))}</text>`).join('') + '</g>';
  }
  const box = el('div', {style:'overflow:auto;max-height:65vh;width:85vw'});
  let zoom = 1;
  const draw = () => box.innerHTML = `<svg width="${width * zoom}" height="${height * zoom}" viewBox="0 0 ${width} ${height}">${svg}</svg>`;
  draw();
  const d = modal(`Relations : ${all.length} table(s), ${links.length} lien(s)`, box, el('p', {className:'actions'},
    el('button', {textContent:'−', onclick:() => { zoom /= 1.25; draw(); }}), el('button', {textContent:'+', onclick:() => { zoom *= 1.25; draw(); }}), closeButton()));
  d.style.width = 'auto';
  box.onclick = e => { const g = e.target.closest('[data-table]'); if (g) { d.close(); d.remove(); openTable(all[g.dataset.table]); } };
}
addTool('Relations', guard(diagram));

/* 7. EXPLAIN visuel et comparaison */
let reference = null;
const planTree = n => el('details', {open:true}, el('summary', {}, el('b', {textContent:n.label}), el('span', {textContent:'  ' + n.detail, style:'color:var(--dim)'})),
  el('div', {style:'padding-left:18px;border-left:2px solid var(--line);margin-left:6px'}, ...n.children.map(planTree)));
async function showPlan() {
  const id = need(); if (!id) return;
  const box = $('#sql'), sql = (box.value.slice(box.selectionStart, box.selectionEnd) || box.value).trim();
  if (!sql) return;
  const tree = await api('plan', {id, sql});
  const side = (title, t, query) => el('div', {style:'flex:1;min-width:320px;overflow:auto'}, el('h4', {textContent:title, title:query}), planTree(t));
  const panes = el('div', {style:'display:flex;gap:16px;max-height:60vh;overflow:auto;width:80vw'}, ...(reference ? [side('Référence', reference.tree, reference.sql)] : []), side('Plan actuel', tree, sql));
  const d = modal('Plan d’exécution (la requête n’est pas exécutée)', panes, el('p', {className:'actions'},
    el('button', {textContent:'Définir comme référence', onclick:() => { reference = {tree, sql}; d.close(); say('Référence enregistrée : relancez Explain pour comparer'); }}),
    ...(reference ? [el('button', {textContent:'Oublier la référence', onclick:() => { reference = null; d.close(); }})] : []), closeButton()));
  d.style.width = 'auto';
}
$('#explain').onclick = guard(showPlan);

/* 9. Sauvegarde et restauration */
function backups() {
  const id = need(); if (!id) return;
  const c = current(), info = el('div', {style:'white-space:pre-wrap;margin:8px 0'});
  const work = fn => async () => { info.textContent = 'En cours…'; try { await fn(); } catch (e) { info.textContent = e.message; } };
  const file = el('input', {type:'file', accept:'.db,.sqlite,.sql'});
  modal('Sauvegarde : ' + c.cfg.name,
    el('button', {className:'primary', textContent:'Sauvegarder maintenant', onclick:work(async () => { const r = await api('backup', {id}); info.textContent = `✓ ${r.path}\n${(r.size / 1024).toFixed(1)} Ko`; })}),
    el('h4', {textContent:'Restaurer (remplace les données actuelles)'}), file,
    el('button', {textContent:'Restaurer ce fichier', onclick:work(async () => {
      const f = file.files[0]; if (!f) throw new Error('Choisissez un fichier.');
      if (await uiPrompt(`La base « ${c.cfg.name} » sera écrasée. Tapez RESTAURER pour confirmer.`) !== 'RESTAURER') return info.textContent = 'Annulé.';
      const content = await new Promise(ok => { const r = new FileReader(); r.onload = () => ok(r.result.split(',')[1] || ''); r.readAsDataURL(f); });
      const r = await api('restore', {id, content}); info.textContent = '✓ Restauré. Copie de l’état précédent :\n' + r.safety; loadSchema(id);
    })}), info, el('p', {className:'actions'}, closeButton()));
}
addTool('Sauvegarde', backups);

/* 10. Concepteur de tables et d'index : génère le SQL, à relire puis exécuter */
function designer() {
  if (!need()) return;
  const kind = current().cfg.kind, q = n => quote(kind, n), tables = (current().schema || []).filter(t => t.type === 'table');
  const types = {sqlite:['INTEGER','TEXT','REAL','BLOB','NUMERIC'], postgresql:['integer','bigint','text','varchar(255)','numeric(12,2)','boolean','date','timestamptz','jsonb','uuid'], mysql:['INT','BIGINT','VARCHAR(255)','TEXT','DECIMAL(12,2)','BOOLEAN','DATE','DATETIME','JSON']}[kind];
  const mode = el('select', {}, ...['Nouvelle table', 'Ajouter des colonnes', 'Nouvel index'].map((t, i) => new Option(t, i)));
  const table = el('select', {}, ...tables.map((t, i) => new Option((kind === 'sqlite' ? '' : t.schema + '.') + t.name, i)));
  const name = el('input', {placeholder:'nom'}), unique = el('input', {type:'checkbox'}), body = el('div');
  const column = () => {
    const n = el('input', {placeholder:'colonne'}), t = el('select', {}, ...types.map(x => new Option(x))), nn = el('input', {type:'checkbox'}), pk = el('input', {type:'checkbox'});
    const row = el('div', {className:'row', style:'margin:4px 0'}, n, t, nn, 'obligatoire', ...(mode.value === '0' ? [pk, 'clé'] : []));
    row.get = () => ({name:n.value.trim(), type:t.value, nn:nn.checked, pk:pk.checked}); return row;
  };
  const draw = () => {
    name.hidden = mode.value === '1'; table.hidden = mode.value === '0';
    if (mode.value === '2') {
      const cols = tables[table.value]?.columns || [];
      body.replaceChildren(el('label', {className:'check'}, unique, ' Unique'), ...cols.map(c => el('label', {className:'check'}, el('input', {type:'checkbox', value:c.name}), ' ' + c.name)));
    } else {
      const list = el('div', {}, column());
      body.replaceChildren(list, el('button', {textContent:'+ Colonne', onclick:() => list.append(column())}));
      body.list = list;
    }
  };
  mode.onchange = table.onchange = draw; draw();
  const d = modal('Concepteur', el('div', {className:'row'}, mode, table, name), body, el('p', {className:'actions'}, closeButton(), el('button', {className:'primary', textContent:'Générer le SQL', onclick:() => {
    const t = tables[table.value]; let sql;
    if (mode.value !== '0' && !t) return uiAlert('Aucune table.');
    if (mode.value !== '1' && !name.value.trim()) return uiAlert('Donnez un nom.');
    if (mode.value === '2') {
      const cols = [...body.querySelectorAll('input[value]')].filter(x => x !== unique && x.checked && x.value !== 'on').map(x => q(x.value));
      if (!cols.length) return uiAlert('Choisissez au moins une colonne.');
      // SQLite préfixe l'index, PostgreSQL et MySQL préfixent la table
      sql = `CREATE ${unique.checked ? 'UNIQUE ' : ''}INDEX ${q(name.value.trim())} ON ${kind === 'sqlite' ? q(t.name) : fullName(kind, t)} (${cols.join(', ')});`;
    } else {
      const cols = [...body.list.children].map(r => r.get()).filter(c => c.name);
      if (!cols.length) return uiAlert('Ajoutez au moins une colonne.');
      const def = c => `${q(c.name)} ${c.type}${c.nn ? ' NOT NULL' : ''}`;
      if (mode.value === '1') sql = cols.map(c => `ALTER TABLE ${fullName(kind, t)} ADD COLUMN ${def(c)};`).join('\n');
      else {
        const pk = cols.filter(c => c.pk).map(c => q(c.name));
        sql = `CREATE TABLE ${q(name.value.trim())} (\n  ${[...cols.map(def), ...(pk.length ? [`PRIMARY KEY (${pk.join(', ')})`] : [])].join(',\n  ')}\n);`;
      }
    }
    d.close(); addTab(sql, 'Concepteur'); say('Relisez le SQL puis exécutez-le');
  }})));
}
addTool('Concepteur', designer);
