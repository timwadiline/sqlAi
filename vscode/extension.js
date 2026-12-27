const vscode = require('vscode');
const {spawn, execFile} = require('child_process');
const path = require('path');

let server = null, panel = null, log = null;

function stop() {
  if (server) server.kill();
  server = null;
}

// Sous Windows, « python » est souvent absent ou renvoie vers le Microsoft Store : essayer aussi le lanceur « py ».
async function findPython() {
  const configured = vscode.workspace.getConfiguration('sqlai').get('pythonPath');
  const candidates = configured ? [[configured]]
    : process.platform === 'win32' ? [['py', '-3'], ['python'], ['python3']] : [['python3'], ['python']];
  for (const [command, ...args] of candidates) {
    const failure = await new Promise(done => execFile(command,
      [...args, '-c', 'import sys; sys.exit(sys.version_info < (3, 9))'], {timeout: 15000}, done));
    log.appendLine(`${[command, ...args].join(' ')} : ${failure ? failure.message.trim() : 'utilisé'}`);
    if (!failure) return [command, args];
  }
  throw new Error(configured ? `« ${configured} » ne lance pas Python 3.9 ou plus. Corrigez le réglage sqlai.pythonPath.`
    : 'Python 3.9 ou plus est introuvable. Installez-le depuis python.org (cochez « Add python.exe to PATH »), puis redémarrez VS Code.');
}

async function start(context) {
  const [python, prefix] = await findPython();
  const folder = path.join(context.extensionPath, 'server');
  return new Promise((resolve, reject) => {
    let output = '', errors = '';
    const child = spawn(python, [...prefix, '-u', path.join(folder, 'app.py'), '--no-browser', '--embed', '--port', '0'],
      {cwd: folder, env: {...process.env, PYTHONIOENCODING: 'utf-8'}});
    server = child;
    const timer = setTimeout(() => { child.kill(); reject(new Error('Le serveur ne répond pas.')); }, 20000);
    child.stdout.on('data', data => {
      output += data;
      const url = output.match(/http:\/\/127\.0\.0\.1:(\d+)\/#([\w-]+)/);
      if (url) { clearTimeout(timer); resolve({port: Number(url[1]), token: url[2]}); }
    });
    child.stderr.on('data', data => { errors = (errors + data).slice(-2000); log.append(String(data)); });
    child.on('error', error => { clearTimeout(timer); reject(new Error(`Python introuvable (${python}) : ${error.message}`)); });
    child.on('exit', code => { clearTimeout(timer); reject(new Error(errors || `Le serveur s'est arrêté (code ${code}).`)); });
  });
}

function page(port, token) {
  const origin = `http://127.0.0.1:${port}`;
  return `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src ${origin}; style-src 'unsafe-inline';">
<style>html,body,iframe{margin:0;padding:0;border:0;width:100%;height:100vh;overflow:hidden}</style></head>
<body><iframe src="${origin}/#${token}" allow="clipboard-read; clipboard-write"></iframe></body></html>`;
}

async function open(context) {
  if (panel) return panel.reveal();
  const created = vscode.window.createWebviewPanel('sqlai', 'SQLai', vscode.ViewColumn.Active,
    {enableScripts: true, retainContextWhenHidden: true});
  panel = created;
  created.onDidDispose(() => { panel = null; stop(); });
  try {
    const {port, token} = await start(context);
    if (panel !== created) return stop();
    created.webview.options = {enableScripts: true, portMapping: [{webviewPort: port, extensionHostPort: port}]};
    created.webview.html = page(port, token);
  } catch (error) {
    created.dispose();
    log.appendLine(error.message);
    vscode.window.showErrorMessage('SQLai : ' + error.message, 'Voir le journal').then(choice => choice && log.show());
  }
}

exports.activate = context => {
  log = vscode.window.createOutputChannel('SQLai');
  const button = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left);
  button.text = '$(database) SQLai';
  button.tooltip = 'Ouvrir SQLai';
  button.command = 'sqlai.open';
  button.show();
  context.subscriptions.push(log, button, vscode.commands.registerCommand('sqlai.open', () => open(context)), {dispose: stop});
};
exports.deactivate = stop;
