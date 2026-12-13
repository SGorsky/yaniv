# Yaniv

Yaniv is a draw-and-discard card game, popular in Israel, where the aim is to hold the
lowest-value hand. Its name is said to come from one of two backpackers, Yaniv and Asaf,
who made it up on long train and bus journeys in Asia; a very similar game in Nepal is
called Jhyap.

**Play it online: https://yaniv-5but.onrender.com/**

This project has the game two ways:

- **In the browser** — several people and computer players share a table. One person creates
  a room and sends the invite link, or others join it from the list of open games.
- **In the terminal** — you against a handful of computer opponents.

Both use the same game engine, written in plain Python.

## How to play

### The cards

The game uses one standard deck with both Jokers: 54 cards. Each card is worth points:

| Card | Points |
| --- | --- |
| Joker | 0 |
| Ace | 1 |
| 2 to 10 | their number |
| Jack, Queen, King | 10 |

Every round, each player is dealt five cards. The rest of the deck is placed face down, and
its top card is turned face up to start the discard pile.

### Your turn

On your turn you do two things, in this order:

1. **Throw** cards onto the discard pile. You can throw:
   - a single card (but never a Joker on its own),
   - two or more cards of the same rank, such as two 8s, or
   - three or more cards of the same suit in sequence, such as 4♣ 5♣ 6♣. A Joker can be any
     card in a sequence, and the Ace counts as 1 (ex: A 2 3, but not Q K A).
2. **Take** one card: either the top card of the deck, or a card the previous player just
   threw. If the previous player threw several cards, you can only take the first or the
   last one.

Throwing more cards than you take is how your hand gets smaller and cheaper. If the deck
runs out, the discard pile (except its top) is shuffled to make a new one.

### Calling Yaniv

At the start of your turn, if your cards add up to **7 or less**, you can call **Yaniv**
instead of playing. Everyone shows their hand:

- If every other player has more points than you, you win the round.
- If anyone has the same or fewer points, that's an **Assaf**: they win the round, and you
  are penalized **20 points** on top of your hand.

So calling Yaniv as soon as you're allowed to is a gamble — it can pay to wait for a lower
hand.

### Scoring

At the end of a round, the winner scores nothing and everyone else adds up their hand and
adds it to their score. Low scores are good. Then:

- Landing **exactly on a multiple of 50** (50 or 100) takes 50 points off.
- Winning **three rounds in a row** takes 5 points off.
- Going **over 100** points knocks you out of the game.

The winner of a round goes first in the next one. The game continues until only one
player is left, and they win.

### Playing online

In the browser, an Assaf isn't automatic: after someone calls Yaniv, anyone who can call
Assaf gets a button and five seconds to press it. If nobody presses it in time, a computer
player who can call Assaf does so; otherwise the Yaniv caller wins. You also have 60
seconds to take each turn, after which the game plays a turn for you.

### Other ways people play

Yaniv is passed around more than written down, so groups have their own rules. Common ones
that differ from this version:

- The limit for calling Yaniv is often 5 rather than 7.
- The Assaf penalty is often 30 rather than 20.
- Players are knocked out at 200 rather than 100.
- Hitting a multiple of 50 halves your score instead of taking 50 off.
- After a Yaniv call, everyone else gets one last turn before the hands are shown.

The [Wikipedia article](https://en.wikipedia.org/wiki/Yaniv_(card_game)) lists more.

## Running it

You need Python 3.10 or newer. Run everything from the project folder.

### Web version

```powershell
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe -m app.main
```

Then open http://localhost:8000. To be a second player on the same computer, use a private
window or another browser profile — each tab keeps its own seat.

### Terminal version

This needs no extra packages:

```powershell
venv\Scripts\python.exe -m app.main terminal
```

The player names and the computer opponents' difficulty levels are set in
`run_terminal_game` in `app/main.py`.

Use `-m app.main` rather than `python app\main.py` — running the file directly fails with
`No module named 'app'`.

## Computer opponents

Computers come in five levels:

| Level | Plays like |
| --- | --- |
| 1 | Random moves |
| 2 | Good moves, with no memory of what has been played |
| 3 | Good moves, remembering about 30% of the cards it has seen |
| 4 | Same, remembering about 60% |
| 5 | Same, remembering everything |

The levels with memory use what they've seen to guess what opponents are holding: whether
someone is close to calling Yaniv, and whether calling Yaniv themselves is likely to end in
an Assaf.

## Deploying

The web version runs on [Render](https://render.com) as a web service built from the
`Dockerfile`. Render builds the image on its own servers, so you only need Docker locally to
try the image out first:

```powershell
docker build -t yaniv .
docker run -p 8000:8000 yaniv
```

To set it up, create a **Web Service** in the Render dashboard from this GitHub repository and
choose **Docker** as the language. Render then rebuilds and redeploys whenever a change is
pushed to the branch it deploys from.

Games are kept in the server's memory, so:

- It must run as exactly **one** instance. With two, players in the same game could be sent
  to different instances and never see each other.
- Every restart or deploy ends the games in progress. On Render's free plan the service also
  goes to sleep when nobody has used it for a while, which ends games too, and the next visit
  takes up to a minute to wake it up.

## Project layout

```
app/
  card.py        cards and suits
  player.py      a player's hand, scoring, and the legal discards
  computer.py    the computer players
  yaniv.py       the game engine: deck, turns, rounds, scoring
  utils.py       game states and rule constants
  main.py        starts the web or terminal version
  server.py      the web server (FastAPI)
  game_room.py   one table in the web version
  static/        the browser's JavaScript and CSS
  templates/     the web pages
```

`CLAUDE.md` describes how the code works in much more detail.
