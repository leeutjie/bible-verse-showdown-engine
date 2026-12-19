import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError } from './api';
import { ErrorNotice, Loading, useAction, useResource } from './shared';

type Phase = 'lobby' | 'open' | 'locked' | 'revealed';
type Role = 'host' | 'player';
type RoomSummary = { code: string; phase: Phase; role: Role; quote: string | null };
type Room = RoomSummary & {
  eligible: boolean;
  players: { id: string; display_name: string; role: Role; eligible: boolean }[];
  submitted_count: number;
  my_guess: string | null;
  my_submitted: boolean;
  candidates: { reference: string; text: string; score: number }[];
  results: { id: string; display_name: string; guess: string | null; total: number; reason: string | null; distance: number | null }[];
};

const roomApi = '/quote/rooms';
const loadRooms = (signal: AbortSignal) => api<RoomSummary[]>(roomApi, 'GET', undefined, signal);
const phaseName: Record<Phase, string> = {
  lobby: 'Lobby', open: 'Guessing open', locked: 'Guesses locked', revealed: 'Revealed',
};

export function Rooms({ onSignedOut }: { onSignedOut: () => void }) {
  const { data, error, retry } = useResource(loadRooms, onSignedOut);
  const { busy, run, error: actionError } = useAction(onSignedOut);

  return <>
    <h1>Multiplayer</h1>
    <div className="play-grid">
      <section className="panel play-card" aria-labelledby="host-title">
        <h2 id="host-title">Host a room</h2>
        <p>Invite friends and start a round with a Bible quote or fragment.</p>
        <button className="button" disabled={busy} onClick={() => void run(async () => {
          const room = await api<Room>(roomApi, 'POST', {});
          window.location.assign(`/rooms/${room.code}`);
        })}>Create room</button>
      </section>
      <section className="panel play-card" aria-labelledby="join-title">
        <h2 id="join-title">Join a room</h2>
        <form onSubmit={(event) => {
          event.preventDefault();
          const code = String(new FormData(event.currentTarget).get('code')).trim().toUpperCase();
          void run(async () => {
            const room = await api<Room>(`${roomApi}/${encodeURIComponent(code)}/join`, 'POST', {});
            window.location.assign(`/rooms/${room.code}`);
          });
        }}>
          <label htmlFor="join-code">Room code</label>
          <input id="join-code" className="code-input" name="code" required pattern="[A-Za-z0-9]{8}" maxLength={8} autoComplete="off" autoCapitalize="characters" spellCheck={false} />
          <button className="button secondary" disabled={busy}>Join room</button>
        </form>
      </section>
    </div>
    <ErrorNotice error={actionError} />
    <section className="panel" aria-labelledby="your-rooms-title">
      <h2 id="your-rooms-title">Your rooms</h2>
      {!data && <Loading error={error} retry={retry} />}
      {data?.length === 0 && <p className="muted">Rooms you host or join will appear here.</p>}
      <ul className="record-list">{data?.map((room) => <li key={room.code}>
        <div><strong>{room.code}</strong><p className="muted">{phaseName[room.phase]} · {room.role === 'host' ? 'Host' : 'Player'}</p>
          {room.quote && <p className="list-quote">{room.quote}</p>}</div>
        <a className="button secondary" href={`/rooms/${room.code}`} aria-label={`Open room ${room.code}`}>Open room</a>
      </li>)}</ul>
    </section>
  </>;
}

export function QuoteRoom({ code, onSignedOut }: { code: string; onSignedOut: () => void }) {
  const path = `${roomApi}/${encodeURIComponent(code)}`;
  const load = useCallback((signal: AbortSignal) => api<Room>(path, 'GET', undefined, signal).catch((error) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }), [path]);
  const { data, error, retry } = useResource(load, onSignedOut);
  const join = useAction(onSignedOut);
  const [joined, setJoined] = useState<Room>();
  const room = joined ?? data;

  return <>
    <a className="back-link" href="/rooms">← Multiplayer</a>
    <h1>Room {code}</h1>
    {room === undefined && <Loading error={error} retry={retry} />}
    {room === null && <section className="panel">
      <p>Join this room to see the round and its players.</p>
      <button className="button" disabled={join.busy} onClick={() => void join.run(async () => {
        setJoined(await api<Room>(`${path}/join`, 'POST', {}));
      })}>Join room</button>
      <ErrorNotice error={join.error} />
    </section>}
    {room && <RoomPlay initial={room} path={path} onSignedOut={onSignedOut} />}
  </>;
}

function RoomPlay({ initial, path, onSignedOut }: { initial: Room; path: string; onSignedOut: () => void }) {
  const [room, setRoom] = useState(initial);
  const [guess, setGuess] = useState(initial.my_guess ?? '');
  const [copyStatus, setCopyStatus] = useState('');
  const [pollError, setPollError] = useState('');
  const { busy, error, run } = useAction(onSignedOut);
  const mutation = useRef(0);
  const writing = useRef(false);

  useEffect(() => {
    if (room.phase === 'revealed') return;
    const request = new AbortController();
    let timer: ReturnType<typeof setTimeout>;

    async function poll() {
      if (document.visibilityState === 'visible' && !writing.current) {
        const version = mutation.current;
        try {
          const update = await api<Room>(path, 'GET', undefined, request.signal);
          if (request.signal.aborted) return;
          if (version === mutation.current) setRoom(update);
          setPollError('');
        } catch (failure) {
          if (request.signal.aborted) return;
          if (failure instanceof ApiError && failure.status === 401) {
            onSignedOut();
            return;
          }
          if (failure instanceof ApiError && failure.status === 404) {
            setPollError('This room is no longer available.');
            return;
          }
          setPollError('Could not refresh the room. Retrying…');
        }
      }
      timer = setTimeout(poll, 5000);
    }

    timer = setTimeout(poll, 5000);
    return () => { clearTimeout(timer); request.abort(); };
  }, [room.phase, path, onSignedOut]);

  function update(action: string, body: object = {}) {
    void run(async () => {
      mutation.current += 1;
      writing.current = true;
      try {
        const state = await api<Room>(`${path}/${action}`, 'PUT', body);
        setRoom(state);
        setPollError('');
        if (action === 'guess') setGuess(state.my_guess ?? '');
      } finally {
        writing.current = false;
      }
    });
  }

  const isHost = room.role === 'host';
  return <>
    <div className="room-toolbar actions">
      <strong role="status">{phaseName[room.phase]}</strong>
      <button className="button secondary" type="button" onClick={async () => {
        try {
          await navigator.clipboard.writeText(`${window.location.origin}/rooms/${room.code}`);
          setCopyStatus('Invite link copied.');
        } catch {
          setCopyStatus('Copy the address from your browser.');
        }
      }}>Copy invite link</button>
      <span className="muted" role="status">{copyStatus}</span>
    </div>
    <div className="room-layout">
      <div>
        {room.quote && <blockquote className="scripture">{room.quote}</blockquote>}
        {room.phase === 'lobby' && <section className="panel">
          {isHost ? <form onSubmit={(event) => {
            event.preventDefault();
            const quote = String(new FormData(event.currentTarget).get('quote')).trim();
            update('open', { quote });
          }}>
            <label htmlFor="room-quote">Quote or verse fragment</label>
            <textarea id="room-quote" name="quote" required minLength={3} maxLength={500} rows={4} aria-describedby="room-quote-help" />
            <p id="room-quote-help" className="muted">Enter at least two words. Players must join before you open guessing to score in this round.</p>
            <button className="button" disabled={busy}>Open guessing</button>
          </form> : <p>Waiting for the host to open guessing.</p>}
        </section>}
        {room.phase === 'open' && <section className="panel">
          {room.eligible ? <form onSubmit={(event) => { event.preventDefault(); update('guess', { reference: guess }); }}>
            <label htmlFor="room-guess">Where is this quote?</label>
            <input id="room-guess" value={guess} onChange={(event) => setGuess(event.target.value)} placeholder="John 3:16" maxLength={80} autoComplete="off" />
            <div className="actions">
              <button className="button" disabled={busy || !guess.trim()}>{room.my_submitted ? 'Update guess' : 'Submit guess'}</button>
              <button className="text-button" type="button" disabled={busy} onClick={() => update('guess', { reference: '' })}>Pass</button>
            </div>
            <p className="muted" role="status">{room.my_submitted && (room.my_guess ? `Saved guess: ${room.my_guess}.` : 'Pass saved.')} {room.my_submitted && 'You can change your answer until the host locks guesses.'}</p>
          </form> : <p>You joined after guessing opened. You can watch the round and see the reveal.</p>}
          {isHost && <button className="button secondary" disabled={busy} type="button" onClick={() => update('lock')}>Lock guesses</button>}
        </section>}
        {room.phase === 'locked' && <section className="panel">
          <p>{isHost ? 'Guessing has ended. Reveal when everyone is ready.' : 'Waiting for the host to reveal the matches.'}</p>
          {room.my_guess && <p>Your locked guess: {room.my_guess}</p>}
          {isHost && <button className="button" disabled={busy} onClick={() => update('reveal')}>Reveal matches</button>}
        </section>}
        {room.phase === 'revealed' && <QuoteResults room={room} />}
        <ErrorNotice error={error || pollError} />
      </div>
      <aside className="panel" aria-labelledby="room-players-title">
        <h2 id="room-players-title">Players</h2>
        {room.phase !== 'lobby' && <p className="muted" role="status">{room.submitted_count} of {room.players.filter(({ eligible }) => eligible).length} submitted</p>}
        <ul className="record-list players">{room.players.map((player) => <li key={player.id}>
          <strong>{player.display_name}</strong>
          {(player.role === 'host' || (room.phase !== 'lobby' && !player.eligible)) && <span className="muted">{player.role === 'host' ? 'Host' : 'Watching'}</span>}
        </li>)}</ul>
      </aside>
    </div>
  </>;
}

function QuoteResults({ room }: { room: Room }) {
  return <>
    <section className="panel" aria-labelledby="matches-title">
      <h2 id="matches-title">Verse matches</h2>
      <ol className="match-list">{room.candidates.map((candidate, index) => <li key={candidate.reference}>
        <div><h3>{candidate.reference}</h3>{index === 0 && <span className="phase-label">Scoring target</span>}</div>
        <p className="match-score">{candidate.score}% match</p>
        <p className="match-passage">{candidate.text}</p>
      </li>)}</ol>
    </section>
    <section className="panel" aria-labelledby="results-title">
      <h2 id="results-title">Round scores</h2>
      <ul className="record-list">{room.results.map((result) => <li key={result.id}>
        <div><strong>{result.display_name}</strong><p className="muted">{result.guess ?? 'Pass'}{result.distance !== null && ` · ${result.distance} ${result.distance === 1 ? 'verse' : 'verses'} away`}</p></div>
        <strong>{result.total} points</strong>
      </li>)}</ul>
    </section>
  </>;
}
