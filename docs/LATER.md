# Kaam — Later (Post-Hackathon Ideas)

Deliberately kept out of the 30 Dec 2026 submission scope:

- Web lookup / summarization action (cut to protect v1 schedule).
- Direct Gmail / Google Calendar OAuth integration (requires OAuth verification & refresh-token upkeep).
- Real WhatsApp Business / Cloud API sending (v1 uses safe `wa.me` tap links).
- Background push notifications (Web Push / VAPID server) when app tab is closed.
- SMS / voice-call follow-up nudges (explicitly excluded from v1).
- Streaming TTS playback via `POST /text-to-speech/stream` or WebSocket.
- Multi-user accounts and cloud Postgres storage.
- Full 30s+ voice notes via Sarvam Batch API or WebSocket STT streaming.
- Re-benchmarking `sarvam-105b` `json_schema` mode once upstream trailing-whitespace bug under `reasoning_effort="low"` is fixed.
