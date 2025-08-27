"""
Rimu Desktop Assistant

PyQt6-based desktop assistant that talks to the local Flask backend (/chat),
keeps lightweight user memory in SQLite, and pops up a tiny always-on-top window.

Requirements (install if needed):
  - PyQt6
  - requests

Optional (future):
  - porcupine (wake word)
  - pyautogui (automation)
  - speech-to-text (vosk/whisper)
"""

from __future__ import annotations

import sys
import argparse
import time
import sqlite3
from datetime import datetime
from typing import Optional, Dict, Any

import requests
import json
import os
import subprocess
import webbrowser
from urllib.parse import quote as urlquote

try:
    from PyQt6.QtWidgets import (
        QApplication,
        QMainWindow,
        QLabel,
        QVBoxLayout,
        QWidget,
    )
    from PyQt6.QtCore import Qt, QThread, pyqtSignal
    from PyQt6.QtGui import QFont
except Exception as e:
    print("PyQt6 is required to run the desktop assistant. Install with: pip install PyQt6")
    raise


# --- Part 1: The AI Brain (Flask backend client) ---

class AI_API_Client:
    """Handles communication with the Flask backend (the AI's brain)."""

    def __init__(self, base_url: str = "http://127.0.0.1:5000"):
        self.base_url = base_url.rstrip('/')

    def send_message(self, message: str, user_id: str = "default_user", debug: bool = False) -> Dict[str, Any]:
        """Sends a message to the /chat endpoint and returns JSON.

        Returns a dict with at least keys: reply, language, corrections (may be empty), and optionally debug.
        On error, returns a minimal fallback shape.
        """
        url = f"{self.base_url}/chat"
        body = {
            "message": message,
            "user_id": user_id,
            "debug": bool(debug),
        }
        headers = {"Content-Type": "application/json; charset=utf-8"}
        try:
            r = requests.post(url, headers=headers, data=json.dumps(body), timeout=30)
            r.raise_for_status()
            data = r.json()
            # Normalize keys
            reply = data.get("reply") or data.get("response") or ""
            language = data.get("language") or "en"
            out: Dict[str, Any] = {
                "reply": reply,
                "language": language,
                "corrections": data.get("corrections", ""),
            }
            if debug and isinstance(data.get("debug"), dict):
                out["debug"] = data["debug"]
            if "action" in data:
                out["action"] = data["action"]
            return out
        except Exception as e:
            return {
                "reply": f"(offline) I couldn't reach the AI server. {e}",
                "language": "en",
                "corrections": "",
            }


# --- Part 2: The Memory (SQLite) ---

class DatabaseManager:
    """Manages the SQLite database for the AI's memory."""

    def __init__(self, db_file: str = "user_data.db"):
        self.db_file = db_file
        self.conn = sqlite3.connect(self.db_file, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS user_habits (
                user_id TEXT NOT NULL,
                habit_name TEXT NOT NULL,
                daily_goal INTEGER DEFAULT 0,
                current_progress INTEGER DEFAULT 0,
                last_updated TEXT,
                PRIMARY KEY (user_id, habit_name)
            )
            """
        )
        self.conn.commit()

    def get_user_habit(self, user_id: str, habit_name: str) -> Dict[str, Any]:
        cur = self.conn.cursor()
        cur.execute(
            "SELECT user_id, habit_name, daily_goal, current_progress, last_updated FROM user_habits WHERE user_id=? AND habit_name=?",
            (user_id, habit_name),
        )
        row = cur.fetchone()
        if not row:
            return {
                "user_id": user_id,
                "habit_name": habit_name,
                "daily_goal": 0,
                "current_progress": 0,
                "last_updated": None,
            }
        return dict(row)

    def update_user_habit(
        self, user_id: str, habit_name: str, progress: int, goal: Optional[int] = None
    ) -> None:
        now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
        # Upsert logic: check existence first to avoid complex ON CONFLICT cases with optional goal
        existing = self.get_user_habit(user_id, habit_name)
        cur = self.conn.cursor()
        if existing["last_updated"] is None:  # not found
            cur.execute(
                """
                INSERT INTO user_habits (user_id, habit_name, daily_goal, current_progress, last_updated)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, habit_name, int(goal or 0), int(progress), now),
            )
        else:
            if goal is None:
                cur.execute(
                    """
                    UPDATE user_habits
                    SET current_progress = ?, last_updated = ?
                    WHERE user_id = ? AND habit_name = ?
                    """,
                    (int(progress), now, user_id, habit_name),
                )
            else:
                cur.execute(
                    """
                    UPDATE user_habits
                    SET daily_goal = ?, current_progress = ?, last_updated = ?
                    WHERE user_id = ? AND habit_name = ?
                    """,
                    (int(goal), int(progress), now, user_id, habit_name),
                )
        self.conn.commit()


# --- Part 3: The AI's "Face" (Desktop Frontend) ---

class DesktopAssistantWindow(QMainWindow):
    """The GUI window for the assistant that hovers on the desktop."""

    def __init__(self):
        super().__init__()
        # Window chrome and behavior
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumWidth(360)
        self.setMinimumHeight(120)
        self._build_ui()
        self.hide()  # hidden until wake word triggers

    def _build_ui(self) -> None:
        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(16, 16, 16, 16)

        self.label = QLabel("Hi! I'm Rimu.")
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.label.setStyleSheet(
            """
            QLabel {
                color: #ffffff;
                background-color: rgba(20, 20, 20, 200);
                border-radius: 12px;
                padding: 12px;
                font-size: 14px;
            }
            """
        )
        font = QFont()
        font.setPointSize(11)
        self.label.setFont(font)

        layout.addWidget(self.label)
        self.setCentralWidget(container)

    def show_message(self, text: str) -> None:
        self.label.setText(text)
        self.adjustSize()
        self.show()

    def listen_for_input(self) -> Optional[str]:
        """Placeholder for STT in the future."""
        return None


# --- Part 4: The AI's "Ears" (Wake Word Detection) ---

class WakeWordListener(QThread):
    """A background thread that listens for the wake word."""

    assistant_activated = pyqtSignal()

    def __init__(self, interval_seconds: int = 12, mode: str = "simulation"):
        super().__init__()
        self.interval_seconds = max(2, int(interval_seconds))
        self._running = True
        self.mode = mode
        self._porcupine = None
        self._pa = None
        self._audio_stream = None

        if self.mode == "porcupine":
            try:
                import pvporcupine  # type: ignore
                import pyaudio  # type: ignore
                access_key = os.environ.get("PICOVOICE_ACCESS_KEY")
                keyword = os.environ.get("PORCUPINE_KEYWORD", "hey computer")
                if not access_key:
                    print("[WakeWord] Missing PICOVOICE_ACCESS_KEY; falling back to simulation.")
                    self.mode = "simulation"
                else:
                    self._porcupine = pvporcupine.create(access_key=access_key, keywords=[keyword])
                    self._pa = pyaudio.PyAudio()
                    self._audio_stream = self._pa.open(
                        rate=self._porcupine.sample_rate,
                        channels=1,
                        format=pyaudio.paInt16,
                        input=True,
                        frames_per_buffer=self._porcupine.frame_length,
                    )
                    print(f"[WakeWord] Porcupine active with keyword: {keyword}")
            except Exception as e:
                print(f"[WakeWord] Porcupine init failed: {e}; falling back to simulation.")
                self.mode = "simulation"

    def run(self) -> None:
        if self.mode == "porcupine" and self._porcupine and self._audio_stream:
            print("Wake word listener started (Porcupine)...")
            import struct  # local import
            while self._running:
                pcm = self._audio_stream.read(self._porcupine.frame_length, exception_on_overflow=False)
                pcm = struct.unpack_from("h" * self._porcupine.frame_length, pcm)
                result = self._porcupine.process(pcm)
                if result >= 0:
                    print("Wake word detected (Porcupine)!")
                    self.assistant_activated.emit()
        else:
            print("Wake word listener started (simulation)...")
            while self._running:
                time.sleep(self.interval_seconds)
                print("Wake word detected (simulation)!")
                self.assistant_activated.emit()

    def stop(self) -> None:
        self._running = False
        try:
            if self._audio_stream is not None:
                self._audio_stream.stop_stream()
                self._audio_stream.close()
            if self._pa is not None:
                self._pa.terminate()
            if self._porcupine is not None:
                self._porcupine.delete()
        except Exception:
            pass


# --- Part 5: The AI's "Hands" (System Automation) ---

class ActionExecutor:
    """Executes actions on the user's computer based on AI instructions."""

    def execute(self, action_data: Dict[str, Any]) -> None:
        action_type = (action_data or {}).get("action")
        if not action_type:
            return
        print(f"Executing action: {action_type}")
        # TODO: Implement concrete actions if your backend returns them.
        if action_type == "send_email":
            # Expected schema: { action: 'send_email', params: { to, subject, body } }
            params = action_data.get("params", {})
            to_addr = params.get("to") or ""
            subject = params.get("subject") or ""
            body = params.get("body") or ""
            if to_addr:
                mailto = f"mailto:{to_addr}?subject={urlquote(subject)}&body={urlquote(body)}"
                webbrowser.open(mailto)
            else:
                print("[Action] Missing 'to' for send_email")
        elif action_type == "open_application":
            # Expected schema: { action: 'open_application', params: { path, args: [...] } }
            params = action_data.get("params", {})
            path = params.get("path")
            args = params.get("args") or []
            try:
                if path:
                    if isinstance(args, list) and args:
                        subprocess.Popen([path, *args], shell=False)
                    else:
                        subprocess.Popen([path], shell=False)
                else:
                    print("[Action] Missing 'path' for open_application")
            except Exception as e:
                print(f"[Action] Failed to open application: {e}")
        elif action_type == "control_mouse_keyboard":
            # Expected schema: { action: 'control_mouse_keyboard', params: { op: 'move'|'click'|'type', x, y, text } }
            params = action_data.get("params", {})
            try:
                import pyautogui  # type: ignore
            except Exception:
                print("[Action] pyautogui not installed")
                return
            op = params.get("op")
            if op == "move":
                x = int(params.get("x", 0))
                y = int(params.get("y", 0))
                pyautogui.moveTo(x, y, duration=0.2)
            elif op == "click":
                pyautogui.click()
            elif op == "type":
                text = params.get("text", "")
                pyautogui.typewrite(text)
            else:
                print("[Action] Unknown op for control_mouse_keyboard")


# --- Part 6: Optional STT (Vosk) ---

class SpeechTranscriber:
    """Offline STT using Vosk if available. Requires a Vosk model on disk.

    Set VOSK_MODEL_PATH to the model directory (e.g., small en-us or a Hindi model).
    """

    def __init__(self) -> None:
        self.available = False
        self._vosk = None
        self._sd = None
        self._model = None
        try:
            import vosk  # type: ignore
            import sounddevice as sd  # type: ignore
            model_path = os.environ.get("VOSK_MODEL_PATH")
            if model_path and os.path.isdir(model_path):
                self._model = vosk.Model(model_path)
                self._vosk = vosk
                self._sd = sd
                self.available = True
                print(f"[STT] Vosk model loaded from {model_path}")
            else:
                print("[STT] Set VOSK_MODEL_PATH to a local Vosk model directory to enable STT")
        except Exception as e:
            print(f"[STT] Vosk not available: {e}")

    def transcribe(self, seconds: int = 5, samplerate: int = 16000) -> Optional[str]:
        if not self.available:
            return None
        try:
            rec = self._vosk.KaldiRecognizer(self._model, samplerate)
            with self._sd.InputStream(samplerate=samplerate, channels=1, dtype='int16') as stream:
                start = time.time()
                while time.time() - start < seconds:
                    data, _ = stream.read(samplerate // 10)
                    if rec.AcceptWaveform(data):
                        pass
                result = json.loads(rec.FinalResult())
                return (result.get("text") or "").strip() or None
        except Exception as e:
            print(f"[STT] Transcription error: {e}")
            return None


# --- Main Application Logic ---

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rimu Desktop Assistant")
    parser.add_argument("--base-url", default="http://127.0.0.1:5000", help="Flask backend base URL")
    parser.add_argument("--wake-interval", type=int, default=10, help="Wake-word simulation interval in seconds")
    parser.add_argument("--show", action="store_true", help="Show window immediately and send a hello ping")
    args = parser.parse_args(argv)

    app = QApplication(sys.argv)

    ai_client = AI_API_Client(base_url=args.base_url)
    db_manager = DatabaseManager()
    action_executor = ActionExecutor()
    gui = DesktopAssistantWindow()
    stt = SpeechTranscriber() if os.environ.get("ENABLE_STT", "0") in ("1", "true", "True") else None

    def on_assistant_activated() -> None:
        print("Assistant activated! Showing GUI and listening...")
        gui.show_message("Did you call me?")
        # Example: send a canned ping to the AI
        user_text = None
        if stt and stt.available:
            gui.show_message("Listening… (STT)")
            user_text = stt.transcribe(seconds=5)
        if not user_text:
            user_text = "Hello Rimu, are you there?"
        resp = ai_client.send_message(user_text, user_id="local_user")
        txt = resp.get("reply", "(no reply)")
        gui.show_message(txt)
        # If your backend returns an action: action_executor.execute(resp.get('action', {}))
        if isinstance(resp.get("action"), dict):
            action_executor.execute(resp["action"])

    wake_listener = WakeWordListener(interval_seconds=args.wake_interval, mode=os.environ.get("WAKE_MODE", "simulation"))
    wake_listener.assistant_activated.connect(on_assistant_activated)
    wake_listener.start()

    print(f"Rimu Desktop Assistant running. Backend: {args.base_url}. Say the wake word (simulation every ~{args.wake_interval}s).")

    if args.show:
        # Show immediately for testing and send a hello ping
        gui.show_message("Rimu is ready ✨")
        resp = ai_client.send_message("Hello from desktop!", user_id="local_user")
        gui.show_message(resp.get("reply", "(no reply)"))
    try:
        code = app.exec()
    finally:
        wake_listener.stop()
        wake_listener.wait(2000)
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
