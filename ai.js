/* Assistant IA */
async function aiSettings() {
  const s = await api('ai_settings'), provider = el('select', {}, new Option('Anthropic', 'anthropic'), new Option('Compatible OpenAI', 'openai'), new Option('Ollama (local)', 'ollama'));
  const base = el('input'), model = el('input'), key = el('input', {type:'password', autocomplete:'off', placeholder:s.has_key ? 'déjà définie' : ''}), remember = el('input', {type:'checkbox'}), err = el('div', {className:'err'});
  provider.value = s.provider; base.value = s.base; model.value = s.model;
  provider.onchange = () => { base.value = s.defaults[provider.value].base; model.value = s.defaults[provider.value].model; };
  const d = modal('Réglages IA', el('p', {}, el('button', {type:'button', textContent:'Utiliser Ollama sur ce PC (rien ne sort de la machine)', onclick:async () => {
      try {
        const {models} = await api('ai_ollama');
        provider.value = 'ollama'; provider.onchange(); key.value = '';
        model.value = models.find(m => /coder|sql/i.test(m)) || models[0];
        err.textContent = `Modèles trouvés : ${models.join(', ')}. Cliquez sur « Enregistrer ».`;
      } catch (e) { err.textContent = e.message; }
    }})), el('label', {}, 'Fournisseur', provider), el('label', {}, 'Adresse', base), el('label', {}, 'Modèle', model), el('label', {}, 'Clé API', key),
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
  const buttons = [['generate', 'Écrire le SQL'], ['explain', 'Expliquer'], ['fix', 'Corriger l’erreur'], ['optimize', 'Optimiser'], ['plan', 'Analyser le plan']].map(([t, label]) =>
    el('button', {textContent:label, className:t === 'generate' ? 'primary' : '', onclick:() => ask(t)}));
  const copyAnswer = el('button', {textContent:'Copier la réponse', hidden:true});
  async function ask(t) {
    buttons.forEach(b => b.disabled = true); use.hidden = copyAnswer.hidden = true; out.textContent = 'Réflexion en cours…';
    try {
      const r = await api('ai', {id, task:t, question:question.value, sql, error});
      out.textContent = r.answer; use.hidden = !r.sql; copyAnswer.hidden = false;
      copyAnswer.onclick = () => copy(r.answer);
      use.onclick = () => { d.close(); addTab(r.sql, 'IA'); say('Relisez le SQL avant de l’exécuter'); };
    } catch (e) { out.textContent = e.message; }
    buttons.forEach(b => b.disabled = false);
  }
  const d = modal('✨ Assistant IA', question, el('div', {className:'row', style:'flex-wrap:wrap'}, ...buttons),
    el('small', {textContent:'Envoyé au service IA : structure des tables (sans les lignes), votre demande, le SQL de l’éditeur, l’erreur, vos descriptions (Documentation) et, pour l’analyse, le plan d’exécution. Rien n’est exécuté automatiquement.', style:'color:var(--dim)'}),
    out, el('p', {className:'actions'}, el('button', {textContent:'Réglages', onclick:guard(aiSettings)}), copyAnswer, use, closeButton()));
  sizable(d, 'assistant', 640, out);
  if (task) ask(task);
}
/* Discussion avec la base : panneau latéral, une conversation par connexion, gardée en mémoire */
const chats = new Map();
const chatLog = el('div', {id:'chatlog'}), chatInput = el('textarea', {id:'chatinput', rows:3, placeholder:'Ex. : les ventes par mois. Puis : seulement à Lyon.'});
const chatSend = el('button', {className:'primary', textContent:'Envoyer'}), chatName = el('b');
const chatBox = el('div', {id:'chat', hidden:true},
  el('div', {className:'row'}, chatName, el('button', {className:'flat push', textContent:'Tout copier', onclick:() => {
      const messages = chats.get($('#conns').value)?.messages || [];
      if (!messages.length) return say('Rien à copier');
      copy(messages.map(m => `${m.role === 'user' ? 'Moi' : 'IA'} :\n${m.content}`).join('\n\n'));
    }}), el('button', {className:'flat', textContent:'⛶', title:'Agrandir ou réduire', onclick:() => chatBox.classList.toggle('full')}), el('button', {className:'flat', textContent:'Effacer', onclick:() => { chats.delete($('#conns').value); drawChat(); }}), el('button', {className:'flat', textContent:'×', title:'Fermer', onclick:() => chatBox.hidden = true})),
  chatLog, chatInput, el('div', {className:'row'}, el('small', {textContent:'Envoyé : structure et messages, sans les lignes.'}), chatSend));
document.body.append(chatBox);
// Le bord gauche se tire pour élargir ou rétrécir le panneau ; la largeur est retenue.
const chatGrip = el('div', {id:'chatgrip', title:'Tirer pour changer la largeur'});
chatBox.append(chatGrip);
const chatWidth = width => chatBox.style.setProperty('--chatw', Math.round(Math.max(280, Math.min(width, innerWidth))) + 'px');
try { if (+localStorage.getItem('sqlai-chat-width')) chatWidth(+localStorage.getItem('sqlai-chat-width')); } catch { /* largeur par défaut */ }
chatGrip.onpointerdown = e => {
  e.preventDefault(); chatGrip.setPointerCapture(e.pointerId); chatBox.classList.remove('full');
  chatGrip.onpointermove = m => chatWidth(innerWidth - m.clientX);
  chatGrip.onpointerup = chatGrip.onpointercancel = () => {
    chatGrip.onpointermove = null;
    try { localStorage.setItem('sqlai-chat-width', chatBox.offsetWidth); } catch { /* sans effet */ }
  };
};
document.head.append(el('style', {textContent:'#chat{position:fixed;right:0;top:3px;bottom:26px;width:min(var(--chatw,400px),100vw);z-index:4;display:flex;flex-direction:column;gap:8px;padding:10px;background:var(--panel);border-left:1px solid var(--line);box-shadow:-8px 0 24px #0002}#chatlog{flex:1;overflow:auto}#chatlog>div{white-space:pre-wrap;margin:6px 0;padding:8px 10px;border-radius:10px;background:var(--bg);border:1px solid var(--line)}#chatlog>div.me{background:var(--soft);margin-left:40px}#chat small{color:var(--dim);flex:1}#chat.full{width:100vw}#chatgrip{position:absolute;left:0;top:0;bottom:0;width:7px;cursor:col-resize;touch-action:none}#chatgrip:hover{background:var(--accent)}#chatlog{user-select:text}#chatlog .copy{display:block;margin-left:auto;font-size:11px;padding:1px 8px}.push{margin-left:auto}'}));
function drawChat() {
  const id = $('#conns').value, c = chats.get(id);
  chatName.textContent = 'Discussion' + (current() ? ' : ' + current().cfg.name : '');
  chatLog.replaceChildren(...(c?.messages || []).map(m => el('div', {className:m.role === 'user' ? 'me' : ''}, m.content, el('button', {className:'flat copy', textContent:'Copier', onclick:() => copy(m.content)}),
    ...(m.sql ? [el('div', {}, el('button', {textContent:'Ouvrir le SQL dans un onglet', onclick:() => { addTab(m.sql, 'IA'); say('Relisez le SQL avant de l’exécuter'); }}))] : []))),
    ...(c?.busy ? [el('div', {textContent:'Réflexion en cours…'})] : []), ...(c?.error ? [el('div', {className:'err', textContent:c.error})] : []));
  chatSend.disabled = !!c?.busy; chatLog.scrollTop = chatLog.scrollHeight;
}
async function sendChat() {
  const id = need(), text = chatInput.value.trim(); if (!id || !text) return;
  const c = chats.get(id) || {messages:[]}; chats.set(id, c);
  if (c.busy) return;
  c.messages.push({role:'user', content:text}); c.busy = true; c.error = ''; chatInput.value = ''; drawChat();
  try {
    const r = await api('ai_chat', {id, messages:c.messages.map(({role, content}) => ({role, content}))});
    c.messages.push({role:'assistant', content:r.answer, sql:r.sql});
  } catch (e) { c.messages.pop(); c.error = e.message; if (!chatInput.value) chatInput.value = text; }
  c.busy = false; drawChat();
}
chatSend.onclick = sendChat;
chatInput.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendChat(); } };
function openChat() { if (!need()) return; chatBox.hidden = false; drawChat(); chatInput.focus(); }
const chatButton = el('button', {textContent:'💬 Discuter', hidden:true, onclick:() => chatBox.hidden ? openChat() : chatBox.hidden = true});
$('#run').after(chatButton);
$('#conns').addEventListener('change', drawChat);

/* L'IA est facultative : tout reste masqué tant que le mode n'est pas activé */
let aiOn = false;
const aiButton = el('button', {textContent:'✨ IA', title:'Assistant IA', hidden:true, onclick:() => assistant()});
$('#run').after(aiButton);
window.extraCommands ||= [];
const showWithoutAi = show, contextWithoutAi = context;
function aiApply(on) {
  aiOn = on; $('#aion').checked = on; chatButton.hidden = !on; if (!on) { chatBox.hidden = true; chats.clear(); }
  window.extraCommands = window.extraCommands.filter(c => !['Discuter avec la base', 'Assistant IA', 'Réglages IA', 'Activer le mode IA', 'Désactiver le mode IA'].includes(c[0]));
  window.extraCommands.push(...(on ? [['Discuter avec la base', openChat], ['Assistant IA', () => assistant()], ['Réglages IA', guard(aiSettings)], ['Désactiver le mode IA', () => aiToggle(false)]] : [['Activer le mode IA', () => aiToggle(true)]]));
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
context = function () { contextWithoutAi(); aiButton.hidden = !aiOn || isOther(); chatButton.hidden = !aiOn || isOther(); if (isOther()) chatBox.hidden = true; drawChat(); };
guard(async () => aiApply((await api('ai_settings')).enabled))();
