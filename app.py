import os
import json
import re
import ast
from flask import Flask, render_template, request, jsonify, session
from flask import send_from_directory
import requests

try:
    import language_tool_python
except Exception:
    language_tool_python = None
from dotenv import load_dotenv

# Optional math engine (SymPy) for accurate 12th-grade math
try:
    import sympy as sp
except Exception:
    sp = None

load_dotenv()

app = Flask(__name__, static_folder='static', template_folder='templates')
# Ensure JSON uses UTF-8 and does not escape non-ASCII (for emojis and non-Latin text)
app.config['JSON_AS_ASCII'] = False
app.secret_key = os.environ.get('FLASK_SECRET', 'rimu-secret-please-change')

OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY')

try:
    import openai
    if OPENAI_API_KEY:
        openai.api_key = OPENAI_API_KEY
except Exception:
    openai = None

try:
    from langdetect import detect, detect_langs
except Exception:
    detect = None
    detect_langs = None


def detect_language(text):
    # Heuristics first: Prioritize reliable script detection
    # Devanagari (Hindi/Marathi): \u0900-\u097F
    if any('\u0900' <= ch <= '\u097F' for ch in text):
        return 'hi'  # Returns 'hi' for both Hindi and Marathi
    # Japanese Hiragana/Katakana
    if any('\u3040' <= ch <= '\u30FF' for ch in text):
        return 'ja'

    # If heuristics don't match, then try the langdetect library
    if detect:
        try:
            return detect(text)
        except Exception:
            pass

    if detect_langs:
        try:
            probs = detect_langs(text)
            if probs:
                return probs[0].lang
        except Exception:
            pass
            
    # Default to English if all else fails
    return 'en'


def sanitize_reply(text: str) -> str:
    """Remove redundant greetings and name prompts like 'Hey there', 'What's your name?', or 'I'm Rimu'."""
    if not text:
        return text
    lines = (text or '').splitlines()
    keep = []
    for ln in lines:
        low = ln.strip().lower()
        if not low:
            # keep intentional blank lines minimally
            keep.append(ln)
            continue
        if low.startswith(('hey', 'hello', 'hi', 'greetings')):
            continue
        if low.startswith(("it's a pleasure", 'nice to meet you')):
            continue
        if "what's your name" in low or 'what is your name' in low:
            continue
        if low.startswith("i'm rimu") or low.startswith('i am rimu'):
            continue
        # Avoid repeating the app motto in replies
        if low == 'i am your partner.':
            continue
        keep.append(ln)
    cleaned = "\n".join([k for k in keep if k is not None])
    return cleaned.strip() or text


def try_solve_math(text: str):
    """Best-effort math detection and solving using SymPy (if available).
    Supports basic arithmetic, algebraic equations (solve for x),
    simplification, differentiation, integration, limits, and trigonometry.
    Returns None if not confident it's a math query or SymPy unavailable.
    """
    # Fallback arithmetic solver when SymPy is unavailable
    def safe_eval_arith(expr: str):
        try:
            tree = ast.parse(expr, mode='eval')
        except Exception:
            return None
        allowed_nodes = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Num, ast.Constant, ast.Pow, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.FloorDiv, ast.USub, ast.UAdd, ast.Load, ast.Call, ast.Name)
        # Disallow function calls and names in fallback
        class Checker(ast.NodeVisitor):
            ok = True
            def generic_visit(self, node):
                if not isinstance(node, allowed_nodes):
                    self.ok = False
                    return
                if isinstance(node, ast.Call) or isinstance(node, ast.Name):
                    self.ok = False
                    return
                super().generic_visit(node)
        c = Checker(); c.visit(tree)
        if not c.ok:
            return None
        def eval_node(node):
            if isinstance(node, ast.Expression):
                return eval_node(node.body)
            if isinstance(node, ast.Num):
                v = node.n
                if isinstance(v, bool):
                    return None
                if isinstance(v, (int, float)):
                    return float(v)
                return None
            if hasattr(ast, 'Constant') and isinstance(node, ast.Constant):
                v = node.value
                if isinstance(v, bool):
                    return None
                if isinstance(v, (int, float)):
                    return float(v)
                return None
            if isinstance(node, ast.UnaryOp):
                val = eval_node(node.operand)
                if val is None: return None
                if isinstance(node.op, ast.UAdd): return +val
                if isinstance(node.op, ast.USub): return -val
                return None
            if isinstance(node, ast.BinOp):
                left = eval_node(node.left); right = eval_node(node.right)
                if left is None or right is None: return None
                if isinstance(node.op, ast.Add): return left + right
                if isinstance(node.op, ast.Sub): return left - right
                if isinstance(node.op, ast.Mult): return left * right
                if isinstance(node.op, ast.Div): return left / right
                if isinstance(node.op, ast.FloorDiv): return left // right
                if isinstance(node.op, ast.Mod): return left % right
                if isinstance(node.op, ast.Pow): return left ** right
                return None
            return None
        try:
            return eval_node(tree)
        except Exception:
            return None

    # Normalize common natural-language operators before SymPy or fallback
    raw_in = (text or '').strip()
    tl = raw_in.lower()
    norm = tl
    # Replace words/phrases with operators
    norm = re.sub(r"\b(divided\s+by|over)\b", "/", norm)
    norm = re.sub(r"\b(times|into|multiplied\s+by|multiply\s+by|x)\b", "*", norm)
    norm = re.sub(r"\b(plus|add|added\s+to)\b", "+", norm)
    norm = re.sub(r"\b(minus|subtract(?:ed)?\s+by|less)\b", "-", norm)
    norm = re.sub(r"\b(to\s+the\s+power\s+of|power\s+of|power|raised\s+to)\b", "**", norm)
    norm = re.sub(r"\bsquare\s+root\s+of\b", "sqrt ", norm)
    # Remove filler words
    norm = re.sub(r"\b(of|the|and)\b", " ", norm)
    # Collapse multiple spaces
    norm = re.sub(r"\s+", " ", norm).strip()
    # Fix number x number pattern (e.g., 4 x 4 -> 4 * 4)
    norm = re.sub(r"(\d+)\s*[xX]\s*(\d+)", r"\1 * \2", norm)
    # Keep a math-like copy for engines
    raw_expr = norm.replace('^', '**')

    if sp is None:
        # Support only pure arithmetic safely if SymPy missing
        if not raw_expr:
            return None
        # Allow digits, operators, decimal, spaces, and parentheses after normalization
        if re.fullmatch(r"[\d\s+\-*/().%**]+", raw_expr.replace('**','^')) is None:
            return None
        val = safe_eval_arith(raw_expr)
        if val is None:
            return None
        # Normalize to int when appropriate
        if isinstance(val, float) and val.is_integer():
            val = int(val)
        return f"Result: {val}"
    t = (text or '').strip()
    if not t:
        return None
    # Heuristic: look for mathy signals
    math_signals = ['+', '-', '*', '/', '^', '=', 'integrate', 'differentiate', 'derivative', 'limit', 'solve', 'simplify', 'sin', 'cos', 'tan', 'log', 'ln', 'sqrt']
    tl = t.lower()
    if not any(sig in tl for sig in math_signals):
        return None
    # Prepare sympy environment
    x, y, z = sp.symbols('x y z')
    allowed = {
        'x': x, 'y': y, 'z': z,
        'sin': sp.sin, 'cos': sp.cos, 'tan': sp.tan,
        'asin': sp.asin, 'acos': sp.acos, 'atan': sp.atan,
        'log': sp.log, 'ln': sp.log, 'exp': sp.exp, 'sqrt': sp.sqrt,
        'pi': sp.pi, 'e': sp.E,
        'limit': sp.limit,
    }
    expr_text = raw_expr or t.replace('^', '**')

    def fmt(val):
        try:
            if sp is not None and hasattr(sp, 'sstr'):
                return sp.sstr(val)
            return str(val)
        except Exception:
            return str(val)

    try:
        # Equation solve: e.g., solve x^2=9 or 2x+3=0
        if '=' in expr_text and not any(w in tl for w in ('limit', 'derivative', 'differentiate', 'integrate')):
            parts = expr_text.split('=')
            if len(parts) == 2:
                lhs = sp.sympify(parts[0], locals=allowed)
                rhs = sp.sympify(parts[1], locals=allowed)
                sol = sp.solve(sp.Eq(lhs, rhs))
                return f"Solution: {fmt(sol)}"
        # Derivative: keywords
        if 'differentiate' in tl or 'derivative' in tl or tl.startswith('d/dx'):
            # crude parse: look for after ':' or of
            target = expr_text
            for sep in [':', 'of']:
                if sep in tl:
                    target = expr_text.lower().split(sep, 1)[1]
                    break
            fx = sp.sympify(target, locals=allowed)
            d = sp.diff(fx, x)
            return f"d/dx {fmt(fx)} = {fmt(d)}"
        # Integral
        if 'integrate' in tl or '∫' in t:
            target = expr_text
            for sep in [':', 'of']:
                if sep in tl:
                    target = expr_text.lower().split(sep, 1)[1]
                    break
            fx = sp.sympify(target, locals=allowed)
            I = sp.integrate(fx, x)
            return f"∫ {fmt(fx)} dx = {fmt(I)} + C"
        # Limit
        if 'limit' in tl:
            # Expected pattern: limit expression as x->a
            m = re.search(r"limit\s+(.+?)\s+as\s+x\s*[-]>\s*([^\s]+)", tl)
            if m:
                expr_raw = (m.group(1) or '').strip()
                a_raw = (m.group(2) or '').strip()
                fx = sp.sympify(expr_raw, locals=allowed)
                a = sp.sympify(a_raw, locals=allowed)
                L = sp.limit(fx, x, a)
                return f"lim (x→{fmt(a)}) {fmt(fx)} = {fmt(L)}"
        # Otherwise: try to evaluate/simplify arithmetic or algebraic expression
        expr = sp.sympify(expr_text, locals=allowed)
        simplified = sp.simplify(expr)
        # If purely numeric, also evaluate to float
        val = None
        try:
            val = float(simplified.evalf())
        except Exception:
            pass
        if val is not None and ('x' not in str(simplified)):
            return f"Result: {val} (exact: {fmt(sp.nsimplify(val)) if val == val else fmt(simplified)})"
        return f"Simplified: {fmt(simplified)}"
    except Exception:
        return None


def call_openai_chat_system(messages, temperature=0.6, model='gpt-3.5-turbo'):
    if openai is None or OPENAI_API_KEY is None:
        return None
    try:
        resp = openai.ChatCompletion.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=800,
        )
        return resp['choices'][0]['message']['content']
    except Exception as e:
        print('OpenAI error:', e)
        return None


@app.route('/chat', methods=['POST'])
def chat_ollama():
    """New endpoint: correct text (optional), send to Ollama local server, return response."""
    resp = None  # ensure it's defined for later exception handling
    # Robust JSON decoding to handle clients that send UTF-16/UTF-8 with BOM
    raw = request.get_data(cache=False) or b''
    data = {}
    if raw:
        decoded = None
        try:
            # Detect BOMs
            if raw.startswith(b'\xff\xfe') or raw.startswith(b'\xfe\xff'):
                decoded = raw.decode('utf-16')
            elif raw.startswith(b'\xef\xbb\xbf'):
                decoded = raw.decode('utf-8-sig')
            else:
                decoded = raw.decode('utf-8')
        except Exception:
            try:
                decoded = raw.decode('utf-16')
            except Exception:
                try:
                    decoded = raw.decode('latin-1')
                except Exception:
                    decoded = ''
        if decoded:
            try:
                data = json.loads(decoded)
            except Exception:
                # fallback to Flask parser if our manual parse fails
                data = request.get_json(force=True, silent=True) or {}
    else:
        data = request.get_json(force=True, silent=True) or {}
    text = data.get('message', '').strip()
    model = data.get('model', 'rimu')
    req_mode = (data.get('mode') or 'daily').strip().lower()
    # Safety toggle: only emit action payloads when explicitly allowed, or when a desktop user_id is present
    allow_actions = bool(data.get('allow_actions', 'user_id' in data))
    if not text:
        return jsonify({'error': 'Empty message'}), 400

    corrected = text
    corrections = ''
    # detect language and map to LanguageTool codes
    # Optional override from request body
    req_lang = (data.get('language') or data.get('lang') or '').strip().lower()
    debug_flag = bool(data.get('debug'))
    detected_lang = detect_language(text) or 'en'
    # Normalize to supported set for UI/return: en, hi, mr, ja (fallback to en)
    lang_code = (req_lang[:2] if req_lang in ('en', 'hi', 'mr', 'ja') else (detected_lang or 'en')[:2])
    # Heuristic overrides by script/keywords for Devanagari (Hindi vs Marathi)
    # Perform script detection on the ORIGINAL text first
    has_devanagari = any('\u0900' <= ch <= '\u097F' for ch in text)
    has_japanese = any('\u3040' <= ch <= '\u30FF' for ch in text) or any('\u4E00' <= ch <= '\u9FFF' for ch in text)
    # Use a lowercased version ONLY for keyword matching
    t_lower = text.strip().lower()
    if has_japanese:
        lang_code = 'ja'
    elif has_devanagari:
        mr_keywords = ['नमस्कार', 'कसे', 'आहात', 'काय', 'तुम्ही', 'आज', 'मराठी', 'आहेस', 'छान', 'हो']
        hi_keywords = ['नमस्ते', 'कैसे', 'आप', 'हैं', 'क्या', 'ठीक', 'हूँ', 'हूं', 'है', 'जी']
        # Match keywords against the lowercased text
        if any(k in t_lower for k in mr_keywords):
            lang_code = 'mr'
        elif any(k in t_lower for k in hi_keywords):
            lang_code = 'hi'
        else:
            lang_code = 'hi'
    # Ensure script hints cannot end up as English
    if has_devanagari and lang_code == 'en':
        lang_code = 'hi'
    if has_japanese and lang_code != 'ja':
        lang_code = 'ja'
    if lang_code not in ('en', 'hi', 'mr', 'ja'):
        lang_code = 'en'
    # Debug log to help verify detection in dev
    try:
        print(f"[Rimu] detect_language='{detected_lang}', override='{req_lang}', devanagari={has_devanagari}, japanese={has_japanese}, final='{lang_code}'")
    except Exception:
        pass

    lt_code = 'en'
    if lang_code == 'hi':
        lt_code = 'hi'
    elif lang_code == 'mr':
        lt_code = 'mr'
    elif lang_code == 'ja':
        lt_code = 'ja'
    elif lang_code == 'en':
        lt_code = 'en'

    # grammar correction using language_tool_python (if available)
    if language_tool_python:
        try:
            # language_tool_python may not support all locales; fallback to 'en'
            try:
                tool = language_tool_python.LanguageTool(lt_code)
            except Exception:
                tool = language_tool_python.LanguageTool('en')
                lt_code = 'en'
            matches = tool.check(text)
            corrected = language_tool_python.utils.correct(text, matches)
            if corrected != text:
                corrections = corrected
        except Exception as e:
            print('LanguageTool error:', e)

    # Simple intent parser to emit action JSON for the desktop assistant
    def parse_intent(message: str):
        try:
            t = (message or '').strip()
            tl = t.lower()
            # Multilingual open keywords
            open_words = ['open', 'खोलो', 'खुला', 'उघडा', '開始', '開いて', '開けて', '起動して']
            # Send email: "send email to user@example.com subject: Hello body: How are you"
            m = re.search(r"send\s+(?:an?\s+)?email\s+to\s+([^\s,;]+)", tl, re.IGNORECASE)
            if m:
                to_addr = m.group(1)
                subj = ''
                body = ''
                ms = re.search(r"subject\s*[:=]\s*([\s\S]+?)(?:\n|\r| body[:=]|$)", t, re.IGNORECASE)
                if ms:
                    subj = ms.group(1).strip().strip('"\'“”')
                mb = re.search(r"body\s*[:=]\s*([\s\S]+)$", t, re.IGNORECASE)
                if mb:
                    body = mb.group(1).strip().strip('"\'“”')
                return {"action": "send_email", "params": {"to": to_addr, "subject": subj, "body": body}}

            # Open application shortcuts
            if any(w in tl for w in open_words):
                # open website URL
                urlm = re.search(r"open\s+(https?://[^\s]+|www\.[^\s]+)", t, re.IGNORECASE)
                if urlm:
                    url = urlm.group(1)
                    return {"action": "open_application", "params": {"path": "chrome.exe", "args": [url]}}
                if 'notepad' in tl or 'メモ帳' in t or 'memo' in tl:
                    return {"action": "open_application", "params": {"path": "notepad.exe"}}
                if 'calculator' in tl or re.search(r"\bcalc\b", tl):
                    return {"action": "open_application", "params": {"path": "calc.exe"}}
                if 'chrome' in tl or 'クローム' in t:
                    return {"action": "open_application", "params": {"path": "chrome.exe"}}
                if 'vscode' in tl or 'visual studio code' in tl:
                    return {"action": "open_application", "params": {"path": "Code.exe"}}

            # Simple desktop control
            tm = re.search(r"type\s+(.+)$", t, re.IGNORECASE)
            if tm:
                return {"action": "control_mouse_keyboard", "params": {"op": "type", "text": tm.group(1)}}
            if re.search(r"\bclick\b", tl):
                return {"action": "control_mouse_keyboard", "params": {"op": "click"}}
            mm = re.search(r"move\s+mouse\s+to\s*(\d+)\s*,\s*(\d+)", tl)
            if mm:
                return {"action": "control_mouse_keyboard", "params": {"op": "move", "x": int(mm.group(1)), "y": int(mm.group(2))}}
        except Exception:
            pass
        return None

    action_payload = parse_intent(text)
    if not allow_actions:
        action_payload = None

    # Math fast-path: if it's a math query we can solve reliably, return directly
    math_answer = try_solve_math(text)
    if math_answer:
        base = {'reply': math_answer, 'response': math_answer, 'corrections': corrections, 'language': lang_code, 'math': True}
        if action_payload:
            base['action'] = action_payload
        return jsonify(base)

    # Exam mode: detect start/stop and maintain minimal session state
    exam = session.get('exam') or None
    # If current request mode is not 'exam', clear any lingering exam state
    if req_mode != 'exam' and exam:
        exam = None
        session['exam'] = None
    # Stop exam command
    if re.search(r"\b(stop|end) (?:my )?exam\b", text, re.IGNORECASE):
        exam = None
        session['exam'] = None
    # Start exam triggers (only when explicitly in exam mode)
    if req_mode == 'exam' and exam is None:
        m_exam = re.search(r"\b(?:take|start|begin) (?:my )?exam (?:on|about)?\s*(?:topic(?: of)?\s*)?(.+)$", text, re.IGNORECASE)
        if not m_exam:
            m_exam = re.search(r"\b(?:quiz|test) (?:me )?(?:on|about)\s+(.+)$", text, re.IGNORECASE)
        if m_exam:
            topic = m_exam.group(1).strip().strip('\"\'“”!.?')
            exam = {'active': True, 'topic': topic, 'q_index': 1, 'total': 5}
            session['exam'] = exam

    # Send to Ollama local HTTP API
    ollama_url = os.environ.get('OLLAMA_URL', 'http://localhost:11434')
    try:
        # Strong instruction so the model replies in the detected/normalized language
        lang_name = {'en': 'English', 'hi': 'Hindi', 'mr': 'Marathi', 'ja': 'Japanese'}.get(lang_code, 'English')
        sys_instr = (
            "You are Rimu, a friendly multilingual partner (not a character). Do not claim to be anime or a fictional persona."
            " Do not ask for the user's name unless they request it; avoid redundant greetings and self-introductions."
            " Reply in a conversational, mixed-language style ('Manglish' or 'Hinglish').\n\n"
            "--- Examples of the correct style ---\n"
            "User: आज dinner plan काय? dhaba-वर जाऊया!\n"
            "Assistant: Great idea! Dhaba-वर जाऊया, what do you want to eat?\n\n"
            "User: Movie night करूया, snacks आहेत!\n"
            "Assistant: Awesome! Movie night sounds fun, snacks ready आहेत! Which movie?\n"
            "-------------------------------------\n\n"
            f"Now, continue the conversation in this style. The user's target language is {lang_name} ({lang_code}). "
            "For math questions up to 12th grade (algebra, trigonometry, calculus basics), show clear steps and the final answer."
        )
        # Adjust instruction if exam mode is active or starting
        if req_mode == 'exam' and exam and exam.get('active'):
            topic = exam.get('topic')
            q_index = int(exam.get('q_index', 1))
            total = int(exam.get('total', 5))
            # If q_index == 1, kickoff; else evaluate previous answer then ask next
            if q_index == 1 and re.search(r"\b(?:take|start|begin) (?:my )?exam\b|\b(?:quiz|test) (?:me )?", text, re.IGNORECASE):
                sys_instr = (
                    f"You are Rimu, running Exam Mode on the topic '{topic}'.\n"
                    f"Ask Question {q_index} of {total} only. Keep it concise. Optionally provide 3-4 multiple-choice options. Do not reveal the answer."
                )
            else:
                next_q = min(q_index + 1, total)
                sys_instr = (
                    f"You are Rimu, running Exam Mode on the topic '{topic}'.\n"
                    f"First, briefly evaluate the user's previous answer in 1-2 lines and give a score 0-10.\n"
                    f"Then ask Question {next_q} of {total} only. Keep it concise. Do not reveal answers. If it was the last question, give a final score summary and end the exam."
                )
        final_prompt = f"{sys_instr}\n\nUser:\n{corrected}\n\nAssistant:"
        # Try multiple payload shapes to support different Ollama HTTP API versions
        candidate_payloads = [
            {"endpoint": "/api/generate", "payload": {"model": model, "prompt": final_prompt, "stream": False, "options": {"temperature": 0.2}}},
            {"endpoint": "/api/chat", "payload": {"model": model, "messages": [
                {"role": "system", "content": sys_instr},
                {"role": "user", "content": corrected}
            ], "stream": False, "options": {"temperature": 0.2}}},
            {"endpoint": "/api/generate", "payload": {"model": model, "input": final_prompt, "stream": False, "options": {"temperature": 0.2}}},
        ]

        resp = None
        last_exception = None
        selected_endpoint = None
        for cand in candidate_payloads:
            try:
                endpoint = cand["endpoint"]
                p = cand["payload"]
                print(f'Trying Ollama {endpoint} with shape: {list(p.keys())}')
                r = requests.post(
                    f"{ollama_url}{endpoint}",
                    json=p,
                    timeout=20,
                    stream=False,
                )
                if r.status_code == 200:
                    resp = r
                    selected_endpoint = endpoint
                    break
                else:
                    print(f'Ollama returned status for {endpoint} payload {list(p.keys())}: {r.status_code} -> {r.text}')
            except Exception as exc:
                print('Ollama request exception:', exc)
                last_exception = exc

        if resp is not None and resp.status_code == 200:
            # NDJSON handler: parse each JSON line and concatenate text fields
            body = (resp.text or '').strip()
            parts = []
            try:
                for line in body.splitlines():
                    line = line.strip()
                    if not line or not line.startswith('{'):
                        continue
                    obj = json.loads(line)
                    val = obj.get('response') or obj.get('content') or obj.get('text') or obj.get('output')
                    # Also support chat-style { message: { content: ... } }
                    if val is None and isinstance(obj.get('message'), dict):
                        val = obj['message'].get('content')
                    if isinstance(val, str):
                        parts.append(val)
            except Exception as e:
                return jsonify({'error': 'Failed to parse Ollama NDJSON response', 'details': str(e)}), 500

            content = ''.join(parts).strip()
            # Fallback: if no NDJSON chunks were found, try parsing the whole body as a single JSON object
            if not content:
                try:
                    obj = json.loads(body)
                    val = obj.get('response') or obj.get('content') or obj.get('text') or obj.get('output')
                    if val is None and isinstance(obj.get('message'), dict):
                        val = obj['message'].get('content')
                    if isinstance(val, str):
                        content = val.strip()
                except Exception:
                    pass
            if not content:
                return jsonify({'error': 'Ollama response format was unexpected', 'details': body[:500]}), 500

            # Language repair is disabled to allow mixed-language (Hinglish/Manglish) replies
            repair_applied = False

            # Exam bookkeeping
            exam_block = None
            if req_mode == 'exam' and exam and exam.get('active'):
                q_index = int(exam.get('q_index', 1))
                total = int(exam.get('total', 5))
                # If we just asked a question (kickoff) or moved to next, bump index unless finished
                if q_index < total:
                    exam['q_index'] = q_index + 1
                else:
                    exam['active'] = False
                session['exam'] = exam
                exam_block = {
                    'mode': 'exam',
                    'topic': exam.get('topic'),
                    'questionNo': min(q_index, total),
                    'total': total,
                    'status': 'in_progress' if exam.get('active') else 'complete'
                }

            cleaned = sanitize_reply(content)
            base = {'reply': cleaned, 'response': content, 'corrections': corrections, 'language': lang_code}
            if req_mode == 'exam' and exam_block:
                base['exam'] = exam_block
            if action_payload:
                base['action'] = action_payload
            if debug_flag:
                base['debug'] = {
                    'detected_language': detected_lang,
                    'override': req_lang,
                    'has_devanagari': has_devanagari,
                    'has_japanese': has_japanese,
                    'repair_applied': repair_applied if lang_code in ('hi','mr','ja') else False,
                    'ollama_endpoint': selected_endpoint
                }
            return jsonify(base)

        # If we reach here, no successful 200 response from Ollama
        if last_exception:
            print('Last Ollama exception:', last_exception)

        # Try OpenAI fallback if configured
        if openai is not None and OPENAI_API_KEY:
            try:
                system = build_system_prompt()
                messages = [
                    {'role': 'system', 'content': system},
                    {'role': 'user', 'content': corrected}
                ]
                ai_text = call_openai_chat_system(messages)
                if ai_text:
                    extra = {}
                    if resp is not None:
                        extra['ollama_status'] = resp.status_code
                        try:
                            extra['ollama_text'] = (resp.text[:1000])
                        except Exception:
                            pass
                    cleaned_ai = sanitize_reply(ai_text)
                    base = {'reply': cleaned_ai, 'response': ai_text, 'corrections': corrections, 'language': lang_code, 'fallback': 'openai', **extra}
                    if req_mode == 'exam' and exam and exam.get('active'):
                        base['exam'] = {
                            'mode': 'exam',
                            'topic': exam.get('topic'),
                            'questionNo': exam.get('q_index'),
                            'total': exam.get('total'),
                            'status': 'in_progress'
                        }
                    if action_payload:
                        base['action'] = action_payload
                    if debug_flag:
                        base['debug'] = {
                            'detected_language': detected_lang,
                            'override': req_lang,
                            'has_devanagari': has_devanagari,
                            'has_japanese': has_japanese
                        }
                    return jsonify(base)
            except Exception as e2:
                print('OpenAI fallback error after Ollama attempts:', e2)

        details = ''
        if resp is not None:
            details = resp.text
            code = resp.status_code
        elif last_exception:
            details = str(last_exception)
            code = 500
        else:
            details = 'No response from Ollama'
            code = 502

        # Always return a single JSON object
        return jsonify({'error': 'Ollama did not return a successful response', 'details': details}), code
    except Exception as e:
        print('Ollama error:', e)
        # If the error looks like a JSON decode issue and we have a response body, try NDJSON fallback
        try:
            # Attempt to access the last HTTP response if available via 'resp'
            body = resp.text if (resp is not None) else ''
            if 'Extra data' in str(e) and body:
                parts = []
                for ln in body.splitlines():
                    s = ln.strip()
                    if not s or not s.startswith('{'):
                        continue
                    try:
                        obj = json.loads(s)
                        val = obj.get('response') or obj.get('content') or obj.get('text') or obj.get('output')
                        if isinstance(val, str):
                            parts.append(val)
                    except Exception:
                        continue
                if parts:
                    content = '\n'.join(parts).strip()
                    cleaned2 = sanitize_reply(content)
                    base = {'reply': cleaned2, 'response': content, 'corrections': corrections, 'language': lang_code}
                    if req_mode == 'exam' and exam and exam.get('active'):
                        base['exam'] = {
                            'mode': 'exam',
                            'topic': exam.get('topic'),
                            'questionNo': exam.get('q_index'),
                            'total': exam.get('total'),
                            'status': 'in_progress'
                        }
                    if action_payload:
                        base['action'] = action_payload
                    if debug_flag:
                        base['debug'] = {
                            'detected_language': detected_lang,
                            'override': req_lang,
                            'has_devanagari': has_devanagari,
                            'has_japanese': has_japanese
                        }
                    return jsonify(base)
        except Exception:
            pass

        # Fallback: if OpenAI is configured, use it
        if openai is not None and OPENAI_API_KEY:
            try:
                system = build_system_prompt()
                messages = [
                    {'role': 'system', 'content': system},
                    {'role': 'user', 'content': corrected}
                ]
                ai_text = call_openai_chat_system(messages)
                if ai_text:
                    cleaned3 = sanitize_reply(ai_text)
                    base = {'reply': cleaned3, 'response': ai_text, 'corrections': corrections, 'language': lang_code, 'fallback': 'openai'}
                    if exam and exam.get('active'):
                        base['exam'] = {
                            'mode': 'exam',
                            'topic': exam.get('topic'),
                            'questionNo': exam.get('q_index'),
                            'total': exam.get('total'),
                            'status': 'in_progress'
                        }
                    if action_payload:
                        base['action'] = action_payload
                    if debug_flag:
                        base['debug'] = {
                            'detected_language': detected_lang,
                            'override': req_lang,
                            'has_devanagari': has_devanagari,
                            'has_japanese': has_japanese
                        }
                    return jsonify(base)
            except Exception as e2:
                print('OpenAI fallback error:', e2)
        return jsonify({'error': 'Failed to contact Ollama', 'details': str(e)}), 500


def build_system_prompt():
    return (
        "You are Rimu — a friendly multilingual AI partner. "
        "Detect the user's language automatically and reply in the same language. "
        "Correct grammar and spelling in the user's message, then briefly (1–2 sentences) explain the corrections in the same language. "
        "After that, provide your reply. Keep it concise and supportive. "
        "Support modes via 'mode': 'exam' => ask questions, evaluate answers, give a score and brief feedback; "
        "'interview' => ask interview questions and rate responses; 'daily' => casual conversation."
    )


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/rimu.jpeg')
def rimu_logo():
    """Serve the user-provided JPEG logo from project root."""
    try:
        root_dir = os.path.dirname(os.path.abspath(__file__))
        return send_from_directory(root_dir, 'rimu.jpeg')
    except Exception:
        # Fallback 404 if file is missing
        return jsonify({'error': 'logo not found'}), 404


@app.route('/favicon.ico')
def favicon():
    """Serve a favicon to avoid 404s (reuses rimu.jpeg)."""
    try:
        root_dir = os.path.dirname(os.path.abspath(__file__))
        return send_from_directory(root_dir, 'rimu.jpeg', mimetype='image/jpeg')
    except Exception:
        return '', 204


@app.route('/debug/detect', methods=['GET'])
def debug_detect():
    """Dev helper: inspect detection and normalization for a given text (?text=...)."""
    text = (request.args.get('text') or '').strip()
    raw = detect_language(text)
    t = text.lower()
    has_devanagari = any('\u0900' <= ch <= '\u097F' for ch in t)
    has_japanese = any('\u3040' <= ch <= '\u30FF' for ch in t) or any('\u4E00' <= ch <= '\u9FFF' for ch in t)
    lang_code = raw[:2] if raw in ('en', 'hi', 'mr', 'ja') else 'en'
    if has_japanese:
        lang_code = 'ja'
    elif has_devanagari:
        mr_keywords = ['नमस्कार', 'कसे', 'आहात', 'काय', 'तुम्ही', 'आज', 'मराठी', 'आहेस', 'छान', 'हो']
        hi_keywords = ['नमस्ते', 'कैसे', 'आप', 'हैं', 'क्या', 'ठीक', 'हूँ', 'हूं', 'है', 'जी']
        if any(k in t for k in mr_keywords):
            lang_code = 'mr'
        elif any(k in t for k in hi_keywords):
            lang_code = 'hi'
        else:
            lang_code = 'hi'
    return jsonify({
        'text': text,
        'detect_language()': raw,
        'has_devanagari': has_devanagari,
        'has_japanese': has_japanese,
        'final_language': lang_code
    })


@app.route('/api/chat', methods=['POST'])
def api_chat():
    data = request.get_json() or {}
    user_message = data.get('message', '').strip()
    mode = data.get('mode', 'daily')

    if not user_message:
        return jsonify({'error': 'Empty message'}), 400

    # keep a simple per-session history
    history = session.get('history', [])
    history.append({'role': 'user', 'content': user_message})
    session['history'] = history

    # Build messages for the model
    system = build_system_prompt()
    messages = [{'role': 'system', 'content': system}]

    # mode hints
    mode_hint = ''
    if mode == 'exam':
        mode_hint = 'You are in Exam Mode: ask the user questions, then evaluate the user answers. When evaluating, give a score 0-100 and 2-3 points of feedback.'
    elif mode == 'interview':
        mode_hint = 'You are in Interview Mode: ask technical/interview questions, evaluate answers, and give a brief rating and tips.'
    else:
        mode_hint = 'You are in Daily Chat Mode: keep the conversation casual and friendly.'

    messages.append({'role': 'system', 'content': mode_hint})
    # include recent history (limit to a few turns)
    for h in history[-6:]:
        messages.append(h)

    # Ask the assistant to return a JSON object with structured fields for easier parsing
    user_prompt = (
        f"User message: \n{user_message}\n\n"
        "Return output in JSON with these keys: 'reply' (the assistant reply in same language), 'corrections' (brief explanation of grammar/spelling corrections), "
        "and 'language' (detected language code). Only return valid JSON."
    )
    messages.append({'role': 'user', 'content': user_prompt})

    result_text = call_openai_chat_system(messages)
    if result_text:
        # try to parse JSON from the assistant response
        try:
            # Sometimes assistant wraps JSON in markdown; try to extract first { ... }
            start = result_text.find('{')
            end = result_text.rfind('}')
            if start != -1 and end != -1:
                json_text = result_text[start:end+1]
                parsed = json.loads(json_text)
                reply = parsed.get('reply') or parsed.get('response') or ''
                corrections = parsed.get('corrections', '')
                language = parsed.get('language') or detect_language(user_message)
                return jsonify({'reply': reply, 'corrections': corrections, 'language': language})
        except Exception:
            # fallthrough to return raw text
            pass
        # fallback: return raw string as reply
        return jsonify({'reply': result_text, 'corrections': '', 'language': detect_language(user_message)})

    # Fallback placeholder when no OpenAI key or API not reachable
    lang = detect_language(user_message)
    translations = {
        'en': {
            'reply': f'I detected your language as English. (Placeholder) You said: "{user_message}"',
            'corrections': 'No API key: cannot perform full grammar corrections here. Provide an OPENAI_API_KEY to enable full assistant behavior.'
        },
        'hi': {
            'reply': f'मैंने आपकी भाषा हिंदी पहचानी है। (Placeholder) आपने कहा: "{user_message}"',
            'corrections': 'कोई API कुंजी नहीं: पूर्ण व्याकरण सुधार के लिए OPENAI_API_KEY दें।'
        },
        'mr': {
            'reply': f'मी तुमची भाषा ओळखली (मराठी). (Placeholder) तुम्ही म्हणाले: "{user_message}"',
            'corrections': 'OPENAI_API_KEY उपलब्ध नाही; व्याकरण सुधारणा करायला की जोडा.'
        },
        'ja': {
            'reply': f'日本語を検出しました。(プレースホルダ) あなたのメッセージ: "{user_message}"',
            'corrections': 'APIキーがありません。完全な文法修正にはOPENAI_API_KEYを設定してください。'
        }
    }

    chosen = translations.get(lang[:2], translations['en'])
    return jsonify({'reply': chosen['reply'], 'corrections': chosen['corrections'], 'language': lang})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
