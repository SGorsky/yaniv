"""One online game of Yaniv: the people and computers at the table, and the engine running it.

The engine in yaniv.py was written for one person at a terminal, so it asks each player for
a move and waits for the answer. Online, moves arrive whenever people send them, so a
GameRoom works the other way round: it applies each move as it arrives, and plays the turns
that need no person - the computers', and those of anyone who has run out of time or lost
their connection.

Assaf works differently online too. In the terminal game it happens by itself whenever someone
has the same or less than the Yaniv caller. Here, a Yaniv call gives everyone else
ASSAF_SECONDS to call Assaf themselves: the first to call it wins the round, and computers only
call it once that time is up.

Nothing in here waits on the network. A room only puts messages in each person's outbox and
server.py sends them on, so every method runs from start to finish with nothing else
happening in between.
"""

import asyncio
import re
import secrets
import time
from contextlib import contextmanager, redirect_stdout, suppress
from dataclasses import dataclass
from pathlib import Path

from app.card import Card, Suit
from app.computer import Computer
from app.player import Player
from app.utils import ASSAF_PENALTY, YANIV_TOTAL, GameState
from app.yaniv import Yaniv

MAX_PLAYERS = 6
MAX_NAME_LENGTH = 20
LOG_LENGTH = 50

TURN_TIME_LIMIT_SECONDS = 60
DISCONNECTED_TURN_SECONDS = 10      # how long to wait for someone whose connection has dropped
COMPUTER_TURN_SECONDS = 1.5         # a pause before each computer move, so people can follow along
ROUND_RESULTS_SECONDS = 8           # extra time on a round's first turn, to look over the last round
ASSAF_SECONDS = 5                   # after a Yaniv call, how long everyone else has to call Assaf on it
ABANDONED_ROOM_SECONDS = 10 * 60    # forget a room once nobody has been connected for this long

# The engine prints every move, as it was written for a terminal. Online, that printing goes to a
# file for each game in this folder, which sits in the project folder, next to the app folder.
GAME_LOGS_FOLDER = Path(__file__).parent.parent / 'game_logs'
DAYS_TO_KEEP_GAME_LOGS = 3          # delete a game's log once the game has been over this long

# When a person runs out of time, a computer of this level plays the turn for them. Level 2
# plays well without counting cards, which needs a memory of the game that a stand-in lacks.
STAND_IN_LEVEL = 2

COMPUTER_LEVEL_NAMES = {
    1: 'Random',
    2: 'Basic strategy',
    3: 'Counts cards (30%)',
    4: 'Counts cards (60%)',
    5: 'Counts every card',
}


class RoomError(Exception):
    """A request the rules don't allow. Its message is shown to the person who made it."""


@dataclass
class Person:
    """Someone playing in a browser. Their seat stays theirs while their connection is down."""
    player_id: str                          # a secret that lets the same browser tab back into this seat
    name: str
    outbox: asyncio.Queue | None = None     # messages waiting to go to their browser; None while disconnected

    @property
    def is_connected(self) -> bool:
        return self.outbox is not None

    def send(self, message: dict) -> None:
        if self.outbox is not None:
            self.outbox.put_nowait(message)


class GameRoom:
    def __init__(self, code: str, is_public: bool):
        self.code = code
        self.is_public = is_public                  # listed under open games on the home page
        self.people: list[Person] = []              # in the order they joined, which is their seat order
        self.computer_levels: list[int] = []        # the computers sit after the people
        self.game: Yaniv | None = None              # None while the room is a lobby
        self.round_number = 0
        self.last_round_result: dict | None = None
        self.score_history: list[dict] = []         # each round's winner and everyone's score after it
        self.round_just_ended = False
        self.log: list[str] = []                    # the "What's happened" list everyone sees
        self.game_log_path: Path | None = None      # the current game's log file; see printing_to_game_log
        self.automatic_turn: asyncio.TimerHandle | None = None  # what happens if nobody acts in time
        self.turn_deadline: float | None = None     # when the current person's time runs out
        self.yaniv_caller: Player | None = None     # set while everyone else can call Assaf on their Yaniv
        self.assaf_deadline: float | None = None    # when the chance to call Assaf runs out
        self.nobody_connected_since: float | None = time.monotonic()

    # --- Where things stand ---

    @property
    def stage(self) -> str:
        if self.game is None:
            return 'lobby'
        if self.game.state == GameState.GameOver:
            return 'game_over'
        return 'playing'

    def host(self) -> Person | None:
        """Whoever runs the room: the earliest to join of the people still connected."""
        return next((person for person in self.people if person.is_connected), None)

    def anyone_connected(self) -> bool:
        return self.host() is not None

    def seats_taken(self) -> int:
        return len(self.people) + len(self.computer_levels)

    def is_listed(self) -> bool:
        """Whether this room shows up under open games on the home page."""
        return self.is_public and self.stage == 'lobby' and self.anyone_connected() and self.seats_taken() < MAX_PLAYERS

    def is_abandoned(self) -> bool:
        return (self.nobody_connected_since is not None
                and time.monotonic() - self.nobody_connected_since > ABANDONED_ROOM_SECONDS)

    def current_player(self) -> Player:
        return self.game.players_list[self.game.cur_turn]

    def person_named(self, name: str) -> Person:
        return next(person for person in self.people if person.name == name)

    def player_named(self, name: str) -> Player:
        """The engine's player with this name, whether still in the game or knocked out of it."""
        return next(player for player in self.game.players_list + self.game.eliminated_players if player.name == name)

    # --- Joining and leaving ---

    def join(self, outbox: asyncio.Queue, request: object) -> Person:
        """Seat a new connection, given its first message: {'name': ..., 'player_id': ...}.

        Someone coming back gets their own seat again, found by the player_id their browser
        tab kept, or by their name if they lost the tab during a game. Anyone else gets a new
        seat, as long as the game hasn't started.
        """
        if not isinstance(request, dict):
            raise RoomError('Please enter your name.')
        name = clean_name(request.get('name'))
        person = self.person_with_id(request.get('player_id')) or self.empty_seat_named(name) or self.add_person(name)

        # If they are still connected somewhere else, most likely another browser tab, the
        # newest connection wins.
        person.send({'type': 'error', 'message': 'You opened this game somewhere else.', 'fatal': True})
        person.outbox = outbox
        person.send({'type': 'joined', 'player_id': person.player_id})
        self.nobody_connected_since = None
        self.after_change()
        return person

    def person_with_id(self, player_id: object) -> Person | None:
        return next((person for person in self.people if person.player_id == player_id), None)

    def empty_seat_named(self, name: str) -> Person | None:
        if self.stage == 'lobby':
            return None
        return next((person for person in self.people
                     if person.name.lower() == name.lower() and not person.is_connected), None)

    def add_person(self, name: str) -> Person:
        if self.stage != 'lobby':
            raise RoomError('This game has already started. To get your seat back, join with the name you played under.')
        if self.seats_taken() >= MAX_PLAYERS:
            raise RoomError('This game is full.')
        if name.lower().startswith('computer'):
            raise RoomError('Names starting with "Computer" are kept for the computer players.')
        if any(person.name.lower() == name.lower() for person in self.people):
            raise RoomError(f'Someone here is already called {name}. Please pick another name.')
        person = Person(player_id=secrets.token_urlsafe(16), name=name)
        self.people.append(person)
        return person

    def leave(self, person: Person, outbox: asyncio.Queue) -> None:
        """A connection closed. In the lobby that person leaves; in a game their seat waits for them."""
        if person.outbox is not outbox:
            return  # an old connection of someone who has already reconnected
        person.outbox = None
        if self.stage == 'lobby':
            self.people.remove(person)
        if not self.anyone_connected():
            self.nobody_connected_since = time.monotonic()
        self.after_change()

    # --- Requests from browsers ---

    def handle_request(self, person: Person, request: object) -> None:
        """Do what a person's browser asked for, or tell them why it can't be done."""
        try:
            self.carry_out(person, request)
        except RoomError as problem:
            person.send({'type': 'error', 'message': str(problem)})
        else:
            self.after_change()

    def carry_out(self, person: Person, request: object) -> None:
        if not isinstance(request, dict):
            raise RoomError('Sorry, that request was not understood.')
        match request.get('action'):
            case 'add_computer':
                self.add_computer(person, request.get('level'))
            case 'remove_computer':
                self.remove_computer(person, request.get('index'))
            case 'start_game':
                self.start_game(person)
            case 'play_turn':
                self.play_turn(person, request.get('discard'), request.get('pickup'))
            case 'call_yaniv':
                self.call_yaniv(person)
            case 'call_assaf':
                self.call_assaf(person)
            case 'back_to_lobby':
                self.back_to_lobby(person)
            case _:
                raise RoomError('Sorry, that request was not understood.')

    def after_change(self) -> None:
        """Re-time the automatic turn, and send everyone the room as it is now."""
        self.schedule_automatic_turn()
        for person in self.people:
            person.send(self.view_for(person))

    # --- Setting up the table ---

    def require_host(self, person: Person) -> None:
        if person is not self.host():
            raise RoomError('Only the host can do that.')

    def require_host_in_lobby(self, person: Person) -> None:
        self.require_host(person)
        if self.stage != 'lobby':
            raise RoomError('The game has already started.')

    def add_computer(self, person: Person, level: object) -> None:
        self.require_host_in_lobby(person)
        if not isinstance(level, int) or level not in COMPUTER_LEVEL_NAMES:
            raise RoomError('Pick a computer level from 1 to 5.')
        if self.seats_taken() >= MAX_PLAYERS:
            raise RoomError('The table is full.')
        self.computer_levels.append(level)

    def remove_computer(self, person: Person, index: object) -> None:
        self.require_host_in_lobby(person)
        if not isinstance(index, int) or not 0 <= index < len(self.computer_levels):
            raise RoomError('That computer has already left.')
        del self.computer_levels[index]

    def start_game(self, person: Person) -> None:
        self.require_host_in_lobby(person)
        if self.seats_taken() < 2:
            raise RoomError('You need at least one opponent: invite someone or add a computer.')
        GAME_LOGS_FOLDER.mkdir(exist_ok=True)
        self.game_log_path = GAME_LOGS_FOLDER / f'{time.strftime("%Y-%m-%d_%H-%M-%S")}_{self.code}.log'
        with self.printing_to_game_log():
            self.game = Yaniv([human.name for human in self.people], self.computer_levels)
        self.round_number = 1
        self.last_round_result = None
        self.score_history = []
        self.round_just_ended = False
        self.log = [f'Round 1: {self.current_player().name} goes first.']

    def back_to_lobby(self, person: Person) -> None:
        self.require_host(person)
        if self.stage != 'game_over':
            raise RoomError('The game is still going.')
        self.game = None
        self.people = [human for human in self.people if human.is_connected]  # free the seats of anyone who left
        self.log = []

    # --- Turns ---

    def require_turn(self, person: Person) -> Player:
        """The person's player in the engine, as long as it is their turn."""
        if self.yaniv_caller is not None:
            raise RoomError('Wait to see if anyone calls Assaf.')
        if self.stage != 'playing' or self.current_player().name != person.name:
            raise RoomError("It's not your turn.")
        return self.current_player()

    def play_turn(self, person: Person, discard: object, pickup: object) -> None:
        player = self.require_turn(person)
        discard_option = self.find_discard_option(player, cards_from_json(discard))
        pickup_choice = self.pickup_choice_from_json(pickup)
        self.apply_turn(player, discard_option, pickup_choice)

    def call_yaniv(self, person: Person) -> None:
        player = self.require_turn(person)
        if player.calc_hand_value() > YANIV_TOTAL:
            raise RoomError(f'You can only call Yaniv with {YANIV_TOTAL} or less in your hand.')
        self.wait_for_assaf(player)

    def call_assaf(self, person: Person) -> None:
        if self.yaniv_caller is None:
            raise RoomError("It's too late to call Assaf.")
        player = self.player_named(person.name)
        if not self.can_call_assaf(player):
            raise RoomError(f'You need {self.yaniv_caller.calc_hand_value()} or less to call Assaf.')
        self.end_round(player)

    @staticmethod
    def find_discard_option(player: Player, cards: list[Card]) -> Card | list[Card]:
        """The engine's own discard option for throwing these cards in this order, if it is a legal throw."""
        for option in player.get_discard_options():
            if as_card_list(option) == cards:
                return option
        raise RoomError("Those cards can't be thrown together.")

    def pickup_choice_from_json(self, pickup: object) -> int:
        """Turn 'deck', or a card on the pile, into the engine's pickup number (see Yaniv.apply_discard_pickup)."""
        pile = self.game.pickup_options
        if pickup == 'deck':
            return len(pile) + 1
        card = card_from_json(pickup)
        if card not in pile:
            raise RoomError("That card isn't on top of the pile.")
        return pile.index(card) + 1

    def apply_turn(self, player: Player, discard_option: Card | list[Card], pickup_choice: int) -> None:
        """Make the move in the engine, and log it without giving away a card drawn from the deck."""
        pile = self.game.pickup_options
        thrown = ' '.join(card_text(card) for card in as_card_list(discard_option))
        if pickup_choice > len(pile):
            taken = 'drew from the deck'
        else:
            taken = f'took {card_text(pile[pickup_choice - 1])} from the pile'

        with self.printing_to_game_log():
            self.game.apply_discard_pickup(discard_option, pickup_choice)

        self.add_to_log(f'{player.name} threw {thrown} and {taken}.')
        self.round_just_ended = False

    def add_to_log(self, message: str) -> None:
        self.log.append(message)
        del self.log[:-LOG_LENGTH]

    @contextmanager
    def printing_to_game_log(self):
        """Send what the engine prints to this game's log file, instead of the server's console.

        This swaps sys.stdout for the whole server, which is safe only because a room never
        waits on anything: nothing else can run, or print, until the block is done.
        """
        with open(self.game_log_path, 'a', encoding='utf-8') as game_log, redirect_stdout(game_log):
            yield

    # --- Yaniv and Assaf ---

    def wait_for_assaf(self, caller: Player) -> None:
        """Announce this player's Yaniv call, and give everyone else ASSAF_SECONDS to call Assaf on it."""
        self.yaniv_caller = caller
        self.assaf_deadline = time.monotonic() + ASSAF_SECONDS
        self.add_to_log(f'{caller.name} called Yaniv with {caller.calc_hand_value()}!')

    def can_call_assaf(self, player: Player) -> bool:
        """Whether this player can call Assaf now: someone else's Yaniv call is waiting, and this
        player is still in the round with the same or less in their hand."""
        return (self.yaniv_caller is not None
                and player is not self.yaniv_caller
                and player in self.game.players_list
                and player.calc_hand_value() <= self.yaniv_caller.calc_hand_value())

    def assaf_time_up(self) -> None:
        """Nobody called Assaf in time, so a computer that can calls it now, or else the caller wins the round."""
        computers_who_can = [player for player in self.game.players_list
                             if isinstance(player, Computer) and self.can_call_assaf(player)]
        if computers_who_can:
            winner = min(computers_who_can, key=lambda computer: computer.calc_hand_value())
        else:
            winner = self.yaniv_caller
        self.end_round(winner)
        self.after_change()

    def end_round(self, winner: Player) -> None:
        """End the round with this winner: the Yaniv caller, or whoever called Assaf on them.
        Keep a record of how it ended for everyone to see."""
        caller = self.yaniv_caller
        players_this_round = list(self.game.players_list)
        hands = {player.name: list(player.cards) for player in players_this_round}
        points_before = {player.name: player.points for player in players_this_round}

        with self.printing_to_game_log():
            self.game.end_round(winner)
        self.yaniv_caller = None
        self.assaf_deadline = None

        self.last_round_result = {
            'round_number': self.round_number,
            'caller': caller.name,
            'winner': winner.name,
            'players': [{
                'name': player.name,
                'hand': [card_to_json(card) for card in hands[player.name]],
                'hand_value': hand_value(hands[player.name]),
                'points_before': points_before[player.name],
                'points_after': player.points,
                'is_out': player in self.game.eliminated_players,
            } for player in players_this_round],
        }
        self.score_history.append({
            'winner': winner.name,
            'scores': [{'name': player.name, 'points': player.points, 'is_out': player in self.game.eliminated_players}
                       for player in players_this_round],
        })
        self.round_number += 1
        self.round_just_ended = True

        if winner is caller:
            self.add_to_log(f'Nobody called Assaf, so {caller.name} wins the round.')
        else:
            self.add_to_log(f'Assaf! {winner.name} had {hand_value(hands[winner.name])}, '
                            f'so {caller.name} takes {ASSAF_PENALTY} extra points.')
        for player in players_this_round:
            if player in self.game.eliminated_players:
                self.add_to_log(f'{player.name} is out with {player.points} points.')
        if self.stage == 'game_over':
            self.add_to_log(f'{self.game.players_list[0].name} wins the game!')
        else:
            self.add_to_log(f'Round {self.round_number}: {self.current_player().name} goes first.')

    # --- Turns that play themselves ---

    def schedule_automatic_turn(self) -> None:
        """Make sure the current turn gets played, even if nobody plays it, and that a Yaniv call
        gets settled once the time to call Assaf on it is up.

        Computers move after a short pause, so people can follow along. A person gets
        TURN_TIME_LIMIT_SECONDS, or only a few seconds once their connection drops, before a
        computer plays the turn for them. This runs after every change and replaces whatever
        was scheduled before, so the current person's clock starts again then too. The time
        to call Assaf is the exception: it ends when it was set to, whatever happens meanwhile.
        """
        if self.automatic_turn is not None:
            self.automatic_turn.cancel()
        self.automatic_turn = None
        self.turn_deadline = None

        if self.stage != 'playing' or not self.anyone_connected():
            return  # no turn to play, or nobody left to watch it

        if self.yaniv_caller is not None:
            wait = max(0.0, self.assaf_deadline - time.monotonic())
            self.automatic_turn = asyncio.get_running_loop().call_later(wait, self.assaf_time_up)
            return

        player = self.current_player()
        if isinstance(player, Computer):
            wait = COMPUTER_TURN_SECONDS
        elif self.person_named(player.name).is_connected:
            wait = TURN_TIME_LIMIT_SECONDS
        else:
            wait = DISCONNECTED_TURN_SECONDS
        if self.round_just_ended:
            wait += ROUND_RESULTS_SECONDS

        if not isinstance(player, Computer):
            self.turn_deadline = time.monotonic() + wait
        self.automatic_turn = asyncio.get_running_loop().call_later(wait, self.play_automatic_turn)

    def play_automatic_turn(self) -> None:
        """Play the current turn with the computer logic: a computer's own, or a stand-in's for a person."""
        player = self.current_player()
        if isinstance(player, Computer):
            decider = player
        else:
            decider = Computer(player.name, STAND_IN_LEVEL)
            decider.cards = list(player.cards)
            reason = 'ran out of time' if self.person_named(player.name).is_connected else 'is away'
            self.add_to_log(f'{player.name} {reason}, so a computer played their turn.')

        if decider.choose_action(self.game.pickup_options) == GameState.CallYaniv:
            self.wait_for_assaf(player)
        else:
            with self.printing_to_game_log():
                discard_option, pickup_choice = decider.do_turn(self.game.pickup_options)
            self.apply_turn(player, discard_option, pickup_choice)
        self.after_change()

    # --- What each browser is sent ---

    def view_for(self, person: Person) -> dict:
        """Everything this person's browser needs to draw the room: what's public, plus their own cards."""
        host = self.host()
        return {
            'type': 'state',
            'stage': self.stage,
            'your_name': person.name,
            'host_name': host.name if host else None,
            'you_are_host': person is host,
            'is_public': self.is_public,
            'people': [{'name': human.name, 'connected': human.is_connected} for human in self.people],
            'computers': [{'name': computer_name(index), 'level': level}
                          for index, level in enumerate(self.computer_levels)],
            'seats_taken': self.seats_taken(),
            'log': list(self.log),  # a copy, since this waits in the outbox while the log keeps growing
            'game': None if self.game is None else self.game_view_for(person),
        }

    def game_view_for(self, person: Person) -> dict:
        game = self.game
        you = self.player_named(person.name)
        still_playing = you in game.players_list
        your_turn = self.stage == 'playing' and self.yaniv_caller is None and self.current_player() is you
        seconds_left = None if self.turn_deadline is None else max(0, round(self.turn_deadline - time.monotonic()))
        return {
            'players': [self.public_view_of(player) for player in game.players_list],
            'eliminated': [{'name': player.name, 'points': player.points} for player in game.eliminated_players],
            'pile': [card_to_json(card) for card in game.pickup_options],
            'deck_count': len(game.deck),
            'still_playing': still_playing,
            'hand': [card_to_json(card) for card in you.cards] if still_playing else [],
            'hand_value': you.calc_hand_value() if still_playing else 0,
            'your_turn': your_turn,
            'can_call_yaniv': your_turn and you.calc_hand_value() <= YANIV_TOTAL,
            'can_call_assaf': self.can_call_assaf(you),
            'yaniv_call': None if self.yaniv_caller is None else {
                'caller': self.yaniv_caller.name,
                'hand_value': self.yaniv_caller.calc_hand_value(),
                'seconds_left': max(0.0, self.assaf_deadline - time.monotonic()),
            },
            'discard_options': [[card_to_json(card) for card in as_card_list(option)]
                                for option in you.get_discard_options()] if your_turn else [],
            'turn_seconds_left': seconds_left,
            'round_number': self.round_number,
            'last_round_result': self.last_round_result,
            'score_history': list(self.score_history),  # a copy, since this waits in the outbox while rounds go on
            'winner': game.players_list[0].name if self.stage == 'game_over' else None,
        }

    def public_view_of(self, player: Player) -> dict:
        is_computer = isinstance(player, Computer)
        return {
            'name': player.name,
            'is_computer': is_computer,
            'level': self.computer_level(player.name) if is_computer else None,
            'connected': is_computer or self.person_named(player.name).is_connected,
            'card_count': len(player.cards),
            'points': player.points,
            'is_current_turn': self.stage == 'playing' and player is self.current_player(),
        }

    def computer_level(self, name: str) -> int | None:
        for index, level in enumerate(self.computer_levels):
            if computer_name(index) == name:
                return level
        return None


def delete_old_game_logs() -> None:
    """Delete the logs of games that have been over for DAYS_TO_KEEP_GAME_LOGS days. A log stops
    changing once its game is over or abandoned, so the last time it changed is when that was."""
    oldest_to_keep = time.time() - DAYS_TO_KEEP_GAME_LOGS * 24 * 60 * 60
    for game_log in GAME_LOGS_FOLDER.glob('*.log'):
        with suppress(OSError):  # it may be open in another program; it can go next time
            if game_log.stat().st_mtime < oldest_to_keep:
                game_log.unlink()


def clean_name(name: object) -> str:
    """Tidy a typed-in name: no line breaks or runs of spaces, and not too long."""
    if not isinstance(name, str) or not name.strip():
        raise RoomError('Please enter your name.')
    return ' '.join(name.split())[:MAX_NAME_LENGTH]


def computer_name(index: int) -> str:
    """The name the engine gives each computer: Computer 1, Computer 2, ... in the order they were added."""
    return f'Computer {index + 1}'


def as_card_list(discard_option: Card | list[Card]) -> list[Card]:
    """The engine gives a one-card discard as a Card and the others as lists. This always gives a list."""
    return discard_option if isinstance(discard_option, list) else [discard_option]


def hand_value(cards: list[Card]) -> int:
    return sum(card.value() for card in cards)


def card_text(card: Card) -> str:
    """The card as plain text, like 7♥: the engine's own text without its terminal colour codes."""
    return re.sub(r'\033\[\d+m', '', str(card))


def card_to_json(card: Card) -> dict:
    return {'rank': card.rank, 'suit': card.suit.name}


def card_from_json(card: object) -> Card:
    try:
        return Card(Suit[card['suit']], card['rank'])
    except (KeyError, TypeError):
        raise RoomError('That is not a card.') from None


def cards_from_json(cards: object) -> list[Card]:
    if not isinstance(cards, list):
        raise RoomError('Pick the cards to throw first.')
    return [card_from_json(card) for card in cards]
