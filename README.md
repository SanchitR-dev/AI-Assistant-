# Rimu — Multilingual AI Assistant (Flask)

This is a small Flask web app implementing "Rimu", a multilingual AI assistant with three modes: Exam, Interview and Daily Chat. The UI includes a floating circular AI hover button that opens a chatbox.

Features
- Automatic language detection and replies in same language
- Grammar/spelling corrections with friendly explanations
- Three modes: Exam, Interview, Daily Chat
- Modular files: `app.py`, `templates/index.html`, `static/style.css`, `static/script.js`

Setup
1. Create a Python virtual environment and activate it.

   On Windows PowerShell:

   ```powershell
   python -m venv .venv; .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. (Optional) Create a `.env` file in the project root with your OpenAI API key:

   ```text
   OPENAI_API_KEY=sk-...your key...
   FLASK_SECRET=some-secret
   ```

3. Run the app:

   ```powershell
   python app.py
   ```

Notes
- If `OPENAI_API_KEY` is not provided the backend returns a simple placeholder response. Provide a key to enable full assistant behavior.
- The language detection uses `langdetect` if available, else a small script based fallback for Devanagari and Japanese scripts.

Next steps / improvements
- Improve frontend styling and message threading.
- Add persistent user sessions, authentication and conversation history storage.
- Add unit tests for backend endpoints.
