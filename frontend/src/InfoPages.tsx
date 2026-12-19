import { useLayoutEffect } from 'react';
import type { ReactNode } from 'react';
import { api } from './api';
import { Loading, useResource } from './shared';
import './info-pages.css';

type ApiMetadata = { api_version: string; esv_attribution_available: boolean };

const loadMetadata = (signal: AbortSignal) => api<ApiMetadata>('/meta', 'GET', undefined, signal);

function InfoPage({ children }: { children: ReactNode }) {
  useLayoutEffect(() => {
    const sectionId = window.location.hash.slice(1);
    if (sectionId) document.getElementById(sectionId)?.scrollIntoView();
  }, []);

  return <div className="info-page">{children}</div>;
}

export function About() {
  const { data: metadata, error, retry } = useResource(loadMetadata);

  return <InfoPage>
    <header className="info-heading">
      <h1>About</h1>
      <p>Bible Verse Showdown is a Bible reference game. Practice on your own or invite friends to guess the source of a quote.</p>
      <p><a href="/how-to-play">Learn how to play</a></p>
    </header>

    <section className="panel" aria-labelledby="api-title">
      <h2 id="api-title">API</h2>
      {metadata ? <dl className="info-facts">
        <dt>API version</dt><dd><code>{metadata.api_version}</code></dd>
        <dt>Base path</dt><dd><code>/api/{metadata.api_version}</code></dd>
      </dl> : <Loading error={error} retry={retry} />}
      <div className="actions">
        <a className="button secondary" href="/docs">API documentation</a>
        <a href="/openapi.json">OpenAPI schema</a>
      </div>
    </section>

    <section className="panel" id="copyright" aria-labelledby="copyright-title">
      <h2 id="copyright-title">Copyright</h2>
      <div className="info-credit">
        <h3>Game software</h3>
        <p>© 2026 Louis Becker and Johannes Coetzee. Released under the MIT License.</p>
      </div>
      <div className="info-credit">
        <h3>American Standard Version (ASV)</h3>
        <p>Game clues and quote matching use the public-domain 1901 edition. <a href="https://ebible.org/Bible/details.php?id=eng-asv">ASV edition details</a></p>
      </div>
      <div className="info-credit">
        <h3>English Standard Version (ESV)</h3>
        <p>The ESV is © 2001 Crossway. Solo reveals can link to the corresponding ESV passage. <a href="https://www.esv.org/api/">Crossway’s API terms and copyright notices</a></p>
        {metadata?.esv_attribution_available && <p><a href="/esv-attribution">ESV copyright notice for this site</a></p>}
      </div>
    </section>
  </InfoPage>;
}

export function HowToPlay() {
  return <InfoPage>
    <header className="info-heading">
      <h1>How to play</h1>
      <p>Read the clue and guess where it appears in the Bible. You can enter a book, a book and chapter, or the full reference.</p>
      <nav className="actions" aria-label="On this page">
        <a href="#solo-rules">Solo</a>
        <a href="#multiplayer-rules">Multiplayer</a>
        <a href="#scoring">Scoring</a>
      </nav>
    </header>

    <section className="panel" id="solo-rules" aria-labelledby="solo-rules-title">
      <h2 id="solo-rules-title">Solo</h2>
      <ol className="info-list">
        <li><strong>Set up your game.</strong> Choose a Bible section and the maximum verses per clue. A game lasts five rounds.</li>
        <li><strong>Read the clue.</strong> Each round starts with one ASV verse. Use <strong>Add context</strong> up to twice when there is room within the chapter and your verse limit. Each hint costs 100 points.</li>
        <li><strong>Guess or pass.</strong> Enter a reference such as <code>John 3:16</code> and submit it to reveal the answer. <strong>Check reference</strong> previews how your entry is read. Choose <strong>Pass</strong> to skip.</li>
        <li><strong>See your score.</strong> The reveal shows the points you earned and a link to ESV.org where available. Continue to the next round or resume later from your saved games.</li>
      </ol>
      <div className="actions"><a href="/solo" className="button secondary">Go to Solo</a></div>
    </section>

    <section className="panel" id="multiplayer-rules" aria-labelledby="multiplayer-rules-title">
      <h2 id="multiplayer-rules-title">Multiplayer</h2>
      <ol className="info-list">
        <li><strong>Host or join a room.</strong> The host shares a room code or invite link. Join before guessing opens to earn points. Late arrivals can watch the round.</li>
        <li><strong>Open guessing.</strong> The host enters a Bible quote or fragment. The game looks for exact and similar wording in the ASV and fixes the top match as the target. If the quote has no close match or is too broad, try a longer or more exact excerpt.</li>
        <li><strong>Submit a guess or pass.</strong> The host can guess too. Each player can change their entry until the host locks guesses. A missing guess scores zero.</li>
        <li><strong>Reveal matches.</strong> Once the host reveals the round, everyone sees the candidate passages, match percentages and round scores. For a passage spanning two verses, points are based on its first verse.</li>
      </ol>
      <div className="actions"><a href="/rooms" className="button secondary">Go to Multiplayer</a></div>
    </section>

    <section className="panel" id="scoring" aria-labelledby="scoring-title">
      <h2 id="scoring-title">Scoring</h2>
      <p>For a target of <code>John 3:16</code>, guessing <code>John</code> earns 300 points, <code>John 3</code> earns 600, and <code>John 3:16</code> earns 1,000 before any hint deductions.</p>
      <ul className="info-list">
        <li><strong>Book, chapter and exact verse.</strong> The correct book earns 300 points. The correct chapter adds 300. An exact match adds another 400. In Solo, a reference with identical verse text in the selected section can also earn 1,000.</li>
        <li><strong>Nearby verses.</strong> A full guess in the correct chapter can earn up to 200 additional points. The bonus drops with distance and only applies within a window of 2 to 25 verses based on chapter length. Across a chapter boundary in the correct book, a guess one verse away adds 150 points and two verses away adds 75.</li>
        <li><strong>Related passages.</strong> A guess in a different eligible book can earn 150 points for a recognized parallel, 100 for a guess within two verses across a book boundary, or 50 for a related numbered book such as 1 and 2 Kings.</li>
        <li><strong>Passes and hints.</strong> A pass earns zero. Each Solo hint subtracts 100 points from that round, with a minimum score of zero.</li>
      </ul>
      <p>Distances count verses in ASV order. Solo adds your five round scores. In Multiplayer, a match percentage measures wording similarity. Player points come from the submitted reference.</p>
    </section>
  </InfoPage>;
}
