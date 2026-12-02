const { app, BrowserWindow, ipcMain, screen, session, shell, WebContentsView } = require('electron');
const { readFileSync, renameSync, writeFileSync } = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { externalTarget, inAppTarget, permissionAllowed, popupTarget } = require('./policy.cjs');

const toolbarHeight = 48;
const shellFile = path.join(__dirname, 'shell.html');
const shellUrl = pathToFileURL(shellFile).href;
const glassCss = readFileSync(path.join(__dirname, 'glass.css'), 'utf8');

function metisAddress(value) {
  const url = new URL(value);
  const local = ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname);
  if ((url.protocol !== 'https:' && !(local && url.protocol === 'http:'))
      || url.username || url.password || url.search || url.hash) {
    throw new Error('Gebruik het HTTPS-adres van Metis of een lokaal HTTP-adres.');
  }
  return url.href;
}

function createWindow() {
  const area = screen.getPrimaryDisplay().workAreaSize;
  const configPath = path.join(app.getPath('userData'), 'metis-address.json');
  let address = '';
  try {
    address = metisAddress(JSON.parse(readFileSync(configPath, 'utf8')).address);
  } catch {
    // An absent or unreadable preference opens the address form.
  }

  const secure = { sandbox: true, contextIsolation: true, nodeIntegration: false };
  const window = new BrowserWindow({
    width: Math.min(1440, area.width - 48),
    height: Math.min(950, area.height - 48),
    title: 'Metis voor Windows',
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    resizable: false,
    show: false,
    webPreferences: { ...secure, preload: path.join(__dirname, 'preload.cjs') },
  });
  const webSession = session.fromPartition('persist:metis-desktop');
  webSession.setPermissionRequestHandler((_contents, permission, callback, details) => {
    callback(permissionAllowed(permission, details?.requestingUrl, address));
  });
  webSession.setPermissionCheckHandler((_contents, permission, requestingOrigin) => (
    permissionAllowed(permission, requestingOrigin, address)
  ));
  const view = new WebContentsView({ webPreferences: { ...secure, session: webSession } });
  const contents = view.webContents;
  view.setBackgroundColor('#00000000');
  const [width, height] = window.getContentSize();
  view.setBounds({ x: 0, y: toolbarHeight, width, height: height - toolbarHeight });
  view.setVisible(false);
  window.contentView.addChildView(view);

  const state = { transparent: true, screen: 'address', error: '' };
  const snapshot = () => ({ ...state, address });
  function show(screen, error = '') {
    state.screen = screen;
    state.error = error;
    view.setVisible(screen === 'metis');
    window.webContents.send('desktop:state', snapshot());
  }

  function sameMetisOrigin(url) {
    return Boolean(address) && URL.canParse(url) && new URL(url).origin === new URL(address).origin;
  }

  async function openMetis() {
    show('loading');
    try {
      await contents.loadURL(address);
    } catch (error) {
      if (error.code !== 'ERR_ABORTED' && !window.isDestroyed()) {
        show('address', 'Metis kon niet worden geopend. Controleer het adres en probeer opnieuw.');
      }
    }
  }

  let cssKey;
  let updates = Promise.resolve();
  function syncGlass() {
    updates = updates.then(async () => {
      if (contents.isDestroyed()) return;
      if (cssKey) {
        await contents.removeInsertedCSS(cssKey).catch(() => undefined);
        cssKey = undefined;
      }
      if (state.transparent && sameMetisOrigin(contents.getURL())) {
        cssKey = await contents.insertCSS(glassCss);
      }
    }).catch(() => undefined);
    return updates;
  }

  contents.on('did-finish-load', async () => {
    await syncGlass();
    if (!window.isDestroyed() && state.screen === 'loading') show('metis');
  });

  function openExternal(url) {
    const target = externalTarget(url);
    if (target) void shell.openExternal(target).catch(() => undefined);
  }

  function mayNavigate(url) {
    return inAppTarget(url, address);
  }

  function guardNavigation(target) {
    target.on('will-navigate', (event) => {
      if (mayNavigate(event.url)) return;
      event.preventDefault();
      openExternal(event.url);
    });
  }
  guardNavigation(contents);
  contents.on('will-redirect', (event) => {
    if (!event.isMainFrame || mayNavigate(event.url)) return;
    event.preventDefault();
    show('address', 'Metis verwijst naar een extern aanmeldadres. Open Metis in je browser om in te loggen.');
  });
  // A Metis link in a new tab (such as the original source) opens in a second app
  // window with the same signed-in session; other links leave the app.
  function popupHandler({ url }) {
    if (popupTarget(url, address) === 'app') {
      return {
        action: 'allow',
        overrideBrowserWindowOptions: {
          width: Math.min(1200, area.width - 96),
          height: Math.min(900, area.height - 96),
          autoHideMenuBar: true,
          webPreferences: { ...secure, session: webSession },
        },
      };
    }
    openExternal(url);
    return { action: 'deny' };
  }
  contents.setWindowOpenHandler(popupHandler);
  contents.on('did-create-window', (child) => {
    guardNavigation(child.webContents);
    // A redirect away from Metis must not load inside the signed-in session.
    child.webContents.on('will-redirect', (event) => {
      if (!event.isMainFrame || mayNavigate(event.url)) return;
      event.preventDefault();
      openExternal(event.url);
    });
    child.webContents.setWindowOpenHandler(popupHandler);
  });
  contents.on('render-process-gone', () => {
    if (!window.isDestroyed()) show('address', 'Metis is gestopt. Open het adres opnieuw om verder te gaan.');
  });

  window.webContents.on('will-navigate', event => event.preventDefault());
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  ipcMain.handle('desktop:command', async (event, action, value) => {
    if (event.sender !== window.webContents || event.senderFrame?.url !== shellUrl
        || event.senderFrame !== window.webContents.mainFrame) {
      return;
    }

    switch (action) {
      case 'address':
        show('address');
        break;
      case 'open': {
        let next;
        try {
          next = metisAddress(value);
        } catch {
          show('address', 'Vul het volledige HTTPS-adres van Metis in. Voor lokaal gebruik mag ook HTTP.');
          break;
        }
        try {
          writeFileSync(configPath + '.tmp', JSON.stringify({ address: next }), 'utf8');
          renameSync(configPath + '.tmp', configPath);
        } catch {
          show('address', 'Het Metis-adres kon niet worden bewaard.');
          break;
        }
        address = next;
        void openMetis();
        break;
      }
      case 'cancel':
        // Return to Metis, or to the organizational sign-in that was in progress.
        if (mayNavigate(contents.getURL())) show('metis');
        break;
      case 'transparent':
        state.transparent = !state.transparent;
        await syncGlass();
        break;
      case 'minimize':
        window.minimize();
        break;
      case 'close':
        window.close();
        break;
    }
    return snapshot();
  });

  window.once('closed', () => {
    ipcMain.removeHandler('desktop:command');
    contents.close();
  });
  window.loadFile(shellFile).then(() => {
    window.show();
    if (address) void openMetis();
  });
  return window;
}

if (app.requestSingleInstanceLock()) {
  let window;
  app.whenReady().then(() => { window = createWindow(); });
  app.on('second-instance', () => {
    if (window?.isMinimized()) window.restore();
    window?.focus();
  });
  app.on('window-all-closed', () => app.quit());
} else {
  app.quit();
}
