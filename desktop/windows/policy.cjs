// Navigation and permission decisions for the Metis desktop shell.
// Plain Node, so tests/test_desktop_windows_policy.py can check it without Electron.

const entraOrigin = 'https://login.microsoftonline.com';

function parse(value) {
  return URL.canParse(value) ? new URL(value) : null;
}

function metisOrigin(address) {
  const url = address ? parse(address) : null;
  return url ? url.origin : null;
}

// Metis itself and the organizational sign-in may load inside the app's session.
function inAppTarget(value, address) {
  const url = parse(value);
  const origin = metisOrigin(address);
  return Boolean(url) && (url.origin === origin || url.origin === entraOrigin);
}

// The only links the system may open: HTTPS without credentials, and mail.
function externalTarget(value) {
  const url = parse(value);
  if (!url) return null;
  if (url.protocol === 'https:' && !url.username && !url.password) return url.href;
  if (url.protocol === 'mailto:') return url.href;
  return null;
}

// A new tab on the Metis origin keeps the desktop session; everything else leaves the app.
function popupTarget(value, address) {
  const url = parse(value);
  const origin = metisOrigin(address);
  if (url && origin && url.origin === origin) return 'app';
  return externalTarget(value) ? 'external' : 'blocked';
}

// Metis may write to the clipboard for its copy buttons; every other permission stays refused.
function permissionAllowed(permission, requestingOrigin, address) {
  const origin = metisOrigin(address);
  const requester = parse(requestingOrigin);
  return permission === 'clipboard-sanitized-write'
    && Boolean(origin) && Boolean(requester) && requester.origin === origin;
}

// Guards a Metis window and, recursively, every app window it opens. Electron emits
// did-create-window on the webContents that opened the window, so each allowed
// child installs the same guards for its own children. The root window keeps its
// own redirect handling; children send a redirect away from Metis to the browser.
function guardWindowTree(root, { mayNavigate, openExternal, popupHandler }) {
  function guard(contents, child) {
    contents.on('will-navigate', (event) => {
      if (mayNavigate(event.url)) return;
      event.preventDefault();
      openExternal(event.url);
    });
    if (child) {
      contents.on('will-redirect', (event) => {
        if (!event.isMainFrame || mayNavigate(event.url)) return;
        event.preventDefault();
        openExternal(event.url);
      });
    }
    contents.setWindowOpenHandler(popupHandler);
    contents.on('did-create-window', (window) => guard(window.webContents, true));
  }
  guard(root, false);
}

module.exports = { entraOrigin, externalTarget, guardWindowTree, inAppTarget, popupTarget, permissionAllowed };
