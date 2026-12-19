"use strict";

const byId = (id) => document.getElementById(id);
const statusMessage = byId("status");
const gameKey = "verse-showdown-solo-game";
let game = null;
let busy = false;
let esvRequest = null;

async function api(path, method = "GET", body, options = {}) {
  const response = await fetch(`/api${path}`, {
    ...options,
    method,
    headers: body === undefined ? {} : {"Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return null;
  const data = await response.json();
  if (!response.ok) {
    const message = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg).join(" ")
      : data.detail;
    const error = new Error(message || "The request failed.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function task(action) {
  return async (event) => {
    if (event) event.preventDefault();
    if (busy) return;
    busy = true;
    statusMessage.textContent = "";
    try {
      await action(event);
    } catch (error) {
      statusMessage.textContent = error.message;
    } finally {
      busy = false;
    }
  };
}

function show(panel) {
  for (const id of ["authentication", "setup", "game"]) byId(id).hidden = id !== panel;
  if (panel !== "game") clearEsvPassage();
}

function clearEsvPassage() {
  esvRequest?.abort();
  esvRequest = null;
  byId("esv-passage").hidden = true;
  byId("esv-text").textContent = "";
  byId("esv-status").textContent = "";
  const toggle = byId("esv-toggle");
  toggle.disabled = false;
  toggle.setAttribute("aria-expanded", "false");
  toggle.textContent = "Show ESV text";
}

function renderClue() {
  byId("clue").textContent = game.clue.text;
  byId("hint-controls").hidden = !game.can_expand && !game.hint_penalty;
  byId("expand-clue").hidden = !game.can_expand;
  byId("hint-status").textContent = game.hint_penalty
    ? `Hint penalty: ${game.hint_penalty} points`
    : "";
}

function showClue() {
  show("game");
  clearEsvPassage();
  byId("result").hidden = true;
  byId("guess-form").hidden = false;
  byId("round-title").textContent = `Round ${game.clue.number} of ${game.rounds}`;
  byId("game-score").textContent = `${game.total} points this game`;
  renderClue();
  byId("clue").hidden = false;
  byId("reference").value = "";
  byId("preview").textContent = "";
  byId("round-title").focus();
}

function reveal() {
  const result = game.last_result;
  show("game");
  clearEsvPassage();
  byId("esv-reference").hidden = !result.esv_url;
  byId("esv-toggle").hidden = !result.esv_available;
  if (result.esv_url) {
    byId("esv-link").href = result.esv_url;
  } else {
    byId("esv-link").removeAttribute("href");
  }
  byId("guess-form").hidden = true;
  byId("hint-controls").hidden = true;
  byId("result").hidden = false;
  byId("round-title").textContent = `Round ${result.number} of ${game.rounds}`;
  byId("game-score").textContent = `${game.total} points this game`;
  byId("answer").textContent = `${result.answer} · ${result.total} points`;
  const guess = result.guess ? `Guess: ${result.guess}.` : "Passed.";
  const reason = result.reason ? ` ${result.reason}.` : "";
  const penalty = result.hint_penalty ? ` Hint penalty: ${result.hint_penalty} points.` : "";
  byId("breakdown").textContent =
    `${guess} Book ${result.book} · Chapter ${result.chapter} · Verse ${result.verse} · Related ${result.related}.${reason}${penalty}`;
  byId("next").textContent = game.clue ? "Next round" : "New game";
  byId("next").focus();
}

async function signedIn(account) {
  byId("player-name").textContent = account.display_name;
  byId("account").hidden = false;
  const sections = await api("/solo/sections");
  const select = byId("section");
  select.replaceChildren();
  for (const [id, label] of Object.entries(sections)) select.add(new Option(label, id));
  const previous = localStorage.getItem(gameKey);
  if (previous) {
    try {
      game = await api(`/solo/games/${encodeURIComponent(previous)}`);
    } catch (error) {
      if (error.status !== 404 && error.status !== 409) throw error;
      localStorage.removeItem(gameKey);
    }
  }
  if (game?.last_result) {
    byId("clue").hidden = true;
    reveal();
  } else if (game?.clue) {
    showClue();
  } else {
    show("setup");
  }
}

byId("auth-form").addEventListener("submit", task(async (event) => {
  const user = byId("username").value.trim();
  const password = byId("password").value;
  const route = event.submitter?.value === "signup" ? "signup" : "login";
  try {
    const account = await api(`/auth/${route}`, "POST", {username: user, password});
    await signedIn(account);
  } finally {
    byId("password").value = "";
  }
}));

byId("sso").addEventListener("click", task(async () => {
  const {authorization_url: url} = await api("/auth/sso", "POST", {});
  window.location.assign(url);
}));

byId("logout").addEventListener("click", task(async () => {
  await api("/auth/logout", "POST", {});
  byId("account").hidden = true;
  game = null;
  show("authentication");
}));

byId("setup-form").addEventListener("submit", task(async () => {
  game = await api("/solo/games", "POST", {
    section: byId("section").value,
    verse_limit: Number(byId("verse-limit").value),
  });
  localStorage.setItem(gameKey, game.id);
  showClue();
}));

byId("reference").addEventListener("input", () => { byId("preview").textContent = ""; });
byId("check-reference").addEventListener("click", task(async () => {
  const input = byId("reference").value;
  const {reference} = await api("/solo/guess-preview", "POST", {reference: input});
  if (byId("reference").value === input) {
    byId("preview").textContent = reference ? `Reads as ${reference}.` : "Blank guess";
  }
}));

async function submit(reference) {
  game = await api(`/solo/games/${game.id}/rounds/${game.clue.number}/guess`, "PUT", {reference});
  reveal();
}

byId("guess-form").addEventListener("submit", task(async () => submit(byId("reference").value)));
byId("pass").addEventListener("click", task(async () => submit("")));
byId("expand-clue").addEventListener("click", task(async () => {
  if (!game?.can_expand) return;
  const path = `/solo/games/${game.id}/rounds/${game.clue.number}/hints/${game.hint_step + 1}`;
  game = await api(path, "PUT", {});
  renderClue();
  if (!game.can_expand) byId("reference").focus();
}));
byId("esv-toggle").addEventListener("click", async () => {
  if (!byId("esv-passage").hidden) {
    clearEsvPassage();
    return;
  }
  const result = game?.last_result;
  if (!result?.esv_available || esvRequest || byId("result").hidden) return;

  const request = new AbortController();
  esvRequest = request;
  const toggle = byId("esv-toggle");
  toggle.disabled = true;
  byId("esv-status").textContent = "Loading ESV text…";
  try {
    const {text} = await api(
      `/solo/games/${encodeURIComponent(game.id)}/rounds/${result.number}/esv`,
      "GET",
      undefined,
      {signal: request.signal, cache: "no-store"}
    );
    if (esvRequest !== request) return;
    byId("esv-text").textContent = text;
    byId("esv-passage").hidden = false;
    byId("esv-status").textContent = "";
    toggle.setAttribute("aria-expanded", "true");
    toggle.textContent = "Hide ESV text";
  } catch {
    if (esvRequest !== request) return;
    byId("esv-status").textContent = "ESV text is unavailable. Read the passage at ESV.org.";
  } finally {
    if (esvRequest === request) {
      esvRequest = null;
      toggle.disabled = false;
    }
  }
});
window.addEventListener("pagehide", clearEsvPassage);
byId("next").addEventListener("click", () => {
  if (game.clue) {
    showClue();
  } else {
    localStorage.removeItem(gameKey);
    game = null;
    show("setup");
  }
});

task(async () => {
  const options = await api("/auth/options");
  byId("sso").hidden = !options.sso;
  let account;
  try {
    account = await api("/auth/me");
  } catch (error) {
    if (error.status !== 401) throw error;
    show("authentication");
    return;
  }
  await signedIn(account);
})();
