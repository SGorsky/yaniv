"""Starts Yaniv. Run it as a module from the project folder, with the venv's Python:

    venv\\Scripts\\python.exe -m app.main             the web version, then open http://localhost:8000
    venv\\Scripts\\python.exe -m app.main terminal    the terminal game, you against computer players

Running the file directly (python app\\main.py) doesn't work from a terminal: the code imports
itself as the app package, and Python only finds that package when started from the project
folder with -m. (PyCharm runs it either way, because it adds the project folder to the path.)

The web version needs its packages installed once first:
    venv\\Scripts\\python.exe -m pip install -r requirements.txt
"""

import sys


def run_web_server() -> None:
    import uvicorn  # imported here so the terminal game works without the web packages

    # reload=True restarts the server whenever a file changes, which ends the games in progress.
    uvicorn.run('app.server:app', port=8000, reload=True)


def run_terminal_game() -> None:
    from app.yaniv import Yaniv

    # One difficulty level per computer player; see Computer.__init__ for what each level does.
    yaniv = Yaniv(['Player'], computer_difficulty=[1, 2, 3, 4, 5])
    yaniv.play()


if __name__ == '__main__':
    # The card faces are non-ASCII, so don't depend on the console's locale encoding.
    sys.stdout.reconfigure(encoding='utf-8')

    if sys.argv[1:] == ['terminal']:
        run_terminal_game()
    else:
        run_web_server()
