// The home page: remembers your name, creates games, and keeps the list of open games fresh.

const nameInput = document.getElementById('player-name');
const listPublicly = document.getElementById('list-publicly');
const createGame = document.getElementById('create-game');
const joinByCode = document.getElementById('join-by-code');
const roomCode = document.getElementById('room-code');
const openGames = document.getElementById('open-games');

nameInput.value = localStorage.getItem('yaniv-name') || '';
nameInput.addEventListener('input', () => {
  localStorage.setItem('yaniv-name', nameInput.value.trim());
  nameInput.classList.remove('is-invalid');
});

// Everyone at the table sees your name, so ask for it before going into a game.
function haveName() {
  if (nameInput.value.trim() !== '') return true;
  nameInput.classList.add('is-invalid');
  nameInput.focus();
  return false;
}

createGame.addEventListener('click', async () => {
  if (!haveName()) return;
  createGame.disabled = true;
  const response = await fetch('/rooms', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({is_public: listPublicly.checked}),
  });
  const newRoom = await response.json();
  location.href = `/room/${newRoom.code}`;
});

joinByCode.addEventListener('submit', (event) => {
  event.preventDefault();
  if (haveName()) location.href = `/room/${encodeURIComponent(roomCode.value.trim().toUpperCase())}`;
});

openGames.addEventListener('click', (event) => {
  if (event.target.closest('a') !== null && !haveName()) event.preventDefault();
});

// Every few seconds, swap in a fresh copy of the open games list, drawn by the same template.
setInterval(async () => {
  const response = await fetch('/open-games');
  if (response.ok) openGames.innerHTML = await response.text();
}, 5000);
