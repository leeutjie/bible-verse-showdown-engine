import { useEffect, useLayoutEffect, useState } from 'react';

type Theme = 'light' | 'dark';

const storageKey = 'verse-showdown-theme';
const systemPreference = window.matchMedia('(prefers-color-scheme: dark)');
const systemTheme = (): Theme => systemPreference.matches ? 'dark' : 'light';

function readTheme(): Theme | null {
  try {
    const stored = window.localStorage.getItem(storageKey);
    return stored === 'light' || stored === 'dark' ? stored : null;
  } catch {
    return null;
  }
}

const initialPreference = readTheme();
document.documentElement.dataset.theme = initialPreference ?? systemTheme();

export function ThemeToggle() {
  const [preference, setPreference] = useState(initialPreference);
  const [deviceTheme, setDeviceTheme] = useState(systemTheme);
  const theme = preference ?? deviceTheme;

  useEffect(() => {
    if (preference !== null) return;
    const update = () => setDeviceTheme(systemTheme());
    systemPreference.addEventListener('change', update);
    update();
    return () => systemPreference.removeEventListener('change', update);
  }, [preference]);

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  function switchTheme() {
    const next = theme === 'dark' ? 'light' : 'dark';
    setPreference(next);
    try {
      window.localStorage.setItem(storageKey, next);
    } catch {
      // The switch still works for the page if browser storage is unavailable.
    }
  }

  const isDark = theme === 'dark';

  return <button
    type="button"
    className="header-icon"
    role="switch"
    aria-label="Dark mode"
    aria-checked={isDark}
    title={isDark ? 'Switch to light mode' : 'Switch to dark mode'}
    onClick={switchTheme}
  >
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      {isDark ? <>
        <circle cx="12" cy="12" r="4" />
        <path d="M12 2.5v2M12 19.5v2M2.5 12h2m15 0h2M5.3 5.3l1.4 1.4m10.6 10.6 1.4 1.4m0-13.4-1.4 1.4M6.7 17.3l-1.4 1.4" />
      </> : <path d="M21 13.3A9.1 9.1 0 1 1 10.7 3 7.4 7.4 0 0 0 21 13.3Z" />}
    </svg>
  </button>;
}
