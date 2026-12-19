import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api';
import { ErrorNotice, Loading, useAction, useResource } from './shared';

type GameSummary = {
  id: string;
  section: string;
  ruleset: string;
  rounds: number;
  completed: number;
  total: number;
};
type GamesPage = { games: GameSummary[]; next_offset: number | null };
type RoundResult = {
  number: number;
  answer: string;
  guess: string | null;
  total: number;
  book: number;
  chapter: number;
  verse: number;
  related: number;
  reason: string | null;
  hint_penalty: number;
  esv_url: string | null;
  esv_available: boolean;
};
type Game = GameSummary & {
  clue: { number: number; text: string } | null;
  last_result: RoundResult | null;
  verse_limit: number;
  hint_step: number;
  hint_penalty: number;
  can_expand: boolean;
};

const soloApi = '/solo/games';
const getSections = (signal: AbortSignal) => api<Record<string, string>>('/solo/sections', 'GET', undefined, signal);
const getRecent = (signal: AbortSignal) => api<GamesPage>(soloApi, 'GET', undefined, signal);

export function PlayHome({ onSignedOut }: { onSignedOut: () => void }) {
  return <>
    <h1>Choose a mode</h1>
    <div className="play-grid">
      <section className="play-card play-card-solo">
        <h2>Solo practice</h2>
        <p>Guess the Bible reference in five rounds.</p>
        <a className="button" href="/solo">Set up a game</a>
      </section>
      <section className="play-card play-card-quote">
        <h2>Multiplayer</h2>
        <p>Bring a quote, invite friends, and guess where it appears.</p>
        <a className="button secondary" href="/rooms">Host or join</a>
      </section>
    </div>
    <GameList onSignedOut={onSignedOut} />
  </>;
}

function GameList({ onSignedOut }: { onSignedOut: () => void }) {
  const sections = useResource(getSections, onSignedOut);
  const initial = useResource(getRecent, onSignedOut);
  const { busy, error, run } = useAction(onSignedOut);
  const [older, setOlder] = useState<GameSummary[]>([]);
  const [nextPage, setNextPage] = useState<GamesPage>();
  const games = [...(initial.data?.games ?? []), ...older];
  const next = (nextPage ?? initial.data)?.next_offset;

  return <section className="panel" aria-labelledby="games-title">
    <h2 id="games-title">Solo games</h2>
    {!initial.data && <Loading error={initial.error} retry={initial.retry} />}
    {initial.data && games.length === 0 && <p className="muted">Your solo games will appear here.</p>}
    <ul className="record-list">{games.map((game) => <li key={game.id}>
      <div>
        <strong>{sections.data?.[game.section] ?? game.section}</strong>
        <p className="muted">{game.completed} of {game.rounds} rounds · {game.total} points</p>
      </div>
      <a href={`/solo/${game.id}`} className="button secondary" aria-label={`${game.completed < game.rounds ? 'Resume' : 'View result for'} ${sections.data?.[game.section] ?? game.section}, ${game.completed} of ${game.rounds} rounds`}>
        {game.completed < game.rounds ? 'Resume' : 'View result'}
      </a>
    </li>)}</ul>
    {next != null && <button className="button secondary" disabled={busy} onClick={() => void run(async () => {
      const page = await api<GamesPage>(`${soloApi}?offset=${next}`);
      setOlder((previous) => [...previous, ...page.games.filter((game) => !games.some(({ id }) => id === game.id))]);
      setNextPage(page);
    })}>Show more games</button>}
    <ErrorNotice error={error} />
  </section>;
}

export function SoloSetup({ onSignedOut }: { onSignedOut: () => void }) {
  const { data: sections, error, retry } = useResource(getSections, onSignedOut);
  const start = useAction(onSignedOut);

  return <>
    <h1>Solo practice</h1>
    <section className="panel" aria-labelledby="new-game-title">
      <h2 id="new-game-title">New game</h2>
      {!sections ? <Loading error={error} retry={retry} /> : <form className="inline-form" onSubmit={(event) => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        void start.run(async () => {
          const game = await api<Game>(soloApi, 'POST', { section: fields.get('section'), verse_limit: Number(fields.get('verse_limit')) });
          window.location.assign(`/solo/${game.id}`);
        });
      }}>
        <div><label htmlFor="section">Bible section</label><select id="section" name="section" defaultValue="all">
          {Object.entries(sections).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></div>
        <div><label htmlFor="verse-limit">Maximum verses per clue</label><input id="verse-limit" name="verse_limit" type="number" min={1} max={10} defaultValue={10} required /></div>
        <button className="button" disabled={start.busy}>Play five rounds</button>
      </form>}
      <ErrorNotice error={start.error} />
    </section>
    <GameList onSignedOut={onSignedOut} />
  </>;
}

export function SoloGame({ id, onSignedOut }: { id: string; onSignedOut: () => void }) {
  const path = `${soloApi}/${encodeURIComponent(id)}`;
  const load = useCallback((signal: AbortSignal) => api<Game>(path, 'GET', undefined, signal), [path]);
  const { data, error, retry } = useResource(load, onSignedOut);
  if (!data) return <><h1>Solo practice</h1><Loading error={error} retry={retry} /></>;
  return <SoloRound initial={data} path={path} onSignedOut={onSignedOut} />;
}

function SoloRound({ initial, path, onSignedOut }: { initial: Game; path: string; onSignedOut: () => void }) {
  const [game, setGame] = useState(initial);
  const [revealed, setRevealed] = useState(Boolean(initial.last_result));
  const [reference, setReference] = useState('');
  const [preview, setPreview] = useState<{ input: string; message: string }>();
  const { busy, error, run } = useAction(onSignedOut);
  const roundTitle = useRef<HTMLHeadingElement>(null);
  const result = revealed ? game.last_result : null;
  const clue = game.clue;
  const round = result?.number ?? clue?.number ?? game.rounds;

  useEffect(() => { roundTitle.current?.focus(); }, [round, revealed]);

  function submit(value: string) {
    if (!clue) return;
    void run(async () => {
      setGame(await api<Game>(`${path}/rounds/${clue.number}/guess`, 'PUT', { reference: value }));
      setRevealed(true);
    });
  }

  return <>
    <a className="back-link" href="/solo">← Solo practice</a>
    <header className="round-heading">
      <div><h1 ref={roundTitle} tabIndex={-1}>Round {round} of {game.rounds}</h1>
        <p className="muted">American Standard Version</p></div>
      <div className="score"><strong>{game.total}</strong><span>points</span></div>
    </header>
    <progress className="round-progress" value={game.completed} max={game.rounds} aria-label="Completed rounds" />
    {result ? <section className="panel" aria-labelledby="solo-answer">
      <p className="field-note">Answer</p>
      <h2 id="solo-answer">{result.answer}</h2>
      <p><strong>{result.total} points</strong> this round</p>
      <p>{result.guess ? `Your guess was ${result.guess}.` : 'You passed.'} {result.reason && `${result.reason}.`}</p>
      <ul className="score-breakdown">
        <li>Book <strong>{result.book}</strong></li><li>Chapter <strong>{result.chapter}</strong></li>
        <li>Verse <strong>{result.verse}</strong></li><li>Related <strong>{result.related}</strong></li>
        {result.hint_penalty > 0 && <li>Hints <strong>−{result.hint_penalty}</strong></li>}
      </ul>
      <EsvText key={result.number} result={result} path={path} onSignedOut={onSignedOut} />
      <div className="actions">
        {clue ? <button className="button" onClick={() => { setReference(''); setPreview(undefined); setRevealed(false); }}>Next round</button>
          : <a href="/solo" className="button">New game</a>}
      </div>
    </section> : clue && <>
      <blockquote className="scripture">{clue.text}</blockquote>
      <section className="panel" aria-label="Submit your guess">
        {(game.can_expand || game.hint_penalty > 0) && <div className="actions hint-actions">
          {game.can_expand && <button className="button secondary" type="button" disabled={busy} onClick={() => void run(async () => {
            setGame(await api<Game>(`${path}/rounds/${clue.number}/hints/${game.hint_step + 1}`, 'PUT', {}));
          })}>Add context (−100 points)</button>}
          <span className="muted" aria-live="polite">{game.hint_penalty > 0 && `Hint penalty ${game.hint_penalty} points`}</span>
        </div>}
        <form onSubmit={(event) => { event.preventDefault(); submit(reference); }}>
          <label htmlFor="solo-reference">Where is this verse?</label>
          <input id="solo-reference" value={reference} onChange={(event) => { setReference(event.target.value); setPreview(undefined); }} placeholder="John 3:16" maxLength={80} autoComplete="off" aria-describedby="reference-preview" />
          <p id="reference-preview" className="muted" aria-live="polite">{preview?.input === reference && preview.message}</p>
          <div className="actions">
            <button className="button" disabled={busy}>Submit guess</button>
            <button className="button secondary" type="button" disabled={busy} onClick={() => void run(async () => {
              const found = await api<{ reference: string | null }>('/solo/guess-preview', 'POST', { reference });
              setPreview({ input: reference, message: found.reference ? `Reads as ${found.reference}.` : 'Blank guess.' });
            })}>Check reference</button>
            <button className="text-button" type="button" disabled={busy} onClick={() => submit('')}>Pass</button>
          </div>
        </form>
      </section>
    </>}
    <ErrorNotice error={error} />
  </>;
}

function EsvText({ result, path, onSignedOut }: { result: RoundResult; path: string; onSignedOut: () => void }) {
  const { busy, error, run } = useAction(onSignedOut);
  const [text, setText] = useState('');

  if (!result.esv_url) return null;
  return <>
    <div className="actions esv-actions">
      <a href={result.esv_url} target="_blank" rel="noreferrer">Read at ESV.org <span aria-hidden="true">↗</span></a>
      {result.esv_available && <button className="button secondary" type="button" disabled={busy} aria-controls="esv-passage" aria-expanded={Boolean(text)} onClick={() => {
        if (text) setText('');
        else void run(async () => setText((await api<{ text: string }>(`${path}/rounds/${result.number}/esv`)).text));
      }}>{text ? 'Hide ESV text' : busy ? 'Loading ESV…' : 'Show ESV text'}</button>}
    </div>
    <figure id="esv-passage" hidden={!text}>
      <blockquote className="scripture">{text}</blockquote>
      <figcaption className="muted">English Standard Version (ESV) · <a href="/esv-attribution">Copyright</a></figcaption>
    </figure>
    <ErrorNotice error={error} />
  </>;
}
