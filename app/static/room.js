// The game room page. The server sends a fresh snapshot of the room after every change, and
// this script redraws the page from the latest one. The only other things it keeps track of
// are what the player is in the middle of choosing, and a few details of the page itself.
// ROOM_CODE, MAX_PLAYERS, ASSAF_PENALTY and COMPUTER_LEVEL_NAMES come from room.html.

const SUIT_SYMBOLS = {Hearts: '♥', Diamonds: '♦', Clubs: '♣', Spades: '♠'};
const PLAYER_ID_KEY = `yaniv-player-id-${ROOM_CODE}`;  // per browser tab, so each tab can be a different player

const page = {
  problem: document.getElementById('problem'),
  connectionLost: document.getElementById('connection-lost'),
  inviteLink: document.getElementById('invite-link'),
  copyInvite: document.getElementById('copy-invite'),
  joinForm: document.getElementById('join-form'),
  joinName: document.getElementById('join-name'),
  joinProblem: document.getElementById('join-problem'),
  lobby: document.getElementById('lobby'),
  seatCount: document.getElementById('seat-count'),
  seatList: document.getElementById('seat-list'),
  listing: document.getElementById('listing'),
  hostControls: document.getElementById('host-controls'),
  computerLevel: document.getElementById('computer-level'),
  addComputer: document.getElementById('add-computer'),
  startGame: document.getElementById('start-game'),
  waitingForHost: document.getElementById('waiting-for-host'),
  table: document.getElementById('table'),
  roundNumber: document.getElementById('round-number'),
  seats: document.getElementById('seats'),
  pile: document.getElementById('pile'),
  deck: document.getElementById('deck'),
  lastMove: document.getElementById('last-move'),
  turnPrompt: document.getElementById('turn-prompt'),
  yanivCall: document.getElementById('yaniv-call'),
  yanivCallText: document.getElementById('yaniv-call-text'),
  callAssaf: document.getElementById('call-assaf'),
  discardChoices: document.getElementById('discard-choices'),
  hand: document.getElementById('hand'),
  handValue: document.getElementById('hand-value'),
  callYaniv: document.getElementById('call-yaniv'),
  gameOver: document.getElementById('game-over'),
  winner: document.getElementById('winner'),
  finalScores: document.getElementById('final-scores'),
  backToLobby: document.getElementById('back-to-lobby'),
  gameOverWaiting: document.getElementById('game-over-waiting'),
  log: document.getElementById('log'),
  scoreboard: document.getElementById('scoreboard'),
  scoreboardTable: document.getElementById('scoreboard-table'),
  roundResults: document.getElementById('round-results'),
  roundResultsTitle: document.getElementById('round-results-title'),
  roundResultsBody: document.getElementById('round-results-body'),
};
const roundResultsPopup = new bootstrap.Modal(page.roundResults);

let socket = null;
let keepReconnecting = true;
let room = null;              // the latest snapshot of the room from the server
let selectedCards = [];       // the cards you've clicked in your hand
let chosenDiscard = null;     // which way to throw them, when they can be thrown more than one way
let newCardKey = null;        // the card you got on your last move, tagged "new" until your next move
let lastRoundShown = null;    // so each round's results pop up only once
let turnEndsAt = null;        // for the countdown on the current player's seat
let assafEndsAt = null;       // for the countdown while everyone can call Assaf on a Yaniv call
let hideProblemTimer = null;

page.inviteLink.value = `${location.origin}/room/${ROOM_CODE}`;
if (savedName()) {
  connect();
} else {
  askForName('');
}
setInterval(showCountdown, 250);

// --- Talking to the server ---

function connect() {
  const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
  socket = new WebSocket(`${protocol}://${location.host}/room/${ROOM_CODE}/ws`);
  socket.addEventListener('open', () => {
    show(page.connectionLost, false);
    send({name: savedName(), player_id: sessionStorage.getItem(PLAYER_ID_KEY)});
  });
  socket.addEventListener('message', (event) => receive(JSON.parse(event.data)));
  socket.addEventListener('close', () => {
    if (keepReconnecting) {
      show(page.connectionLost, true);
      setTimeout(connect, 2000);
    }
  });
}

function send(message) {
  socket.send(JSON.stringify(message));
}

function receive(message) {
  if (message.type === 'joined') {
    sessionStorage.setItem(PLAYER_ID_KEY, message.player_id);
  } else if (message.type === 'state') {
    if (lastRoundShown === null) {
      // Don't pop up the results of a round that ended before this page was opened.
      lastRoundShown = message.game?.last_round_result?.round_number ?? 0;
    }
    noteNewCard(room?.game, message.game);
    room = message;
    if (!room.game?.your_turn) {
      selectedCards = [];
      chosenDiscard = null;
    }
    render();
  } else if (message.type === 'error' && message.fatal) {
    // Joining failed, or this game was opened somewhere else. Retrying wouldn't help.
    keepReconnecting = false;
    socket.close();
    askForName(message.message);
  } else if (message.type === 'error') {
    showProblem(message.message);
  }
}

// --- Joining ---

function savedName() {
  return localStorage.getItem('yaniv-name') || '';
}

function askForName(problem) {
  page.joinName.value = savedName();
  page.joinProblem.textContent = problem;
  show(page.joinProblem, problem !== '');
  show(page.joinForm, true);
  show(page.lobby, false);
  show(page.table, false);
  page.joinName.focus();
}

page.joinForm.addEventListener('submit', (event) => {
  event.preventDefault();
  localStorage.setItem('yaniv-name', page.joinName.value.trim());
  show(page.joinForm, false);
  keepReconnecting = true;
  connect();
});

page.copyInvite.addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(page.inviteLink.value);
    page.copyInvite.textContent = 'Copied!';
    setTimeout(() => (page.copyInvite.textContent = 'Copy'), 1500);
  } catch {
    page.inviteLink.select();  // the clipboard isn't available, so let them copy it by hand
  }
});

// --- Drawing the page ---

function render() {
  show(page.lobby, room.stage === 'lobby');
  show(page.table, room.stage !== 'lobby');
  if (room.stage === 'lobby') {
    lastRoundShown = 0;  // round numbers start again with the next game
    renderLobby();
  } else {
    renderGame();
  }
}

function renderLobby() {
  page.seatCount.textContent = `${room.seats_taken} of ${MAX_PLAYERS} seats`;
  const people = room.people.map((person) => `
    <li class="list-group-item d-flex justify-content-between align-items-center">
      <span>${escapeHtml(person.name)}${person.name === room.your_name ? ' <span class="text-body-secondary">(you)</span>' : ''}</span>
      ${person.name === room.host_name ? '<span class="badge text-bg-primary">Host</span>' : ''}
    </li>`);
  const computers = room.computers.map((computer, index) => `
    <li class="list-group-item d-flex justify-content-between align-items-center">
      <span>${computer.name} <span class="text-body-secondary">· Level ${computer.level}: ${COMPUTER_LEVEL_NAMES[computer.level]}</span></span>
      ${room.you_are_host ? `<button class="btn btn-sm btn-outline-danger" data-computer-index="${index}">Remove</button>` : ''}
    </li>`);
  page.seatList.innerHTML = [...people, ...computers].join('');
  page.listing.textContent = room.is_public
    ? 'This game is listed under open games, so anyone can join.'
    : 'Only people with the invite link can join.';

  show(page.hostControls, room.you_are_host);
  page.addComputer.disabled = room.seats_taken >= MAX_PLAYERS;
  page.startGame.disabled = room.seats_taken < 2;
  show(page.waitingForHost, !room.you_are_host);
  page.waitingForHost.textContent = `Waiting for ${room.host_name} to start the game…`;
}

function renderGame() {
  const game = room.game;
  page.roundNumber.textContent = game.winner === null ? `Round ${game.round_number}` : 'Game over';
  renderSeats(game);
  renderPileAndDeck(game);
  renderLastMove(game);
  renderHand(game);
  renderTurnPrompt(game);
  renderYanivCall(game);
  renderGameOver(game);
  renderLog();
  renderScoreboard(game);
  showNewRoundResults(game);
  if (game.can_call_assaf) {
    document.title = 'Call Assaf? · Yaniv';
  } else {
    document.title = game.your_turn ? 'Your turn! · Yaniv' : `Yaniv · Game ${ROOM_CODE}`;
  }
}

function renderSeats(game) {
  turnEndsAt = game.turn_seconds_left === null ? null : Date.now() + game.turn_seconds_left * 1000;
  const seats = game.players.map((player) => {
    const details = [`${player.points} points`];
    if (player.is_computer) details.push(`level ${player.level}`);
    if (!player.connected) details.push('<span class="text-warning">away</span>');
    return `
      <div class="seat ${player.is_current_turn ? 'current-turn' : ''}">
        <div class="fw-semibold">${escapeHtml(player.name)}${player.name === room.your_name ? ' (you)' : ''}</div>
        <div class="small opacity-75">${details.join(' · ')}</div>
        <div class="seat-cards">${'<div class="card-back tiny"></div>'.repeat(player.card_count)}</div>
        ${player.is_current_turn && !player.is_computer ? '<div class="turn-timer small"></div>' : ''}
      </div>`;
  });
  const knockedOut = game.eliminated.map((player) => `
      <div class="seat out">
        <div class="fw-semibold">${escapeHtml(player.name)}</div>
        <div class="small opacity-75">out with ${player.points}</div>
      </div>`);
  page.seats.innerHTML = [...seats, ...knockedOut].join('');
  showCountdown();
}

function showCountdown() {
  const timer = page.seats.querySelector('.turn-timer');
  if (timer !== null && turnEndsAt !== null) {
    const secondsLeft = Math.max(0, Math.round((turnEndsAt - Date.now()) / 1000));
    timer.textContent = `⏱ ${secondsLeft}s left`;
  }
  const assafCountdown = page.yanivCallText.querySelector('.assaf-countdown');
  if (assafCountdown !== null && assafEndsAt !== null) {
    assafCountdown.textContent = `${Math.max(0, Math.ceil((assafEndsAt - Date.now()) / 1000))}s`;
  }
}

function renderPileAndDeck(game) {
  const canTakeCard = game.your_turn && currentDiscard() !== null;
  page.pile.innerHTML = game.pile.map((card) => cardHtml(card, canTakeCard ? 'clickable' : '')).join('');
  page.deck.innerHTML = `
    <div class="card-back ${canTakeCard ? 'clickable' : ''}"></div>
    <div class="small mt-1">${game.deck_count} left</div>`;
}

// The newest line of "What's happened", shown on the table too, so you can follow the game
// without looking away from it. It hides while a Yaniv call waits, since that box says the same.
function renderLastMove(game) {
  const latest = room.log.at(-1);
  show(page.lastMove, latest !== undefined && game.yaniv_call === null);
  page.lastMove.innerHTML = latest === undefined ? '' : colourRedCards(escapeHtml(latest));
}

// Your hand is kept sorted, so the card you get on a move could land anywhere in it. It's the
// one card that wasn't in your hand in the snapshot before, so remember it to tag it "new". A
// new round's deal is a whole new hand, so nothing in it is new.
function noteNewCard(before, after) {
  if (!before || !after || before.round_number !== after.round_number) {
    newCardKey = null;
    return;
  }
  const keysBefore = before.hand.map(cardKey);
  const added = after.hand.filter((card) => !keysBefore.includes(cardKey(card)));
  if (added.length > 0) {
    newCardKey = added.length === 1 ? cardKey(added[0]) : null;  // more than one: you missed some turns
  }
}

function renderHand(game) {
  page.hand.innerHTML = game.hand.map((card) => {
    const classes = [];
    if (game.your_turn) classes.push('clickable');
    if (isSelected(card)) classes.push('selected');
    if (cardKey(card) === newCardKey) classes.push('new-card');
    return cardHtml(card, classes.join(' '));
  }).join('');
  if (game.still_playing) {
    page.handValue.textContent = `Your hand: ${game.hand_value}`;
  } else {
    page.handValue.textContent = game.winner === null ? "You're out of this game, but you can watch the rest." : '';
  }
}

function renderTurnPrompt(game) {
  show(page.callYaniv, game.can_call_yaniv);
  page.discardChoices.innerHTML = '';

  if (game.winner !== null || !game.still_playing || game.yaniv_call !== null) {
    page.turnPrompt.textContent = '';
  } else if (!game.your_turn) {
    const current = game.players.find((player) => player.is_current_turn);
    page.turnPrompt.textContent = `Waiting for ${current.name}…`;
  } else if (selectedCards.length === 0) {
    page.turnPrompt.textContent = game.can_call_yaniv
      ? 'Your turn! Pick cards to throw, or call Yaniv.'
      : 'Your turn! Pick the card or cards to throw.';
  } else if (matchingDiscards().length === 0) {
    page.turnPrompt.textContent = "Those cards can't be thrown together.";
  } else if (currentDiscard() === null) {
    page.turnPrompt.textContent = 'Which cards should the next player be able to take?';
    page.discardChoices.innerHTML = matchingDiscards().map((option, index) => `
      <button class="btn btn-light btn-sm" data-choice="${index}">
        ${cardText(option[0])} or ${cardText(option[option.length - 1])}
      </button>`).join('');
  } else {
    page.turnPrompt.textContent = 'Now take a card: one from the pile, or the deck.';
  }
}

// After someone calls Yaniv, everyone else has a few seconds to call Assaf if they have the
// same or less. Only those who can are shown the Assaf button.
function renderYanivCall(game) {
  const call = game.yaniv_call;
  show(page.yanivCall, call !== null);
  show(page.callAssaf, game.can_call_assaf);
  assafEndsAt = call === null ? null : Date.now() + call.seconds_left * 1000;
  if (call === null) {
    page.callAssaf.disabled = false;  // ready for the next Yaniv call
    return;
  }

  const countdown = '<span class="assaf-countdown"></span>';
  if (call.caller === room.your_name) {
    page.yanivCallText.innerHTML =
      `You called Yaniv with ${call.hand_value}!<br>Anyone with ${call.hand_value} or less has ${countdown} to call Assaf.`;
  } else if (game.can_call_assaf) {
    page.yanivCallText.innerHTML =
      `${escapeHtml(call.caller)} called Yaniv with ${call.hand_value}, and you have ${game.hand_value}!<br>${countdown} left to call Assaf.`;
    roundResultsPopup.hide();  // so the last round's results can't cover the button
  } else {
    page.yanivCallText.innerHTML =
      `${escapeHtml(call.caller)} called Yaniv with ${call.hand_value}!<br>Anyone with ${call.hand_value} or less has ${countdown} to call Assaf.`;
  }
  showCountdown();
}

function renderGameOver(game) {
  show(page.gameOver, game.winner !== null);
  if (game.winner === null) return;
  page.winner.textContent = `🏆 ${game.winner} wins the game!`;
  const everyone = [...game.players, ...game.eliminated].sort((first, second) => first.points - second.points);
  page.finalScores.innerHTML = everyone.map((player) => `
    <li class="list-group-item d-flex justify-content-between">
      <span class="ms-2 me-auto">${escapeHtml(player.name)}</span><span>${player.points} points</span>
    </li>`).join('');
  show(page.backToLobby, room.you_are_host);
  page.gameOverWaiting.textContent = room.you_are_host ? '' : `Waiting for ${room.host_name} to set up another game.`;
}

function renderLog() {
  page.log.innerHTML = room.log.map((line) => `<li>${colourRedCards(escapeHtml(line))}</li>`).join('');
  page.log.scrollTop = page.log.scrollHeight;
}

// Like the score sheet at a real table: a row for each round so far, with everyone's score after it.
function renderScoreboard(game) {
  const rounds = game.score_history;
  show(page.scoreboard, rounds.length > 0);
  if (rounds.length === 0) return;
  const names = rounds[0].scores.map((score) => score.name);  // everyone plays the first round, in seat order
  const rows = rounds.map((round, index) => {
    const cells = names.map((name) => {
      const score = round.scores.find((entry) => entry.name === name);
      if (score === undefined) return '<td></td>';  // they were already out
      return `<td>${score.points}${name === round.winner ? ' ★' : ''}${score.is_out ? ' out' : ''}</td>`;
    });
    return `<tr><th scope="row">${index + 1}</th>${cells.join('')}</tr>`;
  });
  page.scoreboardTable.innerHTML = `
    <thead><tr><th scope="col">Round</th>${names.map((name) => `<th scope="col">${escapeHtml(name)}</th>`).join('')}</tr></thead>
    <tbody>${rows.join('')}</tbody>`;
}

function showNewRoundResults(game) {
  const result = game.last_round_result;
  if (result === null || result.round_number === lastRoundShown) return;
  lastRoundShown = result.round_number;

  const caller = result.players.find((player) => player.name === result.caller);
  const winner = result.players.find((player) => player.name === result.winner);
  page.roundResultsTitle.textContent = result.winner === result.caller
    ? `${caller.name} called Yaniv with ${caller.hand_value}!`
    : `Assaf! ${winner.name} had ${winner.hand_value}, ${winner.hand_value < caller.hand_value ? 'beating' : 'matching'} ${caller.name}'s Yaniv of ${caller.hand_value}.`;

  const rows = result.players.map((player) => {
    const notes = [];
    if (player.name === result.winner) notes.push('<span class="badge text-bg-success">won the round</span>');
    if (player.name === result.caller && player.name !== result.winner) {
      notes.push(`<span class="badge text-bg-danger">+${ASSAF_PENALTY} for the Assaf</span>`);
    }
    if (result.winner === result.caller && player.name !== result.caller && player.hand_value <= caller.hand_value) {
      notes.push('<span class="badge text-bg-warning">could have called Assaf</span>');
    }
    if (player.is_out) notes.push('<span class="badge text-bg-dark">out</span>');
    return `
      <tr>
        <td>${escapeHtml(player.name)} ${notes.join(' ')}</td>
        <td><div class="d-flex gap-1">${player.hand.map((card) => cardHtml(card, 'small-card')).join('')}</div></td>
        <td class="text-end">${player.hand_value}</td>
        <td class="text-end text-nowrap">${player.points_before} → <strong>${player.points_after}</strong></td>
      </tr>`;
  });
  page.roundResultsBody.innerHTML = `
    <div class="table-responsive">
      <table class="table align-middle">
        <thead><tr><th>Player</th><th>Hand</th><th class="text-end">Total</th><th class="text-end">Score</th></tr></thead>
        <tbody>${rows.join('')}</tbody>
      </table>
    </div>
    <p class="small text-body-secondary mb-0">Landing exactly on 50 or 100 takes 50 off. Winning 3 rounds in a row takes 5 off.</p>`;
  roundResultsPopup.show();
}

// --- Taking your turn ---
// Click cards in your hand to pick what to throw, then click the card you want from the pile,
// or the deck. Your selection is only sent to the server once the whole move is chosen.

// The legal throws made of exactly the selected cards. Usually there's just one, but three or
// four of a kind, and runs using a Joker, can be thrown in more than one order. The order
// matters because the next player can only take the first or last card of a throw.
function matchingDiscards() {
  const selected = selectedCards.map(cardKey).sort().join();
  return room.game.discard_options.filter((option) => option.map(cardKey).sort().join() === selected);
}

// The throw you're about to make: the only one that fits your cards, or the one you chose.
function currentDiscard() {
  const matches = matchingDiscards();
  return matches.length === 1 ? matches[0] : chosenDiscard;
}

page.hand.addEventListener('click', (event) => {
  const clicked = event.target.closest('.playing-card');
  if (clicked === null || !room.game.your_turn) return;
  const card = room.game.hand.find((held) => cardKey(held) === clicked.dataset.card);
  selectedCards = isSelected(card)
    ? selectedCards.filter((selected) => !sameCard(selected, card))
    : [...selectedCards, card];
  chosenDiscard = null;
  renderGame();
});

page.discardChoices.addEventListener('click', (event) => {
  const button = event.target.closest('button');
  if (button === null) return;
  chosenDiscard = matchingDiscards()[Number(button.dataset.choice)];
  renderGame();
});

page.pile.addEventListener('click', (event) => {
  const clicked = event.target.closest('.playing-card');
  if (clicked !== null) takeCard(room.game.pile.find((card) => cardKey(card) === clicked.dataset.card));
});

page.deck.addEventListener('click', () => takeCard('deck'));

function takeCard(pickup) {
  const discard = currentDiscard();
  if (!room.game.your_turn || discard === null) return;
  send({action: 'play_turn', discard, pickup});
  selectedCards = [];
  chosenDiscard = null;
}

page.callYaniv.addEventListener('click', () => send({action: 'call_yaniv'}));

page.callAssaf.addEventListener('click', () => {
  page.callAssaf.disabled = true;  // once is enough; a second click would only be told it's too late
  send({action: 'call_assaf'});
});

// --- Setting up the game ---

page.addComputer.addEventListener('click', () => send({action: 'add_computer', level: Number(page.computerLevel.value)}));

page.seatList.addEventListener('click', (event) => {
  const button = event.target.closest('[data-computer-index]');
  if (button !== null) send({action: 'remove_computer', index: Number(button.dataset.computerIndex)});
});

page.startGame.addEventListener('click', () => send({action: 'start_game'}));

page.backToLobby.addEventListener('click', () => send({action: 'back_to_lobby'}));

// --- Small helpers ---

function show(element, visible) {
  element.hidden = !visible;
}

function showProblem(message) {
  page.problem.textContent = message;
  show(page.problem, true);
  clearTimeout(hideProblemTimer);
  hideProblemTimer = setTimeout(() => show(page.problem, false), 4000);
}

function cardKey(card) {
  return `${card.rank}-${card.suit}`;
}

function sameCard(first, second) {
  return cardKey(first) === cardKey(second);
}

function isSelected(card) {
  return selectedCards.some((selected) => sameCard(selected, card));
}

function cardText(card) {
  return card.suit === 'Joker' ? '🃏' : `${card.rank}${SUIT_SYMBOLS[card.suit]}`;
}

function cardHtml(card, extraClasses) {
  const colour = card.suit === 'Hearts' || card.suit === 'Diamonds' ? 'red' : 'black';
  const face = card.suit === 'Joker'
    ? '<span class="joker">🃏</span>'
    : `<span class="rank">${card.rank}</span><span class="suit">${SUIT_SYMBOLS[card.suit]}</span>`;
  return `<div class="playing-card ${colour} ${extraClasses}" data-card="${cardKey(card)}">${face}</div>`;
}

// Names are typed in by players, so anything showing them has to go through this first.
function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (character) => `&#${character.charCodeAt(0)};`);
}

// Show hearts and diamonds in red in the log, like on the cards.
function colourRedCards(html) {
  return html.replace(/(\S+[♥♦])/g, '<span class="text-danger">$1</span>');
}
