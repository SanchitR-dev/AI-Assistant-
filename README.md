# Rimu — Multilingual AI Partner (Flask)

Rimu is a local-first, multilingual AI partner with hands-free voice, opt-in exam/interview modes, and a built-in math solver up to 12th grade.

![Rimu demo](static/images/demo.gif)

Highlights
- Hands-free voice: wake word + auto-send, continuous listening, chime, TTS
- Mixed-language replies: English, Hindi/Marathi (Devanagari), Japanese
- Modes: Daily, Exam (explicit opt-in with scoring), Interview
- Math: Deterministic solver (SymPy when available; safe arithmetic fallback)
- UI: Mobile responsive; listening indicator, assistant emoji; custom logo route
- Backend: Flask + Ollama (OpenAI optional fallback)

Setup
1) Create and activate a venv, then install deps:

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

2) (Optional) Create `.env`:

```text
OPENAI_API_KEY=sk-...
OLLAMA_URL=http://localhost:11434
FLASK_SECRET=some-secret
```

3) Run:

```powershell
python app.py
```

Open http://127.0.0.1:5000 and click the floating button.

Desktop companion (optional)
- File: `desktop_assistant.py` (PyQt6). Talks to the same `/chat` backend.

Notes
- Exam UI and scoring appear only when Mode = Exam.
- Rimu is not an anime/character persona; avoids greeting spam and self-intro.
- If SymPy is installed, advanced math (algebra, trig, derivatives, integrals, limits) is supported; otherwise arithmetic works.

LinkedIn blurb

Built a multilingual AI partner, Rimu — hands-free voice (wake word + auto-send), mixed-language replies, opt-in exam/interview modes, and a math solver up to 12th grade with steps. Local Flask + Ollama (OpenAI optional). Mobile-ready UI with listening indicator and chime.

Repo: https://github.com/SanchitR-dev/AI-Assistant-

#AI #Ollama #Flask #WebSpeechAPI #VoiceAI #SymPy #OpenSource #EdTech
