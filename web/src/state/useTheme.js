// Light or dark theme, set as <html data-theme="...">.
//
// The saved choice is read once by the small script in index.html, before
// the page is drawn, so it never flashes light first. This hook starts from
// that attribute (or the system setting), follows the system setting until
// the viewer picks a theme, and writes to localStorage only on a toggle.
import { useCallback, useEffect, useState } from 'react';

export const THEME_KEY = 'contextguard.theme';
const DARK_QUERY = '(prefers-color-scheme: dark)';

function systemTheme() {
  return globalThis.matchMedia?.(DARK_QUERY).matches ? 'dark' : 'light';
}

function startingTheme() {
  const current = document.documentElement.dataset.theme;
  return current === 'light' || current === 'dark' ? current : systemTheme();
}

export function useTheme() {
  const [theme, setTheme] = useState(startingTheme);
  const [chosen, setChosen] = useState(() => 'themeSaved' in document.documentElement.dataset);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    if (chosen) return undefined;
    const media = globalThis.matchMedia?.(DARK_QUERY);
    if (!media) return undefined;
    const follow = (event) => setTheme(event.matches ? 'dark' : 'light');
    media.addEventListener('change', follow);
    return () => media.removeEventListener('change', follow);
  }, [chosen]);

  const toggleTheme = useCallback(() => {
    const next = theme === 'dark' ? 'light' : 'dark';
    setTheme(next);
    setChosen(true);
    try {
      localStorage.setItem(THEME_KEY, next);
    } catch {
      // Storage blocked: the choice lasts until the page is closed.
    }
  }, [theme]);

  return { theme, toggleTheme };
}
