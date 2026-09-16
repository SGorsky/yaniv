from dataclasses import dataclass
from enum import Enum, auto


class Suit(Enum):
    Diamonds = auto()
    Hearts = auto()
    Clubs = auto()
    Spades = auto()
    Joker = auto()


@dataclass(frozen=True, slots=True)
class Card:
    suit: Suit
    rank: str | int

    # X = Joker
    __rank_val_dict = {'10': 10, 'J': 10, 'Q': 10, 'K': 10, 'A': 1, 'X1': 0, 'X2': 0}
    __suit_symbols = {
        Suit.Diamonds: '♦',
        Suit.Hearts: '♥',
        Suit.Clubs: '♣',
        Suit.Spades: '♠',
    }


    def value(self) -> int:
        if self.rank in self.__rank_val_dict:
            return self.__rank_val_dict[self.rank]

        return int(self.rank)


    def __str__(self) -> str:
        if self.suit is not Suit.Joker:
            if self.suit in [Suit.Hearts, Suit.Diamonds]:
                return f'\033[91m{self.rank}{self.__suit_symbols[self.suit]}\033[0m'  # Red
            return f'{self.rank}{self.__suit_symbols[self.suit]}'
        return '🤡🃏'


    def __repr__(self) -> str:
        return self.__str__()
