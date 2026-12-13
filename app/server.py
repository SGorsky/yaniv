"""The web server: serves the pages, keeps the open game rooms, and links each browser to its room.

Start it with app/main.py; see there for how.
"""

import asyncio
import contextlib
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.game_room import (ASSAF_SECONDS, COMPUTER_LEVEL_NAMES, MAX_PLAYERS, TURN_TIME_LIMIT_SECONDS, GameRoom,
                           RoomError, delete_old_game_logs)
from app.utils import ASSAF_PENALTY, YANIV_TOTAL

PROJECT_FOLDER = Path(__file__).parent
ROOM_CODE_LETTERS = 'ABCDEFGHJKLMNPQRSTUVWXYZ'  # no I or O, which are easy to misread as 1 and 0
ROOM_CODE_LENGTH = 4

# Changes on every restart, so browsers fetch fresh JavaScript and CSS after a deploy.
STATIC_FILES_VERSION = str(int(time.time()))

# Every room lives here, in memory, so they all disappear when the server restarts.
rooms: dict[str, GameRoom] = {}


async def clean_up() -> None:
    """Every minute, drop the rooms that nobody has been connected to for a while, and delete
    the logs of games that have been over for a few days."""
    while True:
        await asyncio.sleep(60)
        for code, room in list(rooms.items()):
            if room.is_abandoned():
                del rooms[code]
        delete_old_game_logs()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    cleanup = asyncio.create_task(clean_up())
    yield
    cleanup.cancel()


def values_for_every_page(request: Request) -> dict:
    return {
        'static_files_version': STATIC_FILES_VERSION,
        'max_players': MAX_PLAYERS,
        'yaniv_total': YANIV_TOTAL,
        'assaf_penalty': ASSAF_PENALTY,
        'assaf_seconds': ASSAF_SECONDS,
        'turn_time_limit': TURN_TIME_LIMIT_SECONDS,
    }


app = FastAPI(lifespan=lifespan)
app.mount('/static', StaticFiles(directory=PROJECT_FOLDER / 'static'), name='static')
templates = Jinja2Templates(directory=PROJECT_FOLDER / 'templates', context_processors=[values_for_every_page])


def listed_rooms() -> list[GameRoom]:
    return [room for room in rooms.values() if room.is_listed()]


@app.get('/')
async def home_page(request: Request):
    return templates.TemplateResponse(request, 'home.html', {'listed_rooms': listed_rooms()})


@app.get('/open-games')
async def open_games_list(request: Request):
    """Just the list of open games, so the home page can refresh it without reloading."""
    return templates.TemplateResponse(request, '_open_games.html', {'listed_rooms': listed_rooms()})


class NewRoom(BaseModel):
    is_public: bool = False


@app.post('/rooms')
async def create_room(new_room: NewRoom) -> dict:
    code = unused_room_code()
    rooms[code] = GameRoom(code, new_room.is_public)
    return {'code': code}


def unused_room_code() -> str:
    while True:
        code = ''.join(secrets.choice(ROOM_CODE_LETTERS) for _ in range(ROOM_CODE_LENGTH))
        if code not in rooms:
            return code


@app.get('/room/{room_code}')
async def room_page(request: Request, room_code: str):
    room = rooms.get(room_code.upper())
    if room is None:
        return templates.TemplateResponse(request, 'home.html', {
            'listed_rooms': listed_rooms(),
            'problem': f'There is no game with the code {room_code}. It may have finished.',
        }, status_code=404)
    return templates.TemplateResponse(request, 'room.html', {
        'room': room,
        'computer_level_names': COMPUTER_LEVEL_NAMES,
    })


@app.websocket('/room/{room_code}/ws')
async def room_connection(websocket: WebSocket, room_code: str):
    """One browser tab's live connection to a room.

    Its first message joins the room. After that, each message is a request for the room, and
    whatever the room puts in this connection's outbox is passed back to the browser, until
    the tab closes or the same person connects again from somewhere else.
    """
    await websocket.accept()
    room = rooms.get(room_code.upper())
    outbox = asyncio.Queue()
    try:
        if room is None:
            raise RoomError('There is no game with that code. It may have finished.')
        person = room.join(outbox, await websocket.receive_json())
    except RoomError as problem:
        await websocket.send_json({'type': 'error', 'message': str(problem), 'fatal': True})
        await websocket.close()
        return
    except WebSocketDisconnect:
        return

    sender = asyncio.create_task(send_outbox(websocket, outbox))
    try:
        while True:
            request = await websocket.receive_json()
            if person.outbox is not outbox:
                break  # they have connected again from somewhere else, which replaces this connection
            room.handle_request(person, request)
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        room.leave(person, outbox)


async def send_outbox(websocket: WebSocket, outbox: asyncio.Queue) -> None:
    """Pass on each message the room leaves for this browser, in order."""
    try:
        while True:
            await websocket.send_json(await outbox.get())
    except (WebSocketDisconnect, RuntimeError):
        pass  # the connection has gone; room_connection notices and cleans up
