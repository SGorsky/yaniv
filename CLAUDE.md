# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A terminal implementation of the card game Yaniv: one human player against configurable
computer opponents. Pure Python standard library — no dependencies, no build step, no
test suite, no linter config.

Targets **CPython 3.14** and uses 3.10+ syntax (PEP 604 `X | Y` unions, PEP 585 builtin
generics), so it will not run on 3.9. The project interpreter is `venv` (3.14). 

## Running

```powershell
venv\Scripts\python.exe yaniv.py
```

Game configuration lives in the `__main__` block at the bottom of `yaniv.py` — the
player name and `computer_difficulty` (a list of levels, one entry per computer opponent;
currently `[1, 2, 3, 4, 5]`). Change that line to test different setups; there are no CLI
flags. `Yaniv.__init__` defaults to `[2, 3]` when the list is empty or omitted.

To exercise a specific hand, assign `self.cards` and the incoming `pickup_options`
directly at the top of `Computer.do_turn`; the commented-out
`print(self, '\n', pickup_options)` there is the matching debug line.

## Architecture

Five modules, each a single concern:

- **`card.py`** — `Card` (a frozen, slotted dataclass of suit + rank, so it is hashable
  and usable in the computer's `set`-based deck tracking) and the `Suit` enum. Ranks are a mix of `int` and
  `str` (`'A'`, `'J'`, `'Q'`, `'K'`, and `'X1'`/`'X2'` for the two Jokers), so anything
  comparing or sorting ranks must go through `Card.value()` or `player.RANK_ORDER`.
  `__str__` embeds ANSI color codes for red suits — code that builds strings from cards
  for logging/memory strips them (see `pickup_str` in `Yaniv.player_discard_pickup`).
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

`Yaniv.play()` is an infinite loop dispatching on `self.state` (a `GameState`).
`choose_action` — implemented differently by `Player` and `Computer` — returns the next
state, so the human's menu and the AI's decision plug into the same state machine.
The loop only exits via `sys.exit(0)`, from one of two places: the human confirming `[Q]`
in `Player.choose_action`, or `Yaniv.call_yaniv` finding one player left.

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
| end of `player_discard_pickup` | `observe` the turn that just happened |
| end of `player_discard_pickup` | `print(player)` to show the human their new hand |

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

`pickup_options` is the previous player's discard — for a multi-card discard, only the
first and last card are offered (`self.pickup_options = discard_choice` at the end of
`player_discard_pickup`). Since hands sort ascending, the first is the cheapest card on
offer. When the deck runs out it is refilled from the trash minus the top card, then
reshuffled.

Order inside `player_discard_pickup` matters and is not obvious: the pickup is applied to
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
- `call_yaniv` scans opponents starting from the seat *after* the caller and keeps the
  last one that ties or beats them, so with several qualifying hands the winner is the one
  furthest around the table, not the lowest hand.
- The round winner scores nothing and gets `apply_win_streak()`; everyone else takes their
  hand value via `add_points()`.
- Landing exactly on a multiple of 50 subtracts 50 (`Player.add_points`) — note this tests
  `points % 50 == 0`, so it also fires at 0.
- Three round wins in a row is -5 points and resets the streak (`Player.apply_win_streak`).
- **Over** 100 points eliminates a player (`> 100`, so exactly 100 survives); last player
  standing wins and the process exits.

## Gotchas

- Card faces are non-ASCII (`♥♦♣♠`, and 🤡🃏 for Jokers) and `Card.__str__` embeds ANSI
  color codes. The `__main__` block calls `sys.stdout.reconfigure(encoding='utf-8')`
  because Windows otherwise falls back to cp1252 when stdout is a pipe and raises
  `UnicodeEncodeError`. Any new entry point needs the same line.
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
  `Yaniv.player_discard_pickup` appends every card of the discard to the trash regardless.
  A malformed discard option therefore corrupts the pile instead of raising, which is why
  `get_discard_options` must never name a card twice.
