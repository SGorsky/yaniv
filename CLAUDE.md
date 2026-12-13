# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

The card game Yaniv, in two forms that share one engine: a terminal game (one human player
against configurable computer opponents), and a web version where several people and
computers share a table, joined through an invite link or the open-games list. The engine
is pure Python standard library; only the web server has dependencies
(`requirements.txt`: FastAPI, Uvicorn, Jinja2). No build step, no test suite, no linter
config.

Requires Python 3.10 or newer (it uses `X | Y` unions and builtin generics like
`list[Card]`). The project runs on 3.14, in `venv`.

## Running

Everything runs through `app/main.py`, started as a module from the project folder
(`-m app.main`). All the code lives in the `app` package (the engine and web modules, plus
`app/static/` and `app/templates/`) and imports each other as `from app.card import Card`,
which only resolves when the project folder is on the import path — so running the file
directly (`python app\main.py`) from a terminal fails with `No module named 'app'`. PyCharm's
run configurations work either way, because they add the project folder to the path.

Web version, then open http://localhost:8000 (use a private window or a second browser
profile to be a second player; each tab keeps its own seat). It runs Uvicorn with
`reload=True`:

```powershell
venv\Scripts\python.exe -m pip install -r requirements.txt   # once
venv\Scripts\python.exe -m app.main
```

Terminal game (needs no packages):

```powershell
venv\Scripts\python.exe -m app.main terminal
```

It deploys to Render as a web service built from the `Dockerfile`, at
https://yaniv-5but.onrender.com/ (the README's **Deploying** section has the setup). Rooms
live in memory, so it must run as exactly **one** instance, and every restart or deploy ends
the games in progress, as does the free plan putting the service to sleep.

Game configuration for the terminal game lives in `run_terminal_game` in `app/main.py` — the
player names and `computer_difficulty` (a list of levels, one entry per
computer opponent; currently `[1, 2, 3, 4, 5]`). Change that line to test different
setups; there are no other CLI flags. `Yaniv.__init__` takes a list of human names, and defaults
to `[2, 3]` computers only when `computer_difficulty` is omitted — an empty list means no
computers, which is how the web version runs a table of people only.

To exercise a specific hand, assign `self.cards` and the incoming `pickup_options`
directly at the top of `Computer.do_turn`; the commented-out
`print(self, '\n', pickup_options)` there is the matching debug line.

## Architecture

Five engine modules in `app/`, each a single concern (the web layer on top is described under
**Web version** below):

- **`card.py`** — `Card` (a frozen, slotted dataclass of suit + rank, so it is hashable
  and usable in the computer's `set`-based deck tracking) and the `Suit` enum. Ranks are a mix of `int` and
  `str` (`'A'`, `'J'`, `'Q'`, `'K'`, and `'X1'`/`'X2'` for the two Jokers), so anything
  comparing or sorting ranks must go through `Card.value()` or `player.RANK_ORDER`.
  `__str__` embeds ANSI color codes for red suits — code that builds strings from cards
  for logging/memory strips them (see `pickup_str` in `Yaniv.apply_discard_pickup`, and
  `card_text` in `game_room.py`).
- **`utils.py`** — the `GameState` enum, the blocking input helper `get_menu_choice`, and
  the two rule constants `YANIV_TOTAL` (7) and `ASSAF_PENALTY` (20).
- **`player.py`** — `Player` is both the human player and the base class for computers.
  It owns the hand, scoring (`add_points`, `apply_win_streak`), the human's menu
  (`choose_action`, `do_turn`), and crucially `get_discard_options()`, which returns every
  legal discard as a flat list whose entries are either a single `Card` or a `list[Card]`:
  singles (Jokers excluded — a Joker can never be thrown alone), sets of equal rank
  enumerated in several orderings, and same-suit runs with Jokers substituted for gaps.
  `SUIT_ORDER` and `RANK_ORDER` also live here; `pickup_card` keeps the hand sorted by
  them, which several parts of the computer's logic quietly depend on.
- **`computer.py`** — `Computer(Player)` overrides `choose_action` and `do_turn` with AI
  logic, and `reset` / `pickup_card` to maintain card-counting memory.
- **`yaniv.py`** — the `Yaniv` engine: deck, trash pile, turn order, round lifecycle,
  scoring, elimination.

### Game loop

`Yaniv.play()` is a loop dispatching on `self.state` (a `GameState`).
`choose_action` — implemented differently by `Player` and `Computer` — returns the next
state, so the human's menu and the AI's decision plug into the same state machine.
The loop ends when a round leaves one player standing and `Yaniv.end_round` sets
`GameState.GameOver`; the only other way out is the human confirming `[Q]` in
`Player.choose_action`, which calls `sys.exit(0)`. `call_yaniv` works out who won the round
(the caller, or whoever has an Assaf on them) and returns them, after handing everything else
to `end_round(winner)`: the scoring, the eliminations, and the next deal. The split exists so
the web version, where people call Assaf themselves, can end a round with a winner it
already knows.

The web version never calls `play()`: it drives the same steps itself (see **Web
version**), because it cannot block waiting for a person's input.

### Player/Computer polymorphism

The engine drives turns through the shared `Player` interface — `choose_action`,
`do_turn`, `pickup_card` are called the same way for human and computer. Everything a
computer needs beyond that is bolted on with `isinstance(..., Computer)` checks in
`yaniv.py`, because `Player` has no equivalent method to call:

| Site | Purpose |
| --- | --- |
| `__init__` / `new_round` | `initialize_memory` with the current player names |
| `new_round`, after the first card is flipped | `observe` that card — every computer, none has acted yet |
| deck draw, in the log | print "drew from the deck" instead of naming the card |
| end of `apply_discard_pickup` | `observe` the turn that just happened |
| end of `apply_discard_pickup` | `print(player)` to show the human their new hand |

**The `observe` fan-out** is the one worth spelling out. After each turn the engine loops
over `players_list` and calls `observe(discard, pickup, player_name)` on every computer
*except the one that just moved* (`p != player`). Three things follow from that:

- It is a **push**. `observe` exists only on `Computer`, so nothing polls for "a turn
  happened" — the engine has to hand it over, which is why the `isinstance` gate exists.
- The actor is **excluded on purpose**, though nothing breaks if it is not: it has no
  `__memory` entry for itself (`initialize_memory` filters out `self.name`, so the lookup
  returns `None`), and `__mark_seen` is idempotent, so the call would be a no-op. Its own
  cards were already registered by `pickup_card` at deal time and on every draw since.
  `observe` is strictly a spectator's view of somebody else's move.
- Only **public** information is passed. A card drawn blind from the deck is never sent;
  instead the pickup argument is the string `'Deck vs [<what was on offer>]'`, so watchers
  learn what the player *declined*, not what they got. That string is stored in memory as
  text, which is why it strips the ANSI color codes first.

### Turn protocol

`do_turn` returns `(discard_choice, pickup_choice)` where `pickup_choice` is **1-indexed**
into `pickup_options`, and a value *greater than* `len(pickup_options)` means "draw from
the deck". The two implementations reach that convention differently and it is an easy
trap: `Player.do_turn` returns the menu number, already 1-indexed, while
`Computer.do_turn` works 0-indexed throughout and converts once in its `return`
(`pickup_choice + 1`).

`player_discard_pickup` is just `do_turn` followed by `apply_discard_pickup(discard_choice,
pickup_choice)`, which makes the move. The split exists so the web version can make a move
it already has — a person's, sent from their browser — without asking `do_turn` for one.

`pickup_options` is the previous player's discard — for a multi-card discard, only the
first and last card are offered (`self.pickup_options = discard_choice` at the end of
`apply_discard_pickup`). Since hands sort ascending, the first is the cheapest card on
offer. When the deck runs out it is refilled from the trash minus the top card, then
reshuffled.

Order inside `apply_discard_pickup` matters and is not obvious: the pickup is applied to
the hand *first*, then the `observe` fan-out runs, and only then are the discarded cards
moved out of the hand onto the trash. The fan-out sits in that gap because it needs
`self.pickup_options` to still hold the *previous* player's offer — it is overwritten with
this player's discard on the second-to-last line.

### Computer difficulty levels

Documented in `Computer.__init__`: 1 = random; 2 = optimal play with no memory; 3/4/5 =
optimal play plus card counting at 30%/60%/100% recall (`MEMORY_CHANCE_BY_LEVEL`).

`__memory`, `__deck` and `__deck_total` are always *allocated* in `__init__`, but only
levels >= 3 ever *populate* them — below that `__memory` stays `{}` and `__deck` stays an
empty `set()`. Both are refilled every round, in two different methods, and new
memory-dependent state has to be added to whichever applies:

- `reset()` rebuilds `__deck` (all 54 cards) and resets `__deck_total` to
  `FULL_DECK_TOTAL` (340, the point value of a full deck — Jokers are 0).
- `initialize_memory()` rebuilds the per-opponent `__memory` dict and recomputes
  `__next_player`. It takes *all* player names and filters out `self`.

The engine calls both, in that order, from `new_round` (and `initialize_memory` once more
from `Yaniv.__init__`).

**Ingestion has two paths.** `observe()` handles everything *other* players do: it removes
seen cards from `__deck`, decrements `__deck_total`, and records each opponent's discards,
pickups and inferred hand. `pickup_card()` handles what this computer draws itself, via
`__mark_seen`. The split matters because recall applies only to the first — cards the
computer takes into its own hand are always remembered.

Recall governs **card identities only**. How many cards each player holds is public, so
`memory['num_cards']` is updated outside the recall roll and is always exact; a forgetful
computer misjudges *what* opponents hold, never *how many*. A forgotten discard is stored
as `None` rather than dropped, so `__estimated_highest_card` can tell "they threw nothing
single" apart from "they threw something I did not retain."

### How the memory gets used

`probability_hand_at_most` is the core inference: everything seen leaves a pool of unseen
cards, and an opponent's unknown cards are some combination drawn from it, so the answer
is the fraction of those combinations coming in under a target. It counts them with a
subset-sum table rather than `itertools.combinations` — enumeration is 658k hands at five
unknown cards, which is why the old version gave up there and reported zero risk.

Four decisions read the memory. Only the bottom two go through `probability_hand_at_most`
(via `yaniv_threat` / `assaf_risk`); the top two use the counted deck directly:

| Decision | Fires when | Mechanism |
| --- | --- | --- |
| Pickup: pile or blind draw | no Joker on offer and no set-building pickup found (`pickup_choice is None`) | `__expected_deck_value` narrows the 6.3 average as cards are counted |
| Which equal-value discard to throw | two or more options shed the same value (`len(max_index) > 1`) | `__exposure` avoids feeding the next player's known pairs and runs |
| Stop building sets | `yaniv_threat` >= `__SPECULATION_THREAT_LIMIT` — ~14% of turns | `play_safe` skips the pickup search entirely, except for Jokers |
| Call Yaniv or hold | hand is already <= `YANIV_TOTAL` — ~39% of eligible calls declined | `assaf_risk` against the EV break-even |

Two modelling points that are easy to get wrong and were both measured:

- **Opponents are not a uniform draw.** They shed their highest card every turn, so
  sampling their unknown cards uniformly from the unseen pool badly underrates them.
  `__estimated_highest_card` caps the pool using their recent single discards;
  `HIGH_CARD_SLACK` and `DISCARD_LOOKBACK` are tuned against measured Assaf rates, not
  guessed.
- **Threat and Assaf risk are correlated.** "They can call, so call first" is only a
  reason to hurry when they could end the round *without* beating you. Treating total
  threat as urgency cancels the Assaf risk exactly when it matters and silently disables
  the whole check — hence `race = threat - risk` in `choose_action`.

### Scoring rules encoded in the code

- Calling Yaniv needs a hand <= `YANIV_TOTAL` (7). Any opponent whose hand is **less than
  or equal to** the caller's turns it into an Assaf, costing the caller `ASSAF_PENALTY`
  (20) on top of their hand value. Ties go to the opponent, not the caller.
- `call_yaniv` scans opponents starting from the seat *after* the caller, and each one
  whose hand ties or beats the best hand *so far* (not the caller's) becomes the winner. So
  with several qualifying hands the lowest one wins, and a tie for lowest goes to whoever
  sits furthest around the table from the caller. That scan is the terminal game's rule;
  online, people call Assaf themselves (see **Calling Assaf** under **Web version**).
- The round winner scores nothing and gets `apply_win_streak()`; everyone else takes their
  hand value via `add_points()`.
- Landing exactly on a multiple of 50 subtracts 50 (`Player.add_points`) — note this tests
  `points % 50 == 0`, so it also fires at 0.
- Three round wins in a row is -5 points and resets the streak (`Player.apply_win_streak`).
- **Over** 100 points eliminates a player (`> 100`, so exactly 100 survives); last player
  standing wins and `state` becomes `GameState.GameOver`.

## Web version

- **`server.py`** — the FastAPI app: the pages (Jinja templates in `templates/`), `POST
  /rooms` to create a room, `GET /open-games` (the home page's list, re-fetched every 5s),
  and the WebSocket at `/room/{code}/ws`. It owns the in-memory `rooms` dict, drops
  rooms nobody has been connected to for 10 minutes, and deletes old game logs.
- **`game_room.py`** — `GameRoom`: the people (`Person`) and computer levels at one table,
  the `Yaniv` engine once the game starts, the log, and the turn timer.
- **`static/room.js`** — redraws the room page from each snapshot the server sends; it
  keeps no game state of its own beyond the cards the player is in the middle of picking,
  and which card in their hand is new (found by comparing each snapshot's hand with the
  one before, so the server doesn't track it).
  `static/home.js` and `static/style.css` are the rest of the front end, with Bootstrap 5
  from the jsDelivr CDN.

**How a room drives the engine.** A person's move arrives as a request; `GameRoom` checks it
and makes it with `Yaniv.apply_discard_pickup`, or for a Yaniv call, waits to see if anyone
calls Assaf and then ends the round with `Yaniv.end_round`. Every turn that needs
no person is played by `play_automatic_turn`, scheduled with `loop.call_later`: a computer
after `COMPUTER_TURN_SECONDS`, a person after `TURN_TIME_LIMIT_SECONDS` (60), or after
`DISCONNECTED_TURN_SECONDS` once their connection drops. For a person, a throwaway level-2
`Computer` given a copy of their hand chooses the move — level 2 because a stand-in has no
card-counting memory of the game. `schedule_automatic_turn` runs after *every* change and
replaces the previous timer, so the current person's clock restarts whenever anything
happens, including someone connecting or disconnecting.

**Calling Assaf.** Online, an Assaf isn't automatic. `wait_for_assaf` holds a Yaniv call open
for `ASSAF_SECONDS` (5), with no turns in between. Anyone else still in the round whose hand
is the same or less (`can_call_assaf`) gets an Assaf button, and the first to press it wins
the round, lowest hand or not. If nobody does, `assaf_time_up` has the computer with the
lowest qualifying hand call it, and failing that the caller wins, even if a person could have
called Assaf. The deadline is set once, when Yaniv is called, so unlike the turn timer it is
not restarted by people connecting or leaving. Stand-ins never call Assaf for an away person.

**Nothing in `GameRoom` awaits.** It only puts messages in each `Person.outbox` (an
`asyncio.Queue`), and a sender task per connection in `server.py` passes them on. So every
room method runs start to finish with nothing interleaved, and needs no locks — keep it
that way rather than adding `await`s to the room.

**Game logs.** The engine prints every move, as it was written for a terminal. Online,
`GameRoom` sends that printing to one file per game in `game_logs/` (in the project folder;
git and Docker ignore it), named like `2026-12-10_12-15-30_ABCD.log` for when the game started
and the room code. Each engine call that prints is wrapped in `printing_to_game_log`, which
swaps `sys.stdout` for the file. That is safe only because of the rule above: nothing else can
run, or print, in the meantime. A new engine call that prints needs the same wrapping, or its
output lands in the server's console. Every minute, `server.py` deletes the logs that haven't
changed in `DAYS_TO_KEEP_GAME_LOGS` (3) days; a log stops changing once its game is over, so
that's three days after the game. On Render the files are on the instance's own disk, which a
deploy or restart wipes.

**What a browser is sent.** After every change, each person gets a full snapshot from
`view_for`: everything public plus their own hand and, on their turn, their legal discard
options. Other players' hands only ever appear in `last_round_result`, once the round is
over. Moves come back as card lists, and `find_discard_option` hands the engine its *own*
option object, never one rebuilt from the request (see the `discard_card` gotcha).

**Seats and reconnecting.** Joining sends `{name, player_id}`. The server issues the
`player_id`, and the browser keeps it in `sessionStorage`, so a refresh returns to the same
seat and each tab can be a different player. Someone who loses their tab mid-game can take
their seat back by joining with the same name, but only while that seat is disconnected. In
the lobby, a closed connection gives the seat up; during a game the seat is kept. The host
is simply the earliest-joined person still connected.

## Gotchas

- Card faces are non-ASCII (`♥♦♣♠`, and 🤡🃏 for Jokers) and `Card.__str__` embeds ANSI
  color codes. `app/main.py` calls `sys.stdout.reconfigure(encoding='utf-8')`
  because Windows otherwise falls back to cp1252 when stdout is a pipe and raises
  `UnicodeEncodeError`. Any new entry point that lets the engine print to the console needs
  the same line. `server.py` doesn't: its games print to log files opened as UTF-8 (see
  **Game logs**).
- Player names must be unique within a game: computer memory is keyed by name, and the
  web layer finds each person's engine `Player` by name. `GameRoom.add_person` refuses
  duplicates (case-insensitively) and names starting with "Computer", which the engine
  gives its computers.
- Level 2 must stay behaviourally identical to the pre-memory AI — it is the control that
  every strength measurement is taken against. Two different mechanisms keep it that way,
  and it is worth knowing which one you are relying on: `yaniv_threat` and
  `__expected_deck_value` check `self.__level < 3` and return no-memory defaults (0.0 and
  the 6.3 average), while `pickup_card` → `__mark_seen` has **no** level check at all and
  is inert only because `__deck` is an empty set below level 3. Either way a missing gate
  will not crash — it will quietly invalidate the baseline.
- Strength differences between levels are small next to per-game variance. A few hundred
  games proves nothing; the harnesses used here run 1200+ per matchup and alternate seats,
  and a win share still carries roughly +/-3 points at that sample size.
- `Player.get_discard_options` fills run gaps by popping from a `jokers_left` list, reset
  to the full set for each starting card. Anything that reworks it has to keep consuming
  the actual Joker cards — a count alone cannot tell you *which* Joker is still spare.
- `Player.discard_card` silently returns when the card is not in hand, but
  `Yaniv.apply_discard_pickup` appends every card of the discard to the trash regardless.
  A malformed discard option therefore corrupts the pile instead of raising, which is why
  `get_discard_options` must never name a card twice. A single card must be passed as a
  `Card`, not a one-item list, or the next player is offered that card twice.
- An eliminated player keeps their last hand in `cards` (only `players_list` is reset each
  round), so code showing hands has to check `player in players_list` first — as
  `game_view_for` does with `still_playing`.
