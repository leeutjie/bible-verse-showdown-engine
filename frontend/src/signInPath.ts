const storageKey = 'verse-return-path';
const signInPaths = /^\/(?:solo(?:\/[a-f0-9]{32})?|rooms(?:\/[a-z0-9]{8})?|profile|admin)\/?$/i;

export function rememberSignInPath() {
  try {
    const path = window.location.pathname;
    if (signInPaths.test(path)) sessionStorage.setItem(storageKey, path);
    else sessionStorage.removeItem(storageKey);
  } catch {
    // Sign-in can continue when browser storage is unavailable.
  }
}

export function takeSignInPath() {
  try {
    const path = sessionStorage.getItem(storageKey);
    sessionStorage.removeItem(storageKey);
    return path && signInPaths.test(path) ? path : null;
  } catch {
    return null;
  }
}
