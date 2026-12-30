import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { Account } from './api';
import { ErrorNotice, Loading, useAction, useResource } from './shared';
import { rememberSignInPath } from './signInPath';

const accountOptions = (signal: AbortSignal) => api<{ sso: boolean; provider: string | null }>('/auth/options', 'GET', undefined, signal);

export function SignIn({ onSignedIn }: { onSignedIn: (account: Account) => void }) {
  const { data: options, error: optionsError, retry } = useResource(accountOptions);
  const { busy, error, run } = useAction();
  const [mode, setMode] = useState<'login' | 'signup'>('login');

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const passwordField = form.elements.namedItem('password') as HTMLInputElement;
    void run(async () => {
      try {
        onSignedIn(await api<Account>(`/auth/${mode}`, 'POST', {
          username: String(fields.get('username')).trim(),
          password: String(fields.get('password')),
        }));
      } finally {
        passwordField.value = '';
      }
    });
  }

  return <div className="auth-layout">
    <div className="auth-lead">
      <h1>Find the verse.<br />Make your guess.</h1>
      <p>Practice on your own or bring a quote for your friends to place in the Bible.</p>
    </div>
    <section className="panel auth-panel" aria-labelledby="auth-title">
      <h2 id="auth-title">{mode === 'login' ? 'Sign in' : 'Create an account'}</h2>
      {!options && !optionsError && <Loading error="" />}
      {options?.sso && <div className="auth-provider">
        <button className="button" disabled={busy} type="button" onClick={() => void run(async () => {
          const { authorization_url } = await api<{ authorization_url: string }>('/auth/sso', 'POST', {});
          rememberSignInPath();
          window.location.assign(authorization_url);
        })}>{options.provider ? `Continue with ${options.provider}` : 'Continue with single sign-on'}</button>
        <p className="muted">You play under a random name. The game never sees your real name or email address.</p>
        <p className="auth-or">or use a password</p>
      </div>}
      {(options || optionsError) && <form onSubmit={submit}>
        <label htmlFor="username">Username</label>
        <input id="username" name="username" required disabled={busy} pattern="[A-Za-z0-9_]{3,32}" maxLength={32} autoComplete="username" />
        <label htmlFor="password">Password</label>
        <input id="password" name="password" type="password" required disabled={busy} maxLength={128} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} />
        {mode === 'signup' && <p className="muted">Keep your password somewhere safe. A forgotten one can't be reset.</p>}
        <button className={options?.sso ? 'button secondary' : 'button'} disabled={busy}>{mode === 'login' ? 'Sign in' : 'Create account'}</button>
      </form>}
      <button className="text-button" type="button" disabled={busy} onClick={() => setMode(mode === 'login' ? 'signup' : 'login')}>
        {mode === 'login' ? 'Create an account' : 'Use an existing account'}
      </button>
      <ErrorNotice error={error} />
      {optionsError && <Loading error={optionsError} retry={retry} />}
    </section>
  </div>;
}

export function Profile({ account, onSignedOut }: { account: Account; onSignedOut: () => void }) {
  const { busy, error, run } = useAction(onSignedOut);
  const [confirmation, setConfirmation] = useState('');

  return <>
    <h1>Your profile</h1>
    <section className="panel profile-panel" aria-label="Profile details">
      <dl><dt>Display name</dt><dd>{account.display_name}</dd><dt>Account ID</dt><dd><code>{account.id}</code></dd></dl>
      <button className="button secondary" type="button" disabled={busy} onClick={() => void run(async () => {
        await api('/auth/logout', 'POST', {});
        onSignedOut();
      })}>Sign out</button>
    </section>
    <section className="panel delete-panel" aria-labelledby="delete-title">
      <h2 id="delete-title">Delete profile</h2>
      <p>This permanently removes your account and game data and signs you out on every device.</p>
      <form onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          await api('/profile', 'DELETE', { confirmation });
          window.location.replace('/?profile=deleted');
        });
      }}>
        <label htmlFor="delete-profile-confirmation">Type DELETE to confirm</label>
        <input value={confirmation} onChange={(event) => setConfirmation(event.target.value)} id="delete-profile-confirmation" autoComplete="off" required />
        <button className="button danger" disabled={confirmation !== 'DELETE' || busy}>Delete my profile</button>
      </form>
      <ErrorNotice error={error} />
    </section>
  </>;
}

type AdminAccount = Account & { username: string | null; blocked: boolean };
type AdminPage = { accounts: AdminAccount[]; next_offset: number | null };
const pageSize = 50;
const fetchAccounts = (query: string, offset: number, signal?: AbortSignal) => {
  const params = new URLSearchParams({ q: query, offset: String(offset), limit: String(pageSize) });
  return api<AdminPage>(`/admin/accounts?${params}`, 'GET', undefined, signal);
};
const initialAccounts = (signal: AbortSignal) => fetchAccounts('', 0, signal);

export function Admin({ onSignedOut }: { onSignedOut: () => void }) {
  const { data, error: loadError, retry } = useResource(initialAccounts, onSignedOut);
  const { busy, error, run } = useAction(onSignedOut);
  const [search, setSearch] = useState({ query: '', offset: 0 });
  const [updatedPage, setUpdatedPage] = useState<AdminPage>();
  const [target, setTarget] = useState<AdminAccount>();
  const [confirmation, setConfirmation] = useState('');
  const [wasRequested, setWasRequested] = useState(false);
  const [notice, setNotice] = useState('');
  const removeDialog = useRef<HTMLDialogElement>(null);
  const page = updatedPage ?? data;

  useEffect(() => {
    if (target && !removeDialog.current?.open) removeDialog.current?.showModal();
  }, [target]);

  function closeDialog() {
    removeDialog.current?.close();
    setTarget(undefined);
  }

  async function loadPage(query: string, offset: number) {
    const next = await fetchAccounts(query, offset);
    setUpdatedPage(next);
    setSearch({ query, offset });
    setTarget(undefined);
  }

  return <>
    <h1>Manage accounts</h1>
    <section className="panel" aria-label="User accounts">
      <form className="inline-form" onSubmit={(event) => {
        event.preventDefault();
        const query = String(new FormData(event.currentTarget).get('query')).trim();
        void run(() => loadPage(query, 0));
      }}>
        <div><label htmlFor="account-search">Search accounts</label><input id="account-search" name="query" type="search" maxLength={60} placeholder="Username or display name" /></div>
        <button className="button secondary" disabled={busy}>Search</button>
      </form>
      {!target && <ErrorNotice error={error} />}
      {notice && <p className="notice" role="status">{notice}</p>}
      {!page && <Loading error={loadError} retry={retry} />}
      {page && <>
        {page.accounts.length === 0 && <p className="muted">No accounts found.</p>}
        <ul className="record-list">{page.accounts.map((account) => <li key={account.id}>
          <div><strong>{account.display_name}</strong><p className="muted">{[account.username, account.is_admin ? 'Admin' : account.blocked ? 'Blocked' : 'Active'].filter(Boolean).join(' · ')}</p></div>
          {!account.is_admin && <div className="actions">
            <button className="button secondary" type="button" disabled={busy} onClick={() => void run(async () => {
              const changed = await api<AdminAccount>(`/admin/accounts/${account.id}`, 'PATCH', { blocked: !account.blocked });
              setUpdatedPage({ ...page, accounts: page.accounts.map((row) => row.id === changed.id ? changed : row) });
              setNotice(`${changed.display_name} ${changed.blocked ? 'blocked' : 'unblocked'}.`);
            })}>{account.blocked ? 'Unblock' : 'Block'}</button>
            <button className="text-button danger-text" disabled={busy} type="button" onClick={() => {
              setTarget(account);
              setWasRequested(false);
              setConfirmation('');
            }}>Remove</button>
          </div>}
        </li>)}</ul>
        {(search.offset > 0 || page.next_offset !== null) && <div className="actions">
          {search.offset > 0 && <button className="button secondary" disabled={busy} onClick={() => void run(() => loadPage(search.query, Math.max(0, search.offset - pageSize)))}>Previous page</button>}
          {page.next_offset !== null && <button className="button secondary" disabled={busy} onClick={() => void run(() => loadPage(search.query, page.next_offset ?? 0))}>Next page</button>}
        </div>}
      </>}
    </section>
    {target && <dialog ref={removeDialog} className="panel delete-panel" aria-labelledby="remove-title" onCancel={(event) => {
      event.preventDefault();
      if (!busy) closeDialog();
    }}>
      <h2 id="remove-title">Remove {target.display_name}</h2>
      <p className="muted">Account ID <code>{target.id}</code></p>
      <p>This permanently removes the account and its game data.</p>
      <form onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          await api(`/admin/accounts/${target.id}`, 'DELETE', { confirmation, requested: wasRequested });
          if (page) setUpdatedPage({ ...page, accounts: page.accounts.filter((account) => account.id !== target.id) });
          closeDialog();
          setNotice(`${target.display_name} removed.`);
        });
      }}>
        <label className="checkbox">
          <input type="checkbox" checked={wasRequested} onChange={(event) => setWasRequested(event.target.checked)} required />
          I verified the account holder requested deletion.
        </label>
        <label htmlFor="remove-confirmation">Type DELETE to confirm</label>
        <input id="remove-confirmation" autoComplete="off" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} required />
        <div className="actions">
          <button className="button danger" disabled={busy || !wasRequested || confirmation !== 'DELETE'}>Remove account</button>
          <button className="button secondary" type="button" disabled={busy} onClick={closeDialog}>Cancel</button>
        </div>
      </form>
      <ErrorNotice error={error} />
    </dialog>}
  </>;
}
