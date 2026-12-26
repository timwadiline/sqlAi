/* Assistant IA */
async function aiSettings() {
  const s = await api('ai_settings'), provider = el('select', {}, new Option('Anthropic', 'anthropic'), new Option('Compatible OpenAI', 'openai'), new Option('Ollama (local)', 'ollama'));
  const base = el('input'), model = el('input'), key = el('input', {type:'password', autocomplete:'off', placeholder:s.has_key ? 'déjà définie' : ''}), remember = el('input', {type:'checkbox'}), err = el('div', {className:'err'});
  provider.value = s.provider; base.value = s.base; model.value = s.model;
  provider.onchange = () => { base.value = s.defaults[provider.value].base; model.value = s.defaults[provider.value].model; };
  const d = modal('Réglages IA', el('label', {}, 'Fournisseur', provider), el('label', {}, 'Adresse', base), el('label', {}, 'Modèle', model), el('label', {}, 'Clé API', key),
    el('label', {className:'check'}, remember, ' Enregistrer la clé sur cet ordinateur (en clair)'), err,
    el('p', {className:'actions'}, closeButton(), el('button', {className:'primary', textContent:'Enregistrer', onclick:async () => {
      try { await api('ai_save', {provider:provider.value, base:base.value, model:model.value, key:key.value, remember:remember.checked}); d.close(); say('Réglages IA enregistrés'); } catch (e) { err.textContent = e.message; }
    }})));
}
function assistant(task) {
  const id = need(); if (!id) return;
  const tab = tabs[active], box = $('#sql'), sql = box.value.slice(box.selectionStart, box.selectionEnd).trim() || box.value.trim(), error = tab.error || '';
  const question = el('textarea', {rows:3, style:'width:100%', placeholder:'Ex. : les 10 clients qui ont le plus dépensé cette année'});
  const out = el('div', {style:'white-space:pre-wrap;max-height:45vh;overflow:auto;margin:8px 0'}), use = el('button', {textContent:'Mettre dans un nouvel onglet', hidden:true});
  const buttons = [['generate', 'Écrire le SQL'], ['explain', 'Expliquer'], ['fix', 'Corriger l’erreur'], ['optimize', 'Optimiser']].map(([t, label]) =>
    el('button', {textContent:label, className:t === 'generate' ? 'primary' : '', onclick:() => ask(t)}));
  async function ask(t) {
    buttons.forEach(b => b.disabled = true); use.hidden = true; out.textContent = 'Réflexion en cours…';
    try {
      const r = await api('ai', {id, task:t, question:question.value, sql, error});
      out.textContent = r.answer; use.hidden = !r.sql;
      use.onclick = () => { d.close(); addTab(r.sql, 'IA'); say('Relisez le SQL avant de l’exécuter'); };
    } catch (e) { out.textContent = e.message; }
    buttons.forEach(b => b.disabled = false);
  }
  const d = modal('✨ Assistant IA', question, el('div', {className:'row', style:'flex-wrap:wrap'}, ...buttons),
    el('small', {textContent:'Envoyé au service IA : structure des tables (sans les lignes), votre demande, le SQL de l’éditeur et l’erreur. Rien n’est exécuté automatiquement.', style:'color:var(--dim)'}),
    out, el('p', {className:'actions'}, el('button', {textContent:'Réglages', onclick:guard(aiSettings)}), use, closeButton()));
  d.style.width = '640px';
  if (task) ask(task);
}
/* L'IA est facultative : tout reste masqué tant que le mode n'est pas activé */
let aiOn = false;
const aiButton = el('button', {textContent:'✨ IA', title:'Assistant IA', hidden:true, onclick:() => assistant()});
$('#run').after(aiButton);
window.extraCommands ||= [];
const showWithoutAi = show, contextWithoutAi = context;
function aiApply(on) {
  aiOn = on; $('#aion').checked = on;
  window.extraCommands = window.extraCommands.filter(c => !['Assistant IA', 'Réglages IA', 'Activer le mode IA', 'Désactiver le mode IA'].includes(c[0]));
  window.extraCommands.push(...(on ? [['Assistant IA', () => assistant()], ['Réglages IA', guard(aiSettings)], ['Désactiver le mode IA', () => aiToggle(false)]] : [['Activer le mode IA', () => aiToggle(true)]]));
  context(); show();
}
async function aiToggle(on) {
  try {
    const s = await api('ai_toggle', {enabled:on});
    aiApply(s.enabled);
    if (s.enabled && (!s.model || (!s.has_key && s.provider !== 'ollama'))) await aiSettings();
  } catch (e) { $('#aion').checked = aiOn; await uiAlert(e.message); }
}
$('#aion').onchange = e => aiToggle(e.target.checked);
show = function () {
  showWithoutAi();
  if (aiOn && tabs[active].error && current() && !isOther()) $('#out').append(el('div', {className:'msg'}, el('button', {textContent:'✨ Corriger avec l’IA', onclick:() => assistant('fix')})));
};
context = function () { contextWithoutAi(); aiButton.hidden = !aiOn || isOther(); };
guard(async () => aiApply((await api('ai_settings')).enabled))();
