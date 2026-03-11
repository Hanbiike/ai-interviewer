# AI Interview

AI Interview is a Russian-language voice interviewing system with two active
delivery modes:

1. **Web realtime interview** — a browser client streams microphone audio to a
	 FastAPI backend, which proxies the session to the OpenAI Realtime API.
2. **Telegram voice bot** — a classic non-realtime pipeline built with aiogram,
	 OpenAI Speech-to-Text, OpenAI Responses API, and OpenAI Text-to-Speech.

The project is designed for structured candidate screening for a Data
Engineering grant program. It asks a fixed sequence of questions, decides
whether an answer is sufficient, asks follow-up questions when needed, and
saves completed results to Google Sheets.

> **Current status**
>
> - **Web mode:** active, implemented with the OpenAI Realtime API.
> - **Telegram mode:** active, implemented with separate STT + evaluation + TTS
>   calls.
> - **Interview language:** Russian for both modes.

---

## Table of Contents

- [What the project does](#what-the-project-does)
- [Mode comparison](#mode-comparison)
- [Interview structure](#interview-structure)
- [Architecture](#architecture)
- [Repository layout](#repository-layout)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Google Sheets setup](#google-sheets-setup)
- [Running the project](#running-the-project)
- [Usage examples](#usage-examples)
- [WebSocket protocol](#websocket-protocol)
- [Data storage](#data-storage)
- [Evaluation behavior](#evaluation-behavior)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)
- [License](#license)

---

## What the project does

The application conducts a structured voice interview in Russian.

### Candidate flow

- The candidate starts an interview either in the browser or in Telegram.
- The system asks questions from a predefined interview bank.
- The candidate answers by voice.
- The AI interviewer decides whether the answer is already sufficient.
- If not, the AI asks a follow-up question for the same prompt.
- When the answer is complete, the system moves to the next question.
- After the last question, the interview is completed and the dialogue is
	stored.

### Main capabilities

- Russian-language voice interviewing
- Two active interaction modes:
	- browser realtime mode
	- Telegram non-realtime mode
- Fixed interview plan with **6 blocks / 15 total questions**
- Different evaluation logic for soft and technical questions
- Optional repeated follow-up questions per answer
- Google Sheets persistence for final results
- SQLite session storage for the web flow
- Browser UI with:
	- email entry
	- microphone capture
	- AI audio playback
	- speaking/listening/progress indicators
	- automatic turn-taking

---

## Mode comparison

| Feature | Web mode | Telegram mode |
|---|---|---|
| Transport | Browser WebSocket | Telegram voice messages |
| AI stack | Single OpenAI Realtime session | Separate STT + evaluation + TTS |
| Identity | Candidate enters email | Telegram user profile |
| Small-talk warm-up | Yes | No |
| Audio input | Live microphone stream | Discrete Telegram voice messages |
| Audio output | Streaming AI audio playback | Voice replies sent by bot |
| Turn detection | OpenAI Realtime `server_vad` | Telegram message boundary |
| UI progress bar | Yes | No visual bar |
| Local session storage | SQLite | FSM memory only |
| Google Sheets requirement | Optional at startup | Required at startup |

### Important behavioral difference

- **Web mode** continues to run even if Google Sheets is unavailable. In that
	case, interviews still work, but results are not saved.
- **Telegram mode** expects Google Sheets configuration during startup.

---

## Interview structure

The interview content is defined in `questions.py`.

### Blocks

| # | Block | Type | Questions | What is evaluated |
|---|---|---|---:|---|
| 1 | Introduction | Soft | 2 | Self-presentation, motivation to apply, ability to summarize background |
| 2 | Motivation | Soft | 3 | Why Data Engineering, reaction to difficulty, longer-term goals |
| 3 | Logical Thinking | Technical | 3 | Sequential reasoning and problem solving |
| 4 | MIT / Google Tasks | Technical | 2 | Engineering thinking and scalable approaches |
| 5 | Basic Math | Technical | 3 | Percentages, averages, simple probability |
| 6 | Program Readiness | Soft | 2 | Ability to commit time, access to equipment and a study environment |

### Totals

- **6 blocks**
- **15 questions**
- All candidate-facing questions are currently written in Russian.

### Follow-up behavior

- Each question keeps its own short dialogue history.
- When the system moves to the next question, the history is reset.
- The saved result for each completed question includes the full dialogue for
	that question.

---

## Architecture

```mermaid
flowchart LR
		A[Browser candidate] --> B[Web UI\nstatic/index.html]
		B -->|WebSocket\nJSON + PCM16 audio| C[FastAPI\napp.py]
		C -->|Realtime WebSocket| D[OpenAI Realtime API]
		C --> E[SQLite\nsessions.db]
		C --> F[Google Sheets]

		G[Telegram candidate] --> H[Telegram]
		H --> I[aiogram bot\nbot.py + handlers.py]
		I --> J[OpenAI STT]
		I --> K[OpenAI Responses API]
		I --> L[OpenAI TTS]
		I --> F
```

### Web mode architecture

The browser sends raw microphone audio to the FastAPI backend over a WebSocket.
The backend opens a second WebSocket to the OpenAI Realtime API and forwards:

- candidate audio to OpenAI
- AI audio back to the browser
- control events such as speech start/stop, progress updates, and completion

The web flow uses a server-side `RealtimeSession` object that tracks:

- current phase (`small_talk`, `interview`, `done`)
- current block and question indices
- follow-up count for the current question
- dialogue history for the current question

### Telegram mode architecture

The Telegram bot processes each answer as a separate message:

1. Download Telegram voice message
2. Transcribe it with OpenAI STT
3. Evaluate it with the OpenAI Responses API
4. Synthesize the AI reply with OpenAI TTS
5. Save completed question dialogues to Google Sheets

---

## Repository layout

| Path | Purpose |
|---|---|
| `app.py` | FastAPI web server and WebSocket endpoint for realtime interviews |
| `realtime.py` | OpenAI Realtime API proxy and web interview state machine |
| `static/index.html` | Single-page browser client for the web interview |
| `bot.py` | Telegram bot entry point |
| `handlers.py` | Telegram interview flow and aiogram handlers |
| `interview.py` | Non-realtime answer evaluation logic via the OpenAI Responses API |
| `voice.py` | Speech-to-Text and Text-to-Speech helpers |
| `questions.py` | Interview question bank and block metadata |
| `db.py` | Google Sheets persistence layer |
| `sessions.py` | SQLite-backed session storage for web mode |
| `config.py` | Central configuration and defaults |
| `requirements.txt` | Python dependencies |

---

## Requirements

### Software

- Python **3.10+**
- An OpenAI API key
- Access to the selected realtime model (default: `gpt-realtime-mini`) if you
	want to use the web mode

### Optional / mode-specific services

- Google Cloud project with **Google Sheets API** and **Google Drive API**
- Google service account with access to your spreadsheet
- Telegram bot token if you want to run the Telegram bot

### Browser support for web mode

The browser client uses:

- `getUserMedia()` for microphone access
- Web Audio API for microphone capture and audio playback
- WebSocket for bidirectional streaming

Modern Chromium-based browsers are the safest default choice for local testing.

---

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

If you prefer, you can also install into an existing virtual environment.

---

## Configuration

Create a `.env` file in the project root.

### Minimal web-only configuration

This is enough to start the browser-based realtime interview without Google
Sheets persistence:

```env
OPENAI_API_KEY=sk-...

# Optional overrides
REALTIME_MODEL=gpt-realtime-mini
REALTIME_VOICE=marin
SESSIONS_DB_PATH=sessions.db
DEBUG=true
```

### Full configuration for web + Telegram + Google Sheets

```env
OPENAI_API_KEY=sk-...

# Google Sheets
GOOGLE_SHEETS_ID=your_spreadsheet_id
GOOGLE_SHEETS_CREDENTIALS_FILE=./credentials.json
# or:
# GOOGLE_SHEETS_CREDENTIALS_JSON='{"type":"service_account", ...}'

# Telegram bot
BOT_TOKEN=123456:ABCDEF...

# Non-realtime pipeline models
INTERVIEW_MODEL=gpt-4o-mini
VOICE_STT_MODEL=gpt-4o-transcribe
VOICE_TTS_MODEL=gpt-4o-mini-tts
VOICE_TTS_VOICE=marin

# Realtime web mode
REALTIME_MODEL=gpt-realtime-mini
REALTIME_VOICE=marin

# Realtime server VAD tuning
VAD_THRESHOLD=0.012
VAD_PREFIX_PADDING_MS=400
VAD_SILENCE_DURATION_MS=2000

# Persistence / behavior
SESSIONS_DB_PATH=sessions.db
MAX_FOLLOW_UPS=2
DEBUG=true
```

### Environment variables

| Variable | Default | Used by | Description |
|---|---|---|---|
| `OPENAI_API_KEY` | — | Web + Telegram | Required OpenAI API key |
| `BOT_TOKEN` | — | Telegram | Telegram bot token |
| `GOOGLE_SHEETS_ID` | — | Web (optional), Telegram (required) | Target spreadsheet ID |
| `GOOGLE_SHEETS_CREDENTIALS_FILE` | — | Web (optional), Telegram (required) | Path to service-account JSON |
| `GOOGLE_SHEETS_CREDENTIALS_JSON` | — | Web (optional), Telegram (required) | Raw JSON credentials instead of file |
| `INTERVIEW_MODEL` | `gpt-4o-mini` | Telegram | Responses API model for answer evaluation |
| `VOICE_STT_MODEL` | `gpt-4o-transcribe` | Telegram | Speech-to-text model |
| `VOICE_TTS_MODEL` | `gpt-4o-mini-tts` | Telegram | Text-to-speech model |
| `VOICE_TTS_VOICE` | `marin` | Telegram + realtime default | Default TTS voice |
| `REALTIME_MODEL` | `gpt-realtime-mini` | Web | Realtime model |
| `REALTIME_VOICE` | `VOICE_TTS_VOICE` | Web | Voice used in realtime mode |
| `VAD_THRESHOLD` | `0.012` | Web | Realtime `server_vad` sensitivity |
| `VAD_PREFIX_PADDING_MS` | `400` | Web | Audio preserved before speech onset |
| `VAD_SILENCE_DURATION_MS` | `2000` | Web | Silence needed to end a turn |
| `SESSIONS_DB_PATH` | `sessions.db` | Web | SQLite file path |
| `MAX_FOLLOW_UPS` | `2` | Web | Max follow-ups before forced advance in realtime mode |
| `DEBUG` | unset | Web + Telegram | Enables more verbose local debugging |

> **Note:** the Telegram bot currently uses its own internal follow-up limit of
> **5** clarifying questions per answer. The `MAX_FOLLOW_UPS` environment
> variable affects the realtime web mode.

---

## Google Sheets setup

If you want interview results to be stored, set up Google Sheets once.

### Steps

1. Create a project in the [Google Cloud Console](https://console.cloud.google.com/).
2. Enable:
	 - **Google Sheets API**
	 - **Google Drive API**
3. Create a **Service Account**.
4. Download the service-account JSON key.
5. Create a Google Spreadsheet.
6. Share the spreadsheet with the service-account email.
7. Copy the spreadsheet ID from the URL:

	 ```text
	 https://docs.google.com/spreadsheets/d/SPREADSHEET_ID/edit
	 ```

### Automatic schema creation

On startup, the application creates or validates two worksheets:

- `users`
- `interviews`

Headers are also created automatically if missing.

---

## Running the project

### Start the web application

```bash
source .venv/bin/activate
uvicorn app:app --reload
```

Then open:

```text
http://localhost:8000
```

### Start the Telegram bot

```bash
source .venv/bin/activate
python bot.py
```

### Run both at the same time

You can run the web app and the Telegram bot in separate terminals.

- Terminal 1: `uvicorn app:app --reload`
- Terminal 2: `python bot.py`

---

## Usage examples

### Example 1 — browser interview

1. Open `http://localhost:8000`.
2. Enter an email address.
3. Click **Start interview**.
4. Grant microphone access.
5. The AI greets the candidate and starts with a short warm-up.
6. After 1–2 small-talk turns, the formal interview begins.
7. The candidate answers by speaking normally.
8. The system automatically detects when the turn is finished.
9. The AI either:
	 - asks a follow-up question, or
	 - moves to the next question.
10. After the last question, the UI switches to the completion screen.

#### Sample browser conversation

The actual system speaks Russian. A typical sequence can look like this:

```text
AI: Здравствуйте! Я AI-интервьюер. Как у вас настроение?
Candidate: Всё хорошо, немного волнуюсь.
AI: Это нормально. Отлично, тогда начнём!
AI: Блок 1 из 6. Вопрос 1 из 2. Расскажите коротко о себе...
Candidate: Я работаю аналитиком и хочу перейти в Data Engineering...
AI: Можете рассказать подробнее?
Candidate: Да, я уже автоматизировал отчёты и работал с SQL...
AI: Отличный ответ! Идём дальше.
```

### Example 2 — Telegram interview

1. Start the bot with `/start`.
2. Tap **Start interview** or send `/interview`.
3. The bot sends the first question as a voice message.
4. Reply with a Telegram voice message.
5. The bot transcribes your answer, evaluates it, and sends a spoken reply.
6. If needed, the bot asks a follow-up question.
7. If the answer is sufficient, it moves to the next question.
8. You can stop the process with **Cancel interview**.

#### Sample Telegram interaction

```text
User: /start
Bot: Intro message with interview overview

User: /interview
Bot: Voice message: “Block 1 of 6... Question 1 of 2...”

User: [voice answer]
Bot: [voice follow-up] or [voice transition + next question]
```

### Example 3 — local development flow

```bash
# 1. Install dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Run the web app
uvicorn app:app --reload

# 3. In another terminal, optionally run the Telegram bot
python bot.py
```

---

## WebSocket protocol

The browser client already implements the protocol in `static/index.html`, but
the endpoint can also be consumed by a custom client.

### Endpoint

```text
WS /ws/interview
```

### Client → server

#### Start message

```json
{
	"type": "start",
	"email": "candidate@example.com"
}
```

#### Audio frames

- Binary WebSocket frames
- Raw **PCM16** audio
- **24 kHz** sample rate

### Server → client events

#### `session_started`

```json
{
	"type": "session_started",
	"session_id": "uuid",
	"total_blocks": 6,
	"questions_per_block": [2, 3, 3, 2, 3, 2]
}
```

#### `audio`

AI-generated audio chunk encoded as base64 PCM16.

```json
{
	"type": "audio",
	"data": "<base64-pcm16-chunk>"
}
```

#### `audio_done`

Signals that the AI finished speaking.

```json
{
	"type": "audio_done"
}
```

#### `speech_started`

Signals that candidate speech has been detected by the Realtime API.

```json
{
	"type": "speech_started"
}
```

#### `speech_stopped`

Signals that the current candidate turn has ended.

```json
{
	"type": "speech_stopped"
}
```

#### `state_update`

Provides interview progress updates.

```json
{
	"type": "state_update",
	"phase": "interview",
	"block_idx": 2,
	"question_idx": 1,
	"current_question": "..."
}
```

#### `done`

Interview finished.

```json
{
	"type": "done"
}
```

#### `error`

Error payload.

```json
{
	"type": "error",
	"message": "..."
}
```

---

## Data storage

### 1. Google Sheets

Two worksheets are used.

#### `users`

| Column | Meaning |
|---|---|
| `id` | Internal row-level user ID |
| `telegram_id` | Telegram user ID or a deterministic numeric identifier used by the web flow |
| `name` | Telegram display name or, in web mode, the candidate email |
| `created_at` | UTC timestamp |

#### `interviews`

| Column | Meaning |
|---|---|
| `id` | Internal row ID |
| `user_id` | Reference to `users.id` |
| `block_name` | Interview block name |
| `question` | Exact question text |
| `dialogue` | Full dialogue for the completed question |
| `completed_at` | UTC timestamp |

### 2. SQLite session database

Web mode stores live session state in `sessions.db`.

Tracked fields include:

- session ID
- email
- current block index
- current question index
- current question history
- follow-up count
- created/completed timestamps
- current phase

This storage is used by the realtime web flow to keep interview state on the
server side.

---

## Evaluation behavior

### Shared high-level rules

- The AI interviews in Russian.
- The AI is not supposed to provide direct answers or hints.
- If the candidate asks for a rephrase, the system may restate the question
	without giving away the answer.
- Each completed question is saved with its own dialogue transcript.

### Soft questions

For soft-skill questions, an answer is considered sufficient when it is:

- detailed enough
- relevant to the question
- not overly superficial

If it is too short or vague, the AI asks a neutral follow-up.

### Technical questions

For technical questions, an answer is considered sufficient when:

- it is correct,
- close to correct, or
- the candidate is clearly stuck and further attempts are unlikely to help

If the candidate is reasoning in the right direction but has not finished yet,
the AI may ask a guiding follow-up question without revealing the answer.

### Warm-up small talk

The web realtime flow begins with a brief small-talk phase. Its purpose is to:

- greet the candidate
- reduce tension
- create a friendlier start before the formal interview

After 1–2 exchanges, the AI starts the main interview.

---

## Troubleshooting

### The web app opens, but results are not saved

Most likely Google Sheets credentials or spreadsheet access are missing.

The web app is designed to keep running without Sheets, but it logs a warning
and skips persistence.

### The Telegram bot exits on startup

Check that all of the following are set correctly:

- `BOT_TOKEN`
- `OPENAI_API_KEY`
- `GOOGLE_SHEETS_ID`
- `GOOGLE_SHEETS_CREDENTIALS_FILE` or `GOOGLE_SHEETS_CREDENTIALS_JSON`

### The browser cannot start the interview

Check:

- microphone permission
- valid OpenAI API key
- access to the configured realtime model
- that `uvicorn app:app --reload` is running

### Realtime connection fails

Typical causes:

- invalid `OPENAI_API_KEY`
- missing access to `REALTIME_MODEL`
- outbound WebSocket/network restrictions

### Speech recognition quality is poor

Try:

- a quieter room
- a better microphone
- avoiding simultaneous AI playback and speaking

---

## Known limitations

- The interview content is hard-coded in `questions.py`.
- The interview language is currently Russian only.
- The browser UI is intentionally simple and does not include admin tooling.
- FastAPI docs are disabled.
- Session state is stored server-side for web mode, but there is no public
	resume endpoint exposed to the browser client.
- The Telegram bot is voice-oriented; non-voice replies during an interview are
	redirected back to voice usage.

---

## License

MIT
