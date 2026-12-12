import random
import time

from app.card import Card, Suit
from app.computer import Computer
from app.player import Player
from app.utils import ASSAF_PENALTY, GameState


class Yaniv:
    deck: list[Card]
    trash: list[Card]
    pickup_options: list[Card]
    players_list: list[Player]
    eliminated_players: list[Player]
    cur_turn: int
    state: GameState


    def __init__(self, player_names: list[str], computer_difficulty: list[int] | None = None):
        if computer_difficulty is None:
            computer_difficulty = [2, 3]

        self.deck = []
        self.trash = []
        self.players_list = []
        self.eliminated_players = []

        for name in player_names:
            self.players_list.append(Player(name))
        for i, level in enumerate(computer_difficulty):
            self.players_list.append(Computer(f'Computer {i + 1}', level))

        # random.shuffle(self.players_list)
        for p in self.players_list:
            if isinstance(p, Computer):
                p.initialize_memory([player.name for player in self.players_list])

        self.new_round()
        self.state = GameState.ChooseAction


    def new_round(self, starting_turn: int = 0):
        self.deck.clear()
        self.trash.clear()
        rank_list = ['A', 2, 3, 4, 5, 6, 7, 8, 9, 10, 'J', 'Q', 'K']
        for rank in rank_list:
            for suit in [Suit.Diamonds, Suit.Hearts, Suit.Clubs, Suit.Spades]:
                self.deck.append(Card(suit, rank))

        self.deck.append(Card(Suit.Joker, 'X1'))
        self.deck.append(Card(Suit.Joker, 'X2'))
        random.shuffle(self.deck)

        for p in self.players_list:
            p.reset()
            if isinstance(p, Computer):
                p.initialize_memory([player.name for player in self.players_list])

        for i in range(5):
            for p in self.players_list:
                p.pickup_card(self.deck.pop())

        self.trash.append(self.deck.pop())
        self.pickup_options = [self.trash[-1]]

        for p in self.players_list:
            if isinstance(p, Computer):
                p.observe(self.pickup_options[0], None, None)

        print(f'New round! {self.players_list[starting_turn].name} goes first')
        self.cur_turn = starting_turn


    def next_player_turn(self):
        self.cur_turn += 1
        if self.cur_turn >= len(self.players_list):
            self.cur_turn = 0

        self.state = GameState.ChooseAction
        print(f'\nCurrent turn: {self.players_list[self.cur_turn].name} has {len(self.players_list[self.cur_turn].cards)} cards')


    def player_discard_pickup(self):
        player = self.players_list[self.cur_turn]

        discard_choice, pickup_choice = player.do_turn(self.pickup_options)
        self.apply_discard_pickup(discard_choice, pickup_choice)


    def apply_discard_pickup(self, discard_choice: Card | list[Card], pickup_choice: int):
        # Make the current player's move. pickup_choice counts the pickup options from 1;
        # any number past them means draw from the deck
        player = self.players_list[self.cur_turn]

        if pickup_choice > len(self.pickup_options):
            # If the pickup choice is draw from the deck, remove the top card from the deck and add it to your hand

            if len(self.deck) == 0:
                self.deck = self.trash[:-1]
                self.trash = [self.trash[-1]]
                random.shuffle(self.deck)

            deck_card = self.deck.pop()

            if isinstance(player, Computer):
                print(f'{player.name} drew from the deck')
            else:
                print(f'{player.name} drew a {deck_card} from the deck')

            player.pickup_card(deck_card)
        else:
            # If the pickup choice is drawing from the trash, remove that card from the pile and add it to your hand
            print(f'{player.name} picked up', self.pickup_options[pickup_choice - 1])
            player.pickup_card(self.pickup_options[pickup_choice - 1])

            if self.trash[-1] == self.pickup_options[pickup_choice - 1]:
                self.trash.pop()
            else:
                self.trash.remove(self.pickup_options[pickup_choice - 1])

        for p in self.players_list:
            if p != player and isinstance(p, Computer):
                if pickup_choice > len(self.pickup_options):
                    pickup_str = 'Deck vs ' + str(self.pickup_options).replace('\033[91m', '').replace('\033[0m', '')
                    p.observe(discard_choice, pickup_str, player.name)
                else:
                    p.observe(discard_choice, self.pickup_options[pickup_choice - 1], player.name)

        # Remove the discarded cards from the player's hand and add them to the trash
        if isinstance(discard_choice, list):
            # If multiple cards were discarded, only keep the first and last
            for d in discard_choice:
                player.discard_card(d)
                self.trash.append(d)
            discard_choice = [discard_choice[0], discard_choice[-1]]
        else:
            player.discard_card(discard_choice)
            self.trash.append(discard_choice)
            discard_choice = [discard_choice]

        if not isinstance(player, Computer):
            # Display the user's new hand and end the turn
            print(player)
        # else:
        #     time.sleep(1)
        self.pickup_options = discard_choice
        self.next_player_turn()


    def call_yaniv(self) -> Player:
        # If a player calls Yaniv, check if any other players have a smaller hand than them
        # Returns the round winner: the caller, or whoever called Assaf on them
        winner = self.players_list[self.cur_turn]
        print(f'{winner.name} called Yaniv with {winner.cards} Hand total is ', winner.calc_hand_value())

        # Go round the table from the next player. Anyone whose hand is no higher than the best
        # so far takes the round, so the lowest hand wins, and a tie goes to whoever comes later
        i = 0 if self.cur_turn + 1 == len(self.players_list) else self.cur_turn + 1
        while i != self.cur_turn:
            hand_value = self.players_list[i].calc_hand_value()
            print(f'{self.players_list[i].name} {self.players_list[i].cards} = {hand_value}')
            if hand_value <= winner.calc_hand_value():
                winner = self.players_list[i]
            i += 1
            if i == len(self.players_list):
                i = 0

        print('')
        self.end_round(winner)
        return winner


    def end_round(self, winner: Player):
        # Score the round the current player ended by calling Yaniv, then deal the next round or
        # end the game. winner is the caller, or whoever called Assaf on them, in which case the
        # caller gets a penalty on top of their hand
        if winner != self.players_list[self.cur_turn]:
            print(f'{winner.name} called Assaf! {self.players_list[self.cur_turn].name} is penalized an additional {ASSAF_PENALTY} points')

        for p in self.players_list:
            if p == winner:
                p.apply_win_streak()
                continue
            if p == self.players_list[self.cur_turn]:
                p.add_points(ASSAF_PENALTY)
            else:
                p.add_points()

        print('\n     SCOREBOARD     ')
        print('====================')
        for p in self.players_list:
            print(p.name, p.points)
        for p in self.eliminated_players:
            print(p.name, p.points)
        print('====================\n')

        # If a player goes over 100 points, they lose and are eliminated from the game
        i = 0
        while i < len(self.players_list):
            if self.players_list[i].points > 100:
                print(f'{self.players_list[i].name} is eliminated')
                self.eliminated_players.append(self.players_list[i])
                self.players_list.remove(self.players_list[i])
                i -= 1
            i += 1

        # If all players have been eliminated, declare a winner
        if len(self.players_list) == 1:
            print(f'{self.players_list[0].name.upper()} WINS!')
            self.state = GameState.GameOver
        else:
            winning_player_index = self.players_list.index(winner)
            self.new_round(winning_player_index)
            self.state = GameState.ChooseAction
        print('')


    def play(self):
        while self.state != GameState.GameOver:
            if self.state == GameState.ChooseAction:
                self.state = self.players_list[self.cur_turn].choose_action(self.pickup_options)
            elif self.state == GameState.DiscardPickup:
                self.player_discard_pickup()
            elif self.state == GameState.CallYaniv:
                self.call_yaniv()
