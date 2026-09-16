from enum import auto, Enum


class GameState(Enum):
    ChooseAction = auto()
    DiscardPickup = auto()
    CallYaniv = auto()
    ComputerTurn = auto()


def get_menu_choice(valid_choices: set[str]) -> str:
    while True:
        choice = input()
        if choice.upper().strip() in valid_choices:
            print('')
            return choice.upper().strip()
        print('Invalid choice. Please enter one of', valid_choices)
