import math
import random

from app.card import Card, Suit
from app.player import RANK_ORDER, Player
from app.utils import ASSAF_PENALTY, GameState, YANIV_TOTAL

MEMORY_CHANCE_BY_LEVEL = {3: 0.3, 4: 0.6, 5: 1.0}

FULL_DECK_TOTAL = 340
MAX_CARD_VALUE = 10
HAND_SIZE = 5

# How far above their recent single discards an opponent might still be holding, to allow
# for a high card kept back because it is part of a developing set or run, and how many
# turns back to look for that evidence. Both are tuned against measured Assaf rates.
HIGH_CARD_SLACK = 1
DISCARD_LOOKBACK = 2

# When weighing how much a discard helps the next player, a card that pairs one of theirs
# lets them shed its full value next turn; one that extends a run is a partial step there.
PAIR_WEIGHT = 1.0
RUN_WEIGHT = 0.5
RUN_REACH = 2

RANK_LIST = ['A', 2, 3, 4, 5, 6, 7, 8, 9, 10, 'J', 'Q', 'K']


class Computer(Player):
    __deck: set[Card]
    __deck_total: int
    __level: int
    __memory: dict
    __next_player: str | None
    __memory_chance: float

    # In a full deck, the average value of a randomly drawn card is ~6.3
    __AVG_RAND_CARD_VAL = 6.296296296

    # Once an opponent is at least this likely to be able to end the round, stop picking
    # up cards to build a set for a future turn - that turn may never come.
    __SPECULATION_THREAT_LIMIT = 0.5


    # Level 1 = Random actions
    # Level 2 = Optimal actions (discard higher cards, sequences, doubles, triples, favor drawing lower cards)
    # Level 3+ = Level 2, plus counting cards at the probability given by RECALL_BY_LEVEL

    def __init__(self, name: str, level: int):
        super().__init__(name)
        self.__level = level
        self.__memory_chance = MEMORY_CHANCE_BY_LEVEL.get(level, 1.0)
        self.__memory = {}
        self.__next_player = None
        self.__deck = set()
        self.__deck_total = FULL_DECK_TOTAL


    def initialize_memory(self, other_players: list[str]) -> None:
        if self.__level >= 3:
            self.__memory = {p: {'num_cards': HAND_SIZE, 'hand': [], 'discard': [], 'pickup': []} for p in other_players if p != self.name}

            # Whatever we throw is offered to the player after us before anyone else, so
            # it matters which one that is.
            if self.name in other_players:
                seat = other_players.index(self.name)
                self.__next_player = other_players[(seat + 1) % len(other_players)]


    def reset(self):
        super().reset()

        if self.__level >= 3:
            self.__memory.clear()
            self.__deck.clear()
            self.__deck_total = FULL_DECK_TOTAL

            for suit in [Suit.Diamonds, Suit.Hearts, Suit.Clubs, Suit.Spades]:
                for rank in RANK_LIST:
                    self.__deck.add(Card(suit, rank))
            self.__deck.add(Card(Suit.Joker, 'X1'))
            self.__deck.add(Card(Suit.Joker, 'X2'))


    def pickup_card(self, new_card: Card) -> None:
        super().pickup_card(new_card)
        self.__mark_seen(new_card)


    def __recalls(self) -> bool:
        return self.__memory_chance >= 1.0 or random.random() < self.__memory_chance


    def __mark_seen(self, card: Card) -> None:
        if card in self.__deck:
            self.__deck.remove(card)
            self.__deck_total -= card.value()


    def observe(self, discard: Card | list[Card], pickup: Card | str | None = None, player_name: str | None = None) -> None:
        if self.__level <= 2:
            return

        if isinstance(discard, Card):
            discard = [discard]

        memory = self.__memory.get(player_name) if player_name else None

        if memory is not None:
            # Hand sizes are visible to the whole table, so this is tracked exactly even
            # when the cards themselves are not remembered.
            memory['num_cards'] -= len(discard) - 1
            # What they threw is the evidence behind __estimated_highest_card, so it has
            # to fade with recall too, or a forgetful level still reads opponents
            # perfectly on the one channel that matters most.
            memory['discard'].append(discard if self.__recalls() else None)

        for card in discard:
            # A card on the table is out of the unseen pool, but only if we register it.
            if self.__recalls():
                self.__mark_seen(card)
            # We watched them play it either way, so it leaves what we think they hold.
            if memory is not None and card in memory['hand']:
                memory['hand'].remove(card)

        if memory is not None and pickup is not None:
            if self.__recalls():
                if isinstance(pickup, Card):
                    memory['hand'].append(pickup)
                memory['pickup'].append(pickup)
            else:
                # Saw the turn happen, but did not commit what they took to memory.
                memory['pickup'].append(None)


    def choose_action(self, pickup_options: list[Card]) -> GameState:
        hand_value = self.calc_hand_value()
        if hand_value > YANIV_TOTAL:
            return GameState.DiscardPickup

        if self.__level < 3:
            return GameState.CallYaniv

        # A hand of nothing but Jokers has no legal discard, so there is no turn to take
        # and the call is forced however the odds look.
        if not self.get_discard_options():
            return GameState.CallYaniv

        # Calling Yaniv is a bet: winning it saves our hand value, losing it costs that
        # plus the Assaf penalty. Break-even sits where those are equal,
        #     (1 - risk) * hand == risk * (hand + ASSAF_PENALTY)
        # so a heavier hand justifies more risk, because sitting on it costs more too.
        # Sweeping a fudge factor over this found no setting that beat the plain odds.
        risk = self.assaf_risk(hand_value)
        acceptable = hand_value / (hand_value + ASSAF_PENALTY)

        # Beating an opponent to the call is only worth anything when they could end the
        # round but could not actually beat us - the case where they can do both is just
        # the Assaf risk again, and treating it as a reason to hurry is how you walk into
        # the penalty. So the race is worth the threat that is not already the risk.
        race = max(0.0, self.yaniv_threat() - risk)
        acceptable += (1 - acceptable) * race

        return GameState.CallYaniv if risk <= acceptable else GameState.DiscardPickup


    def assaf_risk(self, hand_value: int) -> float:
        """Chance at least one opponent could match or undercut `hand_value` and Assaf us."""
        return self.__probability_any_opponent_at_most(hand_value)


    def yaniv_threat(self) -> float:
        """Chance at least one opponent is already holding a hand small enough to call Yaniv."""
        return self.__probability_any_opponent_at_most(YANIV_TOTAL)


    def __probability_any_opponent_at_most(self, target: float) -> float:
        if self.__level < 3 or not self.__memory:
            return 0.0

        # P(at least one) = 1 - P(none of them), treating the hands as independent. They
        # are not quite - they are dealt from one deck - but the correlation is weak.
        chance_none = 1.0
        for memory in self.__memory.values():
            chance_none *= 1.0 - self.probability_hand_at_most(memory, target)
        return 1.0 - chance_none


    def probability_hand_at_most(self, player_memory: dict, target: float) -> float:
        """Chance this opponent's hand totals `target` or less, given what we remember.

        Everything we have seen leaves a pool of cards we have not, and the opponent's
        unknown cards are some combination drawn from that pool. So the answer is just the
        fraction of those combinations that come in under the target.
        """
        known_total = sum(c.value() for c in player_memory['hand'])
        if known_total > target:
            return 0.0

        unknown_count = max(0, player_memory['num_cards'] - len(player_memory['hand']))
        if unknown_count == 0:
            # We have their whole hand accounted for, so there is nothing left to guess at.
            return 1.0

        pool = self.__candidate_pool(player_memory, unknown_count)
        matching, total = self.__count_hands_at_most([c.value() for c in pool], unknown_count,
                                                     math.floor(target - known_total))
        return matching / total if total else 0.0


    def __candidate_pool(self, player_memory: dict, unknown_count: int) -> list[Card]:
        """The cards this opponent's unknown cards could be drawn from."""
        pool = set(self.__deck)

        # A card we have placed in someone else's hand cannot also be in this one.
        for other in self.__memory.values():
            if other is not player_memory:
                pool.difference_update(other['hand'])

        # Treating the rest of their hand as a uniform draw from the unseen pool badly
        # underrates them, because an opponent is not a random draw - they throw their
        # highest card every turn. So the single card they last chose to let go of is a
        # decent ceiling on what they kept, give or take a card held back for a set.
        ceiling = self.__estimated_highest_card(player_memory)
        if ceiling < MAX_CARD_VALUE:
            narrowed = [c for c in pool if c.value() <= ceiling]
            # Only trust the read if it still leaves them a hand's worth of options.
            if len(narrowed) >= unknown_count:
                return narrowed

        return list(pool)


    @staticmethod
    def __estimated_highest_card(player_memory: dict) -> int:
        """Upper estimate of the biggest card the opponent is still holding."""
        thrown = []
        for discard in reversed(player_memory['discard'][-DISCARD_LOOKBACK:]):
            # Dumping several cards at once is a set or a run, which says nothing about
            # the rest of the hand - only a lone discard is evidence of their maximum.
            # None means the turn happened, but we did not retain what went down.
            if discard is not None and len(discard) == 1:
                thrown.append(discard[0].value())

        if not thrown:
            return MAX_CARD_VALUE
        # Each turn they throw their biggest card, so the smallest thing they have felt
        # able to part with recently is the tightest ceiling on what is left.
        return min(thrown) + HIGH_CARD_SLACK


    @staticmethod
    def __count_hands_at_most(pool_values: list[int], num_cards: int, target: int) -> tuple[int, int]:
        """Count how many `num_cards`-card hands from the pool total `target` or less.

        Returns (matching, total). This counts combinations rather than walking them:
        itertools.combinations over a ~40 card pool is 91k hands at 4 unknown cards and
        658k at 5, which is why the old version gave up entirely at 5 and reported no
        risk. Filling in a subset-sum table is ~13k operations for any hand size and
        gives the same exact count.
        """
        total = math.comb(len(pool_values), num_cards)
        if total == 0:
            return 0, 0
        if target < 0:
            return 0, total

        cap = min(target, num_cards * MAX_CARD_VALUE)
        # hands[n][v] = number of ways to pick n cards from the pool totalling exactly v
        hands = [[0] * (cap + 1) for _ in range(num_cards + 1)]
        hands[0][0] = 1

        for value in pool_values:
            # A card worth more than the cap cannot appear in any hand that fits under it.
            if value > cap:
                continue
            # Counting down means each card is only ever used once per hand.
            for n in range(num_cards, 0, -1):
                row, fewer = hands[n], hands[n - 1]
                for v in range(cap, value - 1, -1):
                    row[v] += fewer[v - value]

        return sum(hands[num_cards]), total


    def __expected_deck_value(self) -> float:
        """Average value of a blind draw, narrowed by whatever we have counted so far."""
        if self.__level < 3 or not self.__deck:
            return self.__AVG_RAND_CARD_VAL
        return self.__deck_total / len(self.__deck)


    def __exposure(self, option: Card | list[Card]) -> float:
        """How much throwing this option away is likely to help the next player.

        Only the first and last card of a multi-card discard get offered to them, so
        dumping a long run can be safer than dumping one cheap card.
        """
        cards = option if isinstance(option, list) else [option]
        offered = {cards[0], cards[-1]}
        memory = self.__memory.get(self.__next_player)
        known = memory['hand'] if memory else []

        score = 0.0
        for card in offered:
            # Any card cheaper than a blind draw is worth taking on its own merits.
            score += max(0.0, self.__expected_deck_value() - card.value())

            # Worse, a card that slots into what we have watched them collect lets them
            # shed its value again next turn.
            for held in known:
                if held.rank == card.rank:
                    score += card.value() * PAIR_WEIGHT
                elif held.suit == card.suit and abs(RANK_ORDER[held.rank] - RANK_ORDER[card.rank]) <= RUN_REACH:
                    score += card.value() * RUN_WEIGHT
        return score


    def __get_new_discard_options(self, discard_options: list[Card | list[Card]], new_card: Card) -> list[list[Card]]:
        self.pickup_card(new_card)
        new_discard_options = self.get_discard_options()
        self.discard_card(new_card)

        for d in discard_options:
            try:
                new_discard_options.remove(d)
            except ValueError:
                pass

        new_discard_options.remove(new_card)
        return new_discard_options


    @staticmethod
    def __evaluate_discards(discard_options: list[Card | list[Card]]) -> tuple[list[int], int]:
        # Go through the Computer's hand and find the discard value of each of the options
        # Find the biggest discard option
        discard_value = []
        max_discard = 0
        max_index = []
        for i in range(len(discard_options)):
            val = discard_options[i].value() if isinstance(discard_options[i], Card) else sum([c.value() for c in discard_options[i]])
            discard_value.append(val)

            if val == max_discard:
                max_index.append(i)
            elif val > max_discard:
                max_index = [i]
                max_discard = val

        return max_index, max_discard


    def do_turn(self, pickup_options: list[Card]) -> tuple[Card | list[Card], int]:
        # Get the discard options
        discard_options = self.get_discard_options()

        play_safe = self.yaniv_threat() >= self.__SPECULATION_THREAT_LIMIT

        if self.__level == 1:
            # Level 1 Computer makes random discard and pickup choices
            discard_choice = discard_options[random.randint(0, len(discard_options) - 1)]
            pickup_choice = random.randint(0, len(pickup_options))
        else:
            # print(self, '\n', pickup_options)
            max_index, max_discard = self.__evaluate_discards(discard_options)
            pickup_choice = None
            discard_choice = None

            # Check each possible pickup option
            new_discard_max = None
            for pickup_index in range(len(pickup_options)):
                # If the card is a joker, automatically pick it up. There is never a reason to not pick up a joker
                if pickup_options[pickup_index].suit == Suit.Joker:
                    pickup_choice = pickup_index
                    discard_choice = discard_options[max_index[0]]
                    break

                if play_safe:
                    continue

                # Check if you get any new discard options by picking up this card
                new_discard_options = self.__get_new_discard_options(discard_options, pickup_options[pickup_index])
                for new_discard_set in new_discard_options:
                    val = sum([card.value() for card in new_discard_set])

                    if val <= max_discard:
                        # If the new option is less or equal to the current best discard, see if you can discard the current best option,
                        # then pickup the new card and drop the new set next turn
                        for i in max_index:
                            if isinstance(discard_options[i], list) and not any([card in discard_options[i] for card in new_discard_set]):
                                pickup_choice = pickup_index
                                break
                            elif isinstance(discard_options[i], Card) and discard_options[i] not in new_discard_set:
                                pickup_choice = pickup_index
                                break

                    # If picking up a new card gives you a new discard option that's better than your current best discard, you should pick up the card
                    # Pick a card that you can drop so that next turn you can drop this new better set
                    elif val > max_discard and (new_discard_max is None or val > new_discard_max):
                        # Create a new temporary discard options list
                        # Check each discard option for cards that are in the new discard set.
                        # Set that discard option to None
                        tmp_discard_options = [d for d in discard_options]
                        for j in range(len(discard_options)):
                            if isinstance(discard_options[j], Card):
                                if discard_options[j] in new_discard_set:
                                    tmp_discard_options[j] = Card(Suit.Joker, 'X1')
                            else:
                                if any(card in new_discard_set for card in discard_options[j]):
                                    tmp_discard_options[j] = Card(Suit.Joker, 'X1')

                        if any([x.suit != Suit.Joker for x in tmp_discard_options if isinstance(x, Card)]):
                            max_index, max_discard = self.__evaluate_discards(tmp_discard_options)
                            pickup_choice = pickup_index
                            new_discard_max = val

            if discard_choice is None:
                if len(max_index) == 1:
                    discard_choice = discard_options[max_index[0]]
                elif self.__level >= 3 and max_index:
                    # Several options shed the same value, so the only thing left to
                    # separate them is what they hand the next player.
                    discard_choice = discard_options[min(max_index, key=lambda i: self.__exposure(discard_options[i]))]
                else:
                    # If there are multiple possible discard options that have the same discard value
                    # Get the discard options with jokers, the number of cards that are discarded and the smallest value card that's discarded
                    has_jokers = []
                    num_cards = []
                    min_val_card = []
                    for pickup_index in max_index[:]:
                        if isinstance(discard_options[pickup_index], list):
                            if any([c.suit == Suit.Joker for c in discard_options[pickup_index]]):
                                has_jokers.append(pickup_index)
                            num_cards.append(len(discard_options[pickup_index]))
                            min_val_card.append(discard_options[pickup_index][0])
                        else:
                            num_cards.append(1)
                            min_val_card.append(discard_options[pickup_index])

                    # If there are no jokers, all the options have the same number of cards and all have the same minimum card value
                    # the discard choices are the combinations of 3 of the same card. Pick the first one
                    if len(max_index) == 3 and len(has_jokers) == 0 and all(x == num_cards[0] for x in num_cards) and all(x.value() == min_val_card[0].value() for x in min_val_card):
                        discard_choice = discard_options[max_index[0]]

                    # If there are multiple drop options with the same drop value but one has a larger min card value,
                    # it's better to drop that than give the next player a lower card to pickup
                    elif not all(x.value() == min_val_card[0].value() for x in min_val_card):
                        min_card = max(min_val_card, key=lambda x: x.value())
                        discard_choice = discard_options[max_index[min_val_card.index(min_card)]]

                    # If all discard options have the same min card values and the same number of cards, just pick the first one
                    elif all(x == num_cards[0] for x in num_cards):
                        discard_choice = discard_options[max_index[0]]

                    # If one of the options has a joker, don't pick that one
                    elif len(has_jokers) != 0:
                        for i in max_index:
                            if i not in has_jokers:
                                discard_choice = discard_options[i]
                                break

            if pickup_choice is None:
                deck_avg_val = self.__expected_deck_value()
                # 5% chance to decrease chance deck_avg value to help encourage drawing from the deck to avoid infinite loops where no computers want to draw
                if random.random() <= 0.05:
                    deck_avg_val -= 1
                if pickup_options[0].value() < deck_avg_val:
                    pickup_choice = 0
                else:
                    pickup_choice = len(pickup_options)

        print(f'{self.name} discarded', discard_choice)
        return discard_choice, pickup_choice + 1
