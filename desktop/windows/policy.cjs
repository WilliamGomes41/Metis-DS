// Navigation and permission decisions for the Metis desktop shell.
// Plain Node, so tests/test_desktop_windows_policy.py can check it without Electron.

function parse(value) {
  return URL.canParse(value) ? new URL(value) : null;
}

function metisOrigin(address) {
  const url = address ? parse(address) : null;
  return url ? url.origin : null;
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

module.exports = { externalTarget, popupTarget, permissionAllowed };
