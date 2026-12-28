/* Lot 2 : diagramme, EXPLAIN visuel, sauvegarde, concepteur */
const need = () => { if (!current()) { openDialog(); return null; } return $('#conns').value; };
const SQL_ENGINES = ['sqlite', 'postgresql', 'mysql'];
const toolMenu = el('div', {id:'toolmenu', hidden:true});
const toolButton = el('button', {id:'tools', textContent:'🛠 Outils ▾', style:'width:100%'});
const toolBox = el('div', {style:'position:relative'}, toolButton, toolMenu);
$('#filter').before(toolBox);
document.head.append(el('style', {textContent:'#toolmenu{position:absolute;left:0;right:0;top:100%;z-index:6;display:flex;flex-direction:column;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:4px;box-shadow:0 8px 24px #0003}#toolmenu button{border:0;text-align:left}'}));
const supports = kinds => !kinds || !current() || kinds.includes(current().cfg.kind);
toolButton.onclick = () => {
  for (const b of toolMenu.children) b.hidden = !supports(b.kinds);
  toolMenu.hidden = !toolMenu.hidden;
};
document.addEventListener('click', e => { if (!toolBox.contains(e.target)) toolMenu.hidden = true; });
document.addEventListener('keydown', e => { if (e.key === 'Escape') toolMenu.hidden = true; });
function addTool(label, action, kinds) {
  const button = el('button', {textContent:label, onclick:() => { toolMenu.hidden = true; action(); }});
  button.kinds = kinds;
  toolMenu.append(button);
  (window.extraCommands ||= []).push([label, action, undefined, kinds]);
}

/* 6. Diagramme des relations */
const ER_W = 220, ER_ROW = 17, ER_HEAD = 28;
const erKey = (schema, table) => schema + '\u0000' + table;

// Placement par niveaux de dépendance ; un niveau trop haut est réparti sur plusieurs colonnes.
function erLayout(tables, links, keysOnly) {
  const linked = new Set(links.flatMap(l => [erKey(l.schema, l.table) + '\u0000' + l.column, erKey(l.ref_schema, l.ref_table) + '\u0000' + l.ref_column]));
  const nodes = new Map(tables.map(t => {
    const k = erKey(t.schema, t.name);
    const columns = keysOnly ? t.columns.filter(c => c.pk || linked.has(k + '\u0000' + c.name)) : t.columns;
    return [k, {table:t, columns, depth:0, w:ER_W, h:ER_HEAD + Math.max(columns.length, 1) * ER_ROW + 4}];
  }));
  const edges = links.map(l => ({...l, from:nodes.get(erKey(l.schema, l.table)), to:nodes.get(erKey(l.ref_schema, l.ref_table))})).filter(e => e.from && e.to);
  for (let i = 0; i < Math.min(nodes.size, 40); i++) {
    let changed = false;
    for (const e of edges) if (e.from !== e.to && e.from.depth <= e.to.depth) { e.from.depth = e.to.depth + 1; changed = true; }
    if (!changed) break;
  }
  const area = [...nodes.values()].reduce((sum, n) => sum + (n.w + 90) * (n.h + 30), 0);
  const tallest = Math.max(700, Math.sqrt(area / 1.6));
  let x = 20, width = 40, height = 40;
  for (const depth of [...new Set([...nodes.values()].map(n => n.depth))].sort((a, b) => a - b)) {
    let y = 20;
    for (const n of [...nodes.values()].filter(n => n.depth === depth)) {
      if (y > 20 && y + n.h > tallest) { x += ER_W + 90; y = 20; }
      n.x = x; n.y = y; y += n.h + 30;
      width = Math.max(width, x + n.w + 70); height = Math.max(height, y);
    }
    x += ER_W + 90;
  }
  return {nodes:[...nodes.values()], edges, width, height};
}

const erRow = (node, column) => ER_HEAD + Math.max(0, node.columns.findIndex(c => c.name === column)) * ER_ROW + 9;

function erSvg(g, colors) {
  let out = `<rect width="100%" height="100%" fill="${colors.bg}"/>`;
  for (const e of g.edges) {
    const ref = e.ref_column || e.to.columns.find(c => c.pk)?.name;
    const y1 = e.from.y + erRow(e.from, e.column), y2 = e.to.y + erRow(e.to, ref);
    const x1 = e.from.x + (e.from.x > e.to.x ? 0 : ER_W), x2 = e.to.x + (e.from.x < e.to.x ? 0 : ER_W);
    const bend = e.from.x === e.to.x ? x1 + 50 : (x1 + x2) / 2;
    out += `<path d="M${x1} ${y1} C${bend} ${y1},${bend} ${y2},${x2} ${y2}" fill="none" stroke="${colors.accent}" stroke-width="1.5"/><circle cx="${x2}" cy="${y2}" r="4" fill="${colors.accent}"/>`;
  }
  g.nodes.forEach((n, i) => {
    out += `<g data-node="${i}" style="cursor:pointer"><rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="8" fill="${colors.panel}" stroke="${colors.line}"/>`
      + `<text x="${n.x + 10}" y="${n.y + 18}" font-size="13" font-weight="700" fill="${colors.text}">${esc(n.table.name.slice(0, 28))}</text>`
      + n.columns.map((c, j) => `<text x="${n.x + 10}" y="${n.y + ER_HEAD + 13 + j * ER_ROW}" font-size="11" fill="${colors.dim}">${c.pk ? '⚷ ' : ''}${esc((c.name + '  ' + (c.type || '')).slice(0, 32))}</text>`).join('') + '</g>';
  });
  return out;
}

const erColors = () => {
  const style = getComputedStyle(document.documentElement);
  return Object.fromEntries(['bg', 'panel', 'line', 'text', 'dim', 'accent'].map(n => [n, style.getPropertyValue('--' + n).trim()]));
};
const erFile = (g, zoomW, zoomH) => `<svg xmlns="http://www.w3.org/2000/svg" width="${zoomW}" height="${zoomH}" viewBox="0 0 ${g.width} ${g.height}" font-family="Arial, sans-serif">${erSvg(g, erColors())}</svg>`;

function erDrawio(g) {
  // XML interdit la plupart des caractères de contrôle.
  const x = s => esc(String(s).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, ''));
  let cells = '<mxCell id="0"/><mxCell id="1" parent="0"/>';
  g.nodes.forEach((n, i) => {
    cells += `<mxCell id="t${i}" value="${x(esc(n.table.name))}" style="swimlane;html=1;startSize=${ER_HEAD};rounded=1;fillColor=#eeedfd;strokeColor=#4f46e5;" vertex="1" parent="1"><mxGeometry x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" as="geometry"/></mxCell>`;
    n.columns.forEach((c, j) => cells += `<mxCell id="t${i}c${j}" value="${x(esc((c.pk ? '⚷ ' : '') + c.name + '  ' + (c.type || '')))}" style="text;html=1;align=left;verticalAlign=middle;spacingLeft=8;fontSize=11;" vertex="1" parent="t${i}"><mxGeometry y="${ER_HEAD + j * ER_ROW}" width="${n.w}" height="${ER_ROW}" as="geometry"/></mxCell>`);
  });
  g.edges.forEach((e, k) => {
    const end = (node, column) => { const i = g.nodes.indexOf(node), j = node.columns.findIndex(c => c.name === column); return j < 0 ? 't' + i : `t${i}c${j}`; };
    cells += `<mxCell id="e${k}" style="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=ERone;startArrow=ERmany;" edge="1" parent="1" source="${end(e.from, e.column)}" target="${end(e.to, e.ref_column || e.to.columns.find(c => c.pk)?.name)}"><mxGeometry relative="1" as="geometry"/></mxCell>`;
  });
  return `<mxfile><diagram name="Relations"><mxGraphModel><root>${cells}</root></mxGraphModel></diagram></mxfile>`;
}

function erMermaid(g) {
  const names = new Map();
  g.nodes.forEach(n => {
    let base = n.table.name.replace(/\W/g, '_') || 'table', name = base, i = 2;
    while ([...names.values()].includes(name)) name = base + '_' + i++;
    names.set(n, name);
  });
  const word = s => String(s || 'text').replace(/[^\w]+/g, '_').replace(/^(?=\d)|^_*$/, 'c_');
  return 'erDiagram\n' + g.nodes.map(n => `    ${names.get(n)} {\n` + n.columns.map(c => `        ${word(c.type)} ${word(c.name)}${c.pk ? ' PK' : ''}\n`).join('') + '    }\n').join('')
    + g.edges.map(e => `    ${names.get(e.to)} ||--o{ ${names.get(e.from)} : "${e.column.replace(/"/g, '')}"\n`).join('');
}

async function erPng(g) {
  // Les navigateurs limitent la taille d'une image : réduire l'échelle pour les très grands schémas.
  const scale = Math.min(2, 16000 / Math.max(g.width, g.height), Math.sqrt(60e6 / (g.width * g.height)));
  const w = Math.round(g.width * scale), h = Math.round(g.height * scale);
  const url = URL.createObjectURL(new Blob([erFile(g, w, h)], {type:'image/svg+xml'}));
  try {
    const image = new Image(); image.src = url; await image.decode();
    const canvas = el('canvas', {width:w, height:h}); canvas.getContext('2d').drawImage(image, 0, 0);
    const blob = await new Promise(done => canvas.toBlob(done, 'image/png'));
    if (!blob) throw new Error('Image trop grande : filtrez les tables ou exportez en SVG.');
    return blob;
  } finally { URL.revokeObjectURL(url); }
}

async function diagram() {
  const id = need(); if (!id) return;
  const links = await api('relations', {id}), all = (current().schema || []).filter(t => t.type === 'table');
  const box = el('div', {id:'er'}), count = el('b'), search = el('input', {placeholder:'Isoler une table et ses voisines…'});
  const keys = el('input', {type:'checkbox', checked:all.length > 15});
  let graph, zoom = 1;
  const paintGraph = () => box.innerHTML = erFile(graph, graph.width * zoom, graph.height * zoom);
  const setZoom = (value, cx = box.clientWidth / 2, cy = box.clientHeight / 2) => {
    const next = Math.min(3, Math.max(0.05, value)), ratio = next / zoom;
    const left = (box.scrollLeft + cx) * ratio - cx, top = (box.scrollTop + cy) * ratio - cy;
    zoom = next; paintGraph(); box.scrollLeft = left; box.scrollTop = top;
  };
  const fit = () => setZoom(Math.min(1, (box.clientWidth - 4) / graph.width, (box.clientHeight - 4) / graph.height));
  const build = () => {
    const f = search.value.trim().toLowerCase();
    let shown = all;
    if (f) {
      const hits = new Set(all.filter(t => t.name.toLowerCase().includes(f)).map(t => erKey(t.schema, t.name))), near = new Set(hits);
      for (const l of links) {
        const a = erKey(l.schema, l.table), b = erKey(l.ref_schema, l.ref_table);
        if (hits.has(a)) near.add(b); if (hits.has(b)) near.add(a);
      }
      shown = all.filter(t => near.has(erKey(t.schema, t.name)));
    }
    graph = erLayout(shown, links, keys.checked);
    count.textContent = `${shown.length} table(s) sur ${all.length}, ${graph.edges.length} lien(s)`;
    paintGraph();
  };
  const name = () => 'relations-' + current().cfg.name.replace(/[^\p{L}\p{N}]+/gu, '-');
  const save = (label, ext, make) => el('button', {textContent:label, onclick:guard(async () => {
    if (!graph.nodes.length) throw new Error('Aucune table à exporter.');
    const value = await make();
    await saveBlob(`${name()}.${ext}`, value instanceof Blob ? value : new Blob([value]));
  })});
  const d = modal('Relations',
    el('div', {className:'bar'}, count, search, el('label', {className:'check'}, keys, ' Clés seulement'), el('span', {className:'push'}),
      el('button', {textContent:'−', title:'Réduire', onclick:() => setZoom(zoom / 1.25)}), el('button', {textContent:'+', title:'Agrandir', onclick:() => setZoom(zoom * 1.25)}),
      el('button', {textContent:'Ajuster', onclick:() => fit()}), el('button', {textContent:'Plein écran', onclick:() => { d.classList.toggle('full'); setTimeout(fit, 0); }})),
    box,
    el('div', {className:'bar'}, el('span', {textContent:'Exporter :'}), save('PNG', 'png', () => erPng(graph)), save('SVG', 'svg', () => erFile(graph, graph.width, graph.height)),
      save('draw.io', 'drawio', () => erDrawio(graph)), save('Mermaid', 'mmd', () => erMermaid(graph)), el('span', {className:'push'}), closeButton()));
  d.classList.add('erdialog');
  search.oninput = () => { build(); fit(); };
  keys.onchange = () => { build(); fit(); };
  box.addEventListener('wheel', e => { e.preventDefault(); const r = box.getBoundingClientRect(); setZoom(zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15), e.clientX - r.left, e.clientY - r.top); }, {passive:false});
  let start = null;
  box.onpointerdown = e => { start = {x:e.clientX, y:e.clientY, left:box.scrollLeft, top:box.scrollTop, moved:false, node:e.target.closest('[data-node]')?.dataset.node}; box.setPointerCapture(e.pointerId); };
  box.onpointermove = e => {
    if (!start) return;
    const dx = e.clientX - start.x, dy = e.clientY - start.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) start.moved = true;
    if (start.moved) { box.scrollLeft = start.left - dx; box.scrollTop = start.top - dy; }
  };
  box.onpointerup = () => {
    const s = start; start = null;
    if (s && !s.moved && s.node !== undefined) { const t = graph.nodes[s.node].table; d.close(); d.remove(); openTable(t); }
  };
  box.onpointercancel = () => start = null;
  build(); fit();
}
addTool('Relations', guard(diagram), SQL_ENGINES);
document.head.append(el('style', {textContent:'dialog.erdialog[open]{display:flex;flex-direction:column;gap:6px;width:85vw;height:82vh;max-width:100vw;max-height:100vh;min-width:min(420px,100vw);min-height:300px;resize:both;overflow:hidden}dialog.erdialog.full{width:100vw!important;height:100vh!important;border-radius:0}.erdialog h3{margin:0}.erdialog .bar{border:0;padding:0}.erdialog label.check{display:flex;margin:0}#er{flex:1;min-height:0;overflow:auto;border:1px solid var(--line);border-radius:8px;cursor:grab;touch-action:none;user-select:none}#er svg{display:block}'}));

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
addTool('Sauvegarde', backups, SQL_ENGINES);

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
addTool('Concepteur', designer, SQL_ENGINES);
