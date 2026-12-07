import { API } from "./api";

function createAuthorizationHeaders(token) {
  return {
    Authorization: `Bearer ${token}`,
  };
}

export async function createRoomRequest(quizId, token) {
  const response = await fetch(
    `${API}/create-room/${quizId}`,
    {
      method: "POST",
      headers: createAuthorizationHeaders(token),
    }
  );

  return response.json();
}

export async function listHostRoomsRequest(token) {
  const response = await fetch(`${API}/host/rooms`, {
    headers: createAuthorizationHeaders(token),
  });
  if (!response.ok) throw new Error(`host_rooms_http_${response.status}`);
  return response.json();
}

export async function startGameRequest(roomPin, token) {
  const response = await fetch(
    `${API}/start-game/${roomPin}`,
    {
      method: "POST",
      headers: createAuthorizationHeaders(token),
    }
  );

  return response.json();
}

export async function revealLeaderboardRequest(roomPin, token, expectedIndex) {
  const response = await fetch(`${API}/reveal-leaderboard/${roomPin}?expected_index=${expectedIndex}`, {
    method: "POST",
    headers: createAuthorizationHeaders(token),
  });
  return response.json();
}

export async function nextQuestionRequest(roomPin, token, expectedIndex) {
  const response = await fetch(
    `${API}/next-question/${roomPin}?expected_index=${expectedIndex}`,
    {
      method: "POST",
      headers: createAuthorizationHeaders(token),
    }
  );

  return response.json();
}

export async function closeRoomRequest(roomPin, token) {
  const response = await fetch(`${API}/close-room/${roomPin}`, {
    method: "POST",
    headers: createAuthorizationHeaders(token),
  });
  return response.json();
}


export async function pauseGameRequest(roomPin, token) {
  const response = await fetch(`${API}/pause-game/${roomPin}`, {
    method: "POST",
    headers: createAuthorizationHeaders(token),
  });
  return response.json();
}

export async function resumeGameRequest(roomPin, token) {
  const response = await fetch(`${API}/resume-game/${roomPin}`, {
    method: "POST",
    headers: createAuthorizationHeaders(token),
  });
  return response.json();
}

export async function endGameRequest(roomPin, token) {
  const response = await fetch(`${API}/end-game/${roomPin}`, {
    method: "POST",
    headers: createAuthorizationHeaders(token),
  });
  return response.json();
}


export async function listQuizReportsRequest(token, { instanceId, offset = 0, limit = 50 } = {}) {
  const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
  if (instanceId) params.set("instance_id", instanceId);
  const response = await fetch(`${API}/host/quiz-reports?${params}`, { headers: createAuthorizationHeaders(token), cache: "no-store" });
  if (!response.ok) throw new Error(`quiz_report_http_${response.status}`);
  return response.json();
}

export async function getQuizReportRequest(token, id) {
  const response = await fetch(`${API}/host/quiz-reports/${encodeURIComponent(id)}`, { headers: createAuthorizationHeaders(token), cache: "no-store" });
  if (!response.ok) throw new Error(`quiz_report_http_${response.status}`);
  return response.json();
}
