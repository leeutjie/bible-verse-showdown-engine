import { useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Admin, Profile, SignIn } from './accounts';
import { api, ApiError } from './api';
import type { Account } from './api';
import { About, HowToPlay } from './InfoPages';
import { QuoteRoom, Rooms } from './rooms';
import { Loading, useResource } from './shared';
import { takeSignInPath } from './signInPath';
import { PlayHome, SoloGame, SoloSetup } from './solo';
import { ThemeToggle } from './ThemeToggle';
import './theme.css';
import './style.css';

const getAccount = (signal: AbortSignal) => api<Account>('/auth/me', 'GET', undefined, signal).catch((error) => {
  if (error instanceof ApiError && error.status === 401) return null;
  throw error;
});

function App() {
  const session = useResource(getAccount);
  const [sessionOverride, setSessionOverride] = useState<Account | null>();
  const path = window.location.pathname.replace(/\/$/, '') || '/';
  const profileDeleted = new URLSearchParams(window.location.search).get('profile') === 'deleted';
  const account = sessionOverride === undefined ? session.data : sessionOverride;
  const onSignedOut = useCallback(() => setSessionOverride(null), []);
  const publicPage = path === '/about' ? <About /> : path === '/how-to-play' ? <HowToPlay /> : null;

  useEffect(() => {
    if (!session.data) return;
    const returnPath = takeSignInPath();
    if (path === '/' && returnPath) window.location.replace(returnPath);
  }, [path, session.data]);

  return <>
    <a className="skip-link" href="#main">Skip to content</a>
    <header className="site-header">
      <div className="site-header-inner">
        <a className="brand" href="/">Bible Verse Showdown</a>
        <nav aria-label="Main navigation">
          <a href="/solo" aria-current={path === '/solo' || path.startsWith('/solo/') ? 'page' : undefined}>Solo</a>
          <a href="/rooms" aria-current={path === '/rooms' || path.startsWith('/rooms/') ? 'page' : undefined}>Multiplayer</a>
          <a href="/how-to-play" aria-current={path === '/how-to-play' ? 'page' : undefined}>How to Play</a>
          <a href="/about" aria-current={path === '/about' ? 'page' : undefined}>About</a>
          {account?.is_admin && <a href="/admin" aria-current={path === '/admin' ? 'page' : undefined}>Admin</a>}
        </nav>
        <div className="header-actions">
          <a className="header-icon" href="/profile" aria-label="Profile" title="Profile" aria-current={path === '/profile' ? 'page' : undefined}>
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
              <circle cx="12" cy="7.5" r="3.5" />
              <path d="M4.5 21v-1.5a7.5 5 0 0 1 15 0V21" />
            </svg>
          </a>
          <ThemeToggle />
        </div>
      </div>
    </header>
    <main id="main" tabIndex={-1} className="site-body">
      {publicPage ?? <>
        {account === undefined && <Loading error={session.error} retry={session.retry} />}
        {account === null && <>
          {profileDeleted && <p className="notice" role="status">Your profile was deleted.</p>}
          <SignIn onSignedIn={(player) => { takeSignInPath(); setSessionOverride(player); }} />
        </>}
        {account && <Page path={path} account={account} onSignedOut={onSignedOut} />}
      </>}
    </main>
    <footer className="site-footer"><div className="site-footer-inner"><a href="/about#copyright">Copyright</a></div></footer>
  </>;
}

function Page({ path, account, onSignedOut }: { path: string; account: Account; onSignedOut: () => void }) {
  if (path === '/') return <PlayHome onSignedOut={onSignedOut} />;
  if (path === '/solo') return <SoloSetup onSignedOut={onSignedOut} />;
  if (path === '/rooms') return <Rooms onSignedOut={onSignedOut} />;
  if (path === '/profile') return <Profile account={account} onSignedOut={onSignedOut} />;
  if (path === '/admin') {
    if (account.is_admin) return <Admin onSignedOut={onSignedOut} />;
    return <><h1>Access denied</h1><p>An administrator account is required.</p><a href="/">Back to play</a></>;
  }

  const game = /^\/solo\/([a-f0-9]{32})$/i.exec(path);
  if (game) return <SoloGame id={game[1].toLowerCase()} onSignedOut={onSignedOut} />;
  const room = /^\/rooms\/([a-z0-9]{8})$/i.exec(path);
  if (room) return <QuoteRoom code={room[1].toUpperCase()} onSignedOut={onSignedOut} />;

  return <><h1>Page not found</h1><a href="/">Back to play</a></>;
}

createRoot(document.getElementById('root')!).render(<App />);
