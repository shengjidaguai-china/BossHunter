// Shared Chromium DevTools discovery and port helpers for BossHunter Browser Runtime.

import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';

export const DEFAULT_PROXY_PORT = 3456;
export const DEFAULT_CHROME_PORTS = '9222,9229,9333';

export function parseProxyPort(env = process.env) {
  const raw = Number.parseInt(String(env.BOSSHUNTER_BROWSER_PROXY_PORT || env.CDP_PROXY_PORT || DEFAULT_PROXY_PORT), 10);
  return Number.isInteger(raw) && raw > 0 && raw < 65536 ? raw : DEFAULT_PROXY_PORT;
}

export function parseCommonPorts(env = process.env) {
  return String(env.BOSSHUNTER_CHROME_PORTS || DEFAULT_CHROME_PORTS)
    .split(',')
    .map((value) => Number.parseInt(value.trim(), 10))
    .filter((value) => Number.isInteger(value) && value > 0 && value < 65536);
}

/**
 * Candidate DevToolsActivePort locations in priority order.
 * BossHunter's dedicated debug profile is checked FIRST so a running daily
 * browser with remote debugging enabled never hijacks BossHunter's own session.
 */
export function activePortFiles(env = process.env) {
  const home = os.homedir();
  const localAppData = env.LOCALAPPDATA || '';
  const platform = os.platform();
  const results = [];
  const add = (filePath) => {
    if (filePath && !results.includes(filePath)) results.push(filePath);
  };

  const explicitProfile = String(env.BOSSHUNTER_CHROME_PROFILE || '').trim();
  if (explicitProfile) {
    add(path.join(explicitProfile, 'DevToolsActivePort'));
  }

  if (platform === 'darwin') {
    add(path.join(home, '.bosshunter-chrome/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/Google/Chrome/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/Google/Chrome Beta/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/Google/Chrome Canary/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/Microsoft Edge/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/Microsoft Edge Beta/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/Chromium/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/BraveSoftware/Brave-Browser/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/Vivaldi/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/com.operasoftware.Opera/DevToolsActivePort'));
    add(path.join(home, 'Library/Application Support/Citro Labs/ego lite/DevToolsActivePort'));
    return results;
  }

  if (platform === 'linux') {
    add(path.join(home, '.bosshunter-chrome/DevToolsActivePort'));
    add(path.join(home, '.config/google-chrome/DevToolsActivePort'));
    add(path.join(home, '.config/google-chrome-beta/DevToolsActivePort'));
    add(path.join(home, '.config/microsoft-edge/DevToolsActivePort'));
    add(path.join(home, '.config/chromium/DevToolsActivePort'));
    add(path.join(home, '.config/BraveSoftware/Brave-Browser/DevToolsActivePort'));
    add(path.join(home, '.config/vivaldi/DevToolsActivePort'));
    add(path.join(home, '.config/opera/DevToolsActivePort'));
    return results;
  }

  if (platform === 'win32') {
    if (localAppData) {
      add(path.join(localAppData, 'BossHunterChrome/DevToolsActivePort'));
      add(path.join(localAppData, 'Google/Chrome/User Data/DevToolsActivePort'));
      add(path.join(localAppData, 'Google/Chrome Beta/User Data/DevToolsActivePort'));
      add(path.join(localAppData, 'Microsoft/Edge/User Data/DevToolsActivePort'));
      add(path.join(localAppData, 'Chromium/User Data/DevToolsActivePort'));
      add(path.join(localAppData, 'BraveSoftware/Brave-Browser/User Data/DevToolsActivePort'));
      add(path.join(localAppData, 'Vivaldi/User Data/DevToolsActivePort'));
    }
    const appData = env.APPDATA || '';
    if (appData) {
      add(path.join(appData, 'Opera Software/Opera Stable/DevToolsActivePort'));
    }
    return results;
  }

  return results;
}

export function checkPort(port, host = '127.0.0.1', timeoutMs = 2000) {
  return new Promise((resolve) => {
    const socket = net.createConnection(port, host);
    const timer = setTimeout(() => { socket.destroy(); resolve(false); }, timeoutMs);
    socket.once('connect', () => { clearTimeout(timer); socket.destroy(); resolve(true); });
    socket.once('error', () => { clearTimeout(timer); resolve(false); });
  });
}

const PRODUCT_PREFIX_MAP = [
  ['Edg/', 'Microsoft Edge'],
  ['OPR/', 'Opera'],
  ['Opera/', 'Opera'],
  ['Vivaldi/', 'Vivaldi'],
  ['Brave/', 'Brave Browser'],
  ['Chromium/', 'Chromium'],
  ['HeadlessChrome/', 'Chromium'],
  ['Chrome/', 'Google Chrome'],
];

export function browserNameFromProduct(product) {
  if (typeof product !== 'string' || !product.trim()) return null;
  for (const [prefix, name] of PRODUCT_PREFIX_MAP) {
    if (product.startsWith(prefix)) return name;
  }
  return product.trim();
}

const PATH_NAME_PATTERNS = [
  [/Microsoft Edge Beta/i, 'Microsoft Edge Beta'],
  [/Microsoft Edge|microsoft-edge|Microsoft[\\/]Edge/i, 'Microsoft Edge'],
  [/Brave-Browser|BraveSoftware/i, 'Brave Browser'],
  [/Vivaldi/i, 'Vivaldi'],
  [/Opera/i, 'Opera'],
  [/ego lite/i, 'ego lite'],
  [/Chrome Canary/i, 'Google Chrome Canary'],
  [/Chrome Beta|google-chrome-beta/i, 'Google Chrome Beta'],
  [/Chromium/i, 'Chromium'],
  [/Google[\\/]Chrome|google-chrome/i, 'Google Chrome'],
];

export function browserNameFromPath(filePath) {
  if (typeof filePath !== 'string' || !filePath) return null;
  for (const [pattern, name] of PATH_NAME_PATTERNS) {
    if (pattern.test(filePath)) return name;
  }
  return null;
}

/**
 * Combine CDP product string with DevToolsActivePort path cleanly:
 * - Distinct product prefixes (Edg/, OPR/, Vivaldi/, Brave/, Chromium/) win
 *   even if discovered through a shared/dedicated profile path.
 * - Generic Chrome/xx products defer to a more specific path brand
 *   (e.g., ego lite, Brave, Vivaldi, Chromium, Chrome Canary).
 */
export function resolveBrowserName(product, filePath = null, fallbackLabel = null) {
  const fromProduct = browserNameFromProduct(product);
  const fromPath = browserNameFromPath(filePath);
  if (fromProduct && fromProduct !== 'Google Chrome') {
    return fromProduct;
  }
  if (fromPath) {
    return fromPath;
  }
  const explicitLabel = typeof fallbackLabel === 'string' ? fallbackLabel.trim() : '';
  if (explicitLabel) {
    return explicitLabel;
  }
  return fromProduct || 'Chromium 浏览器';
}

/**
 * Resolve the nearest existing ancestor directory via realpathSync so symlink
 * escapes cannot bypass path validation even when target subdirectories do
 * not exist yet.
 */
export function resolveCanonicalTargetPath(filePath) {
  const resolved = path.resolve(String(filePath));
  const missingSegments = [];
  let cursor = path.dirname(resolved);

  while (true) {
    try {
      const realAncestor = fs.realpathSync(cursor);
      return path.join(realAncestor, ...missingSegments.reverse(), path.basename(resolved));
    } catch {
      const parent = path.dirname(cursor);
      if (parent === cursor) {
        return resolved;
      }
      missingSegments.push(path.basename(cursor));
      cursor = parent;
    }
  }
}
