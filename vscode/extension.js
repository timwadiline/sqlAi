const vscode = require('vscode');
const {spawn} = require('child_process');
const path = require('path');

let server = null, panel = null;

function stop() {
  if (server) server.kill();
  server = null;
}

function start(context) {
  const configured = vscode.workspace.getConfiguration('sqlAtelier').get('pythonPath');
  const python = configured || (process.platform === 'win32' ? 'python' : 'python3');
  const folder = path.join(context.extensionPath, 'server');
  return new Promise((resolve, reject) => {
    let output = '', errors = '';
    const child = spawn(python, ['-u', path.join(folder, 'app.py'), '--no-browser', '--embed', '--port', '0'],
      {cwd: folder, env: {...process.env, PYTHONIOENCODING: 'utf-8'}});
    server = child;
    const timer = setTimeout(() => { child.kill(); reject(new Error('Le serveur ne répond pas.')); }, 20000);
    child.stdout.on('data', data => {
      output += data;
      const url = output.match(/http:\/\/127\.0\.0\.1:(\d+)\/#([\w-]+)/);
      if (url) { clearTimeout(timer); resolve({port: Number(url[1]), token: url[2]}); }
    });
    child.stderr.on('data', data => errors = (errors + data).slice(-2000));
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
  const created = vscode.window.createWebviewPanel('sqlAtelier', 'SQL Atelier', vscode.ViewColumn.Active,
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
    vscode.window.showErrorMessage('SQL Atelier : ' + error.message);
  }
}

exports.activate = context => context.subscriptions.push(
  vscode.commands.registerCommand('sqlAtelier.open', () => open(context)), {dispose: stop});
exports.deactivate = stop;
