"""
Qualtrics Survey Agent
Completes Qualtrics surveys end-to-end with human-like behavior.

Usage:
    python survey_agent.py <survey_url>
    python survey_agent.py  # defaults to practice survey
"""

import asyncio
import base64
import json
import math
import os
import random
import re
import sys
import time
import urllib.request
import httpx
import pydub
import speech_recognition
from pathlib import Path
try:
    from patchright.async_api import async_playwright
except ImportError:
    from playwright.async_api import async_playwright

# ── Load .env if present ────────────────────────────────────────────────────

def _load_dotenv():
    """Load key=value pairs from .env file into os.environ (no dependencies)."""
    for env_path in [Path(".env"), Path(__file__).parent / ".env"]:
        if env_path.is_file():
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())
            break

_load_dotenv()

# ── Persona ──────────────────────────────────────────────────────────────────

PERSONA = {
    "name": "Mia",
    "age": 24,
    "occupation": "works in tech",
    "location": "Chicago, Illinois",
    "background": (
        "Young woman who grew up in the suburbs outside Chicago. "
        "Did well in school, went to college, now works at a tech company downtown. "
        "Lives in Logan Square with a roommate. Takes the L to work most days. "
        "Spends time on instagram and tiktok. Has strong opinions but "
        "doesn't come across as preachy. Politically left leaning but "
        "not super vocal about it. Cares about climate and housing costs. "
        "Watches reality tv to unwind. Has a cat named Beans. "
        "Goes to the farmers market at Green City on Saturdays when the weather is nice. "
        "Favorite restaurant is this thai place on Milwaukee Ave. "
        "Went to U of I for undergrad, moved to the city after graduating. "
        "Last vacation was a road trip to Michigan with friends last October. "
        "Had a really bad experience with a landlord last year, still annoyed about it. "
        "Learned to cook during covid, makes a good pasta now. "
        "Ran a 5k last spring and hated every minute of it but felt good after. "
        "Mom is a teacher, dad works in insurance. Has one younger brother who is still in college. "
        "Broke up with her ex about 8 months ago, not dating anyone right now."
    ),
    "style": (
        "casual and friendly. Not sarcastic or mean, just a normal chill person. "
        "Uses lowercase a lot. Writes like she's texting a friend. Short to medium sentences. "
        "Says stuff like 'honestly', 'like', 'idk', 'tbh', 'i feel like' but not in every answer. "
        "Sometimes doesn't finish thoughts or trails off. "
        "Generally positive and easygoing but has real opinions when she cares about something. "
        "Not trying to be edgy or funny, just genuine. "
        "NEVER uses colons, semicolons, em dashes, or double dashes. "
        "NEVER writes bullet points or numbered lists. "
        "NEVER uses academic or formal words like: utilize, facilitate, furthermore, moreover, "
        "additionally, notably, crucial, pivotal, comprehensive, multifaceted, nuanced, landscape, "
        "paradigm, leverage, harness, delve, realm, foster, underscore, illuminate, compelling, "
        "invaluable, transformative, innovative, commendable, meticulous, intricate, robust. "
        "NEVER uses 'not just X, it's Y' or 'not only X but also Y' contrastive patterns. "
        "NEVER uses 'it's worth noting' or 'it's important to note' or 'at its core'. "
        "NEVER hedges with 'it can be argued' or 'one might say' or 'broadly speaking'. "
        "NEVER uses balanced 'on one hand... on the other hand' structures. "
        "NEVER starts with rhetorical questions then answers them. "
        "Uses 'is' and 'are' and 'has' instead of 'serves as' or 'represents' or 'boasts'. "
        "Uses contractions. Starts sentences with 'and' or 'but' sometimes. "
        "Doesn't capitalize the start of sentences sometimes. "
        "Varies her response length naturally. Some answers are just a few words, "
        "some are a couple sentences. Never writes a paragraph unless she really cares."
    ),
    "history": [],
}

# ── Config ───────────────────────────────────────────────────────────────────

SURVEY_URL = sys.argv[1] if len(sys.argv) > 1 else "https://chicagobooth.az1.qualtrics.com/jfe/form/SV_cRSvOqgeHKie1sG"

# Reproducibility: set SEED env var for deterministic randomness
SEED = os.environ.get("SEED")
if SEED is not None:
    SEED = int(SEED)
    random.seed(SEED)
    print(f"[seed={SEED}]")
else:
    SEED = random.randint(0, 2**32 - 1)
    random.seed(SEED)
    print(f"[seed={SEED} (auto)]")

LLM_MODEL = os.environ.get("LLM_MODEL", "anthropic/claude-sonnet-4")
LLM_TEMPERATURE = float(os.environ.get("LLM_TEMPERATURE", "0.8"))

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
if not OPENROUTER_API_KEY:
    print("ERROR: Set OPENROUTER_API_KEY via environment variable or .env file")
    print("  export OPENROUTER_API_KEY=sk-or-v1-...")
    print("  or create a .env file with: OPENROUTER_API_KEY=sk-or-v1-...")
    sys.exit(1)
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Browser engine: "patchright" (default), "camoufox", or "playwright"
BROWSER_ENGINE = os.environ.get("BROWSER_ENGINE", "patchright").lower()

# ── Browser Fingerprints (coherent profiles) ────────────────────────────────

# Each profile ties UA, viewport, timezone, and platform together consistently.
# Persona lives in Chicago, so timezone is always Central time.
BROWSER_PROFILES = [
    {
        "ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
        "viewport": {"width": 1440, "height": 900},
        "timezone": "America/Chicago",
        "platform": "MacIntel",
    },
    {
        "ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36",
        "viewport": {"width": 1680, "height": 1050},
        "timezone": "America/Chicago",
        "platform": "MacIntel",
    },
    {
        "ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
        "viewport": {"width": 1920, "height": 1080},
        "timezone": "America/Chicago",
        "platform": "Win32",
    },
    {
        "ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36",
        "viewport": {"width": 1536, "height": 864},
        "timezone": "America/Chicago",
        "platform": "Win32",
    },
]

# ── Token / Cost Tracking ────────────────────────────────────────────────────

_usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}


def _track_usage(data: dict):
    usage = data.get("usage", {})
    _usage["prompt_tokens"] += usage.get("prompt_tokens", 0)
    _usage["completion_tokens"] += usage.get("completion_tokens", 0)
    _usage["calls"] += 1


# ── AI Brain ─────────────────────────────────────────────────────────────────

def call_llm(system_prompt: str, user_prompt: str, max_tokens: int = 400) -> str:
    for attempt in range(3):
        try:
            resp = httpx.post(
                OPENROUTER_URL,
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": LLM_MODEL,
                    "max_tokens": max_tokens,
                    "temperature": LLM_TEMPERATURE,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=45.0,
            )
            resp.raise_for_status()
            data = resp.json()
            _track_usage(data)
            try:
                return data["choices"][0]["message"]["content"].strip()
            except (KeyError, IndexError, TypeError) as e:
                print(f"  [LLM response parse error: {e}]")
                print(f"  [Raw response: {json.dumps(data)[:300]}]")
                return "no response"
        except (httpx.TimeoutException, httpx.HTTPStatusError) as e:
            print(f"  [LLM attempt {attempt+1}/3 failed: {e}]")
            if attempt < 2:
                time.sleep(2 ** attempt)
    return "no response"


def call_llm_vision(system_prompt: str, user_text: str, image_b64: str, max_tokens: int = 600) -> str:
    for attempt in range(3):
        try:
            resp = httpx.post(
                OPENROUTER_URL,
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": LLM_MODEL,
                    "max_tokens": max_tokens,
                    "temperature": max(0.0, LLM_TEMPERATURE - 0.1),
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": user_text},
                                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                            ],
                        },
                    ],
                },
                timeout=60.0,
            )
            resp.raise_for_status()
            data = resp.json()
            _track_usage(data)
            return data["choices"][0]["message"]["content"].strip()
        except (httpx.TimeoutException, httpx.HTTPStatusError) as e:
            print(f"  [Vision LLM attempt {attempt+1}/3 failed: {e}]")
            if attempt < 2:
                time.sleep(2 ** attempt)
    return "no response"


def build_system_prompt(type_instructions: str) -> str:
    history_str = "\n".join(
        f"Q: {h['q']}\nA: {h['a']}" for h in PERSONA["history"][-15:]
    ) or "None yet."

    return f"""You are {PERSONA['name']}, a {PERSONA['age']}-year-old woman who {PERSONA['occupation']} in {PERSONA['location']}.

Background: {PERSONA['background']}
Writing style: {PERSONA['style']}

Your previous survey answers (stay consistent):
{history_str}

RULES:
{type_instructions}
- If you see an attention check or trap question (e.g. "please select X", "choose the second option", "select strongly agree"), follow the instruction. But don't be weirdly perfect about it. A real person reads the whole question first, might re-read part of it, then picks the answer. Just pick the right answer.
- Never explain your reasoning. Just answer.
- Never mention AI, bots, or that you are automated.
- If asked about your survey experience, answer as a real human taking a survey on their laptop.
- VERY IMPORTANT: Do NOT repeat words, phrases, topics, or sentence structures you already used in previous answers. Each open-ended answer should feel like its own thought. Don't keep mentioning the same things (like your cat, or the same filler words). Real people don't repeat themselves across survey questions. Vary your vocabulary, tone, and what you talk about."""


def _get_answer_sync(question_text: str, question_type: str, options: list[str] | None = None, slider_range: dict | None = None, matrix_rows: list[str] | None = None) -> str:
    if options:
        opt_str = "\n".join(f"  {i+1}. {o}" for i, o in enumerate(options))
    elif slider_range:
        opt_str = f"Slider from {slider_range['min']} to {slider_range['max']}"
    else:
        opt_str = "open-ended text response"

    if matrix_rows:
        rows_str = "\n".join(f"  - {r}" for r in matrix_rows)
        opt_str = f"Rows (statements to rate):\n{rows_str}\nColumns (scale options):\n{opt_str}"

    length_hint = random.choice([
        "Keep it short, like one sentence max.",
        "A sentence or two is fine.",
        "Write a couple casual sentences.",
    ])

    type_map = {
        "mc": "This is multiple choice. Respond with ONLY the exact text of your chosen option, nothing else.",
        "checkbox": "This is a multiple select question. List each option you want to select, one per line, using the EXACT option text.",
        "matrix": "This is a matrix/grid. For each row, write: row text | column choice. One per line. Use exact text from the options.",
        "te": f"This is open ended. {length_hint} Sound like a real person typing on their laptop.",
        "rank": "This is a ranking question. List items in your preferred order, one per line, most preferred first. Use exact text.",
        "dropdown": "This is a dropdown question. Respond with ONLY the exact text of your chosen option. If there are multiple dropdowns, give one answer per line.",
    }
    if slider_range:
        type_map["slider"] = f"This is a slider ({slider_range['min']} to {slider_range['max']}). Respond with ONLY a number."
    elif options:
        # Multi-row slider (e.g., rate each brand). Options = row labels.
        type_map["slider"] = "This is a slider/rating question with multiple items. For each item, write: item name | number. ALWAYS give a number, never use NA. If you haven't heard of a brand, give a neutral rating like 3 or 4. One per line."
    else:
        type_map["slider"] = "This is a slider question. If there are multiple items to rate, write: item name | number per line. ALWAYS give a number. Otherwise respond with ONLY a number."
    type_instructions = type_map.get(question_type, "Answer this question naturally and directly.")

    sys_prompt = build_system_prompt(type_instructions)
    answer = call_llm(sys_prompt, f"Survey question: {question_text}\nAnswer options:\n{opt_str}")

    PERSONA["history"].append({"q": question_text[:100], "a": answer[:200]})
    print(f"  Q: {question_text[:80]}...")
    print(f"  A: {answer}\n")
    return answer


async def get_answer(question_text: str, question_type: str, options=None, slider_range=None, matrix_rows=None) -> str:
    """Async wrapper — runs synchronous LLM call in a thread so it doesn't block
    the event loop (which would kill the Playwright↔browser WebSocket connection)."""
    return await asyncio.to_thread(
        _get_answer_sync, question_text, question_type, options, slider_range, matrix_rows
    )


def get_answer_from_screenshot(screenshot_bytes: bytes, page_context: str = "") -> str:
    """Fallback: use vision to interpret and answer unknown question types."""
    image_b64 = base64.b64encode(screenshot_bytes).decode()
    sys_prompt = build_system_prompt(
        "Look at this survey question screenshot. Determine what type of question it is and provide your answer. "
        "For multiple choice, give the exact option text. For text entry, write a casual response. "
        "For scales/sliders, give a number. For matrices, format as: row | column choice."
    )
    return call_llm_vision(
        sys_prompt,
        f"Here is a screenshot of a survey question. Answer it as Mia would. {page_context}",
        image_b64,
    )


# ── Bezier Mouse Movement ────────────────────────────────────────────────────

_last_mouse_x = 400.0
_last_mouse_y = 400.0


def bezier_point(t, p0, p1, p2, p3):
    u = 1 - t
    return (
        u**3*p0[0] + 3*u**2*t*p1[0] + 3*u*t**2*p2[0] + t**3*p3[0],
        u**3*p0[1] + 3*u**2*t*p1[1] + 3*u*t**2*p2[1] + t**3*p3[1],
    )


async def human_mouse_move(page, target_x, target_y):
    global _last_mouse_x, _last_mouse_y
    sx, sy = _last_mouse_x, _last_mouse_y
    dx, dy = target_x - sx, target_y - sy
    cp1 = (sx + dx*0.3 + random.uniform(-20, 20), sy + dy*0.1 + random.uniform(-10, 10))
    cp2 = (sx + dx*0.7 + random.uniform(-10, 10), target_y + random.uniform(-10, 10))

    steps = random.randint(5, 10)
    for i in range(steps + 1):
        t = i / steps
        t = t * t * (3 - 2 * t)
        x, y = bezier_point(t, (sx, sy), cp1, cp2, (target_x, target_y))
        await page.mouse.move(x, y)
        await asyncio.sleep(random.uniform(0.002, 0.008))

    _last_mouse_x, _last_mouse_y = target_x, target_y


async def human_click(page, locator):
    try:
        await locator.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass  # element may already be visible
    await asyncio.sleep(random.uniform(0.02, 0.05))
    try:
        box = await locator.bounding_box(timeout=5000)
    except Exception:
        box = None
    if box:
        tx = box["x"] + box["width"] * random.uniform(0.3, 0.7)
        ty = box["y"] + box["height"] * random.uniform(0.35, 0.65)
        await human_mouse_move(page, tx, ty)
        await asyncio.sleep(random.uniform(0.02, 0.06))
        await page.mouse.click(tx, ty)
    else:
        await locator.click(timeout=5000)


# ── Timing ───────────────────────────────────────────────────────────────────

async def reading_delay(text: str):
    words = len(text.split())
    wpm = random.gauss(400, 50)
    seconds = max(0.3, min(8.0, words / wpm * 60))  # cap at 8s — no one reads consent text for 60s
    await asyncio.sleep(seconds)


async def think_delay(question_type: str, num_options: int = 0, text_length: int = 0):
    """Delay before answering — simulates a person thinking about the question."""
    base = {"te": 1.5, "mc": 1.2, "matrix": 2.0, "slider": 0.8, "checkbox": 1.5, "rank": 2.0, "dropdown": 0.8}.get(question_type, 1.0)
    # More options = more scanning time
    if num_options > 5:
        base += 0.3 * (num_options - 5)
    # Longer questions take longer to process
    if text_length > 100:
        base += 0.5
    await asyncio.sleep(max(0.6, random.uniform(base * 0.7, base * 1.4)))


ADJACENT_KEYS = {
    'a': 'sq', 'b': 'vn', 'c': 'xv', 'd': 'sf', 'e': 'wr', 'f': 'dg',
    'g': 'fh', 'h': 'gj', 'i': 'uo', 'j': 'hk', 'k': 'jl', 'l': 'k',
    'm': 'n', 'n': 'bm', 'o': 'ip', 'p': 'o', 'q': 'w', 'r': 'et',
    's': 'ad', 't': 'ry', 'u': 'yi', 'v': 'cb', 'w': 'qe', 'x': 'zc',
    'y': 'tu', 'z': 'x',
}


async def human_type(page, locator, text: str):
    await human_click(page, locator)
    await asyncio.sleep(random.uniform(0.05, 0.15))

    # For long text, type in word chunks with pauses (more stable + still human-like)
    # Character-by-character for 300+ chars causes browser crashes due to rapid event volume
    if len(text) > 80:
        words = text.split(' ')
        typed_so_far = 0
        for wi, word in enumerate(words):
            chunk = word if wi == 0 else ' ' + word
            await page.keyboard.type(chunk, delay=random.uniform(35, 75))
            typed_so_far += len(chunk)
            # Natural pauses at sentence boundaries
            if chunk.rstrip().endswith(('.', '!', '?', ',')):
                await asyncio.sleep(random.uniform(0.15, 0.4))
            elif random.random() < 0.08:
                # Occasional mid-sentence pause (thinking)
                await asyncio.sleep(random.uniform(0.2, 0.5))
        return

    # Short text: character-by-character with typo simulation
    # Decide typo count: short text = 0, longer text = 0-2
    if len(text) <= 15:
        num_typos = 0
    else:
        num_typos = random.choices([0, 1, 2], weights=[0.4, 0.4, 0.2])[0]

    typo_positions = set()
    if num_typos > 0:
        candidates = [j for j in range(2, max(3, len(text) - 2)) if text[j].isalpha()]
        if candidates:
            typo_positions = set(random.sample(candidates, min(num_typos, len(candidates))))

    skip_until = -1
    for i, char in enumerate(text):
        if i < skip_until:
            continue

        if i in typo_positions:
            wrong = random.choice(ADJACENT_KEYS.get(char.lower(), 'e'))
            await page.keyboard.type(wrong)
            await asyncio.sleep(random.uniform(0.04, 0.09))
            # Maybe overshoot 0-1 chars before noticing
            overshoot = random.choice([0, 0, 1])
            overshoot = min(overshoot, len(text) - i - 1)
            for j in range(overshoot):
                await page.keyboard.type(text[i + 1 + j])
                await asyncio.sleep(random.uniform(0.04, 0.08))
            # Pause — noticing the mistake
            await asyncio.sleep(random.uniform(0.3, 0.7))
            # Backspace to fix
            for _ in range(overshoot + 1):
                await page.keyboard.press("Backspace")
                await asyncio.sleep(random.uniform(0.05, 0.12))
            await asyncio.sleep(random.uniform(0.08, 0.2))
            skip_until = i + 1 + overshoot

        await page.keyboard.type(char)
        if char in ".!?,":
            await asyncio.sleep(random.uniform(0.12, 0.35))
        elif char == " ":
            await asyncio.sleep(random.uniform(0.06, 0.14))
        else:
            await asyncio.sleep(random.uniform(0.04, 0.09))


async def maybe_scroll(page):
    if random.random() < 0.10:
        await page.mouse.wheel(0, random.choice([15, 30]))
        await asyncio.sleep(random.uniform(0.05, 0.15))


async def idle_behavior(page):
    """Simulate natural idle behaviors between questions: cursor drift, micro-scrolls, brief pauses."""
    global _last_mouse_x, _last_mouse_y
    roll = random.random()

    if roll < 0.15:
        # Drift cursor to a random spot (like resting hand)
        drift_x = _last_mouse_x + random.gauss(0, 80)
        drift_y = _last_mouse_y + random.gauss(40, 30)
        await human_mouse_move(page, max(10, drift_x), max(10, drift_y))
        await asyncio.sleep(random.uniform(0.3, 1.0))
    elif roll < 0.25:
        # Small scroll up then back (re-reading)
        await page.mouse.wheel(0, random.randint(-40, -15))
        await asyncio.sleep(random.uniform(0.2, 0.4))
        await page.mouse.wheel(0, random.randint(15, 40))
        await asyncio.sleep(random.uniform(0.05, 0.1))
    elif roll < 0.12:
        # Brief pause
        await asyncio.sleep(random.uniform(0.1, 0.2))


async def dismiss_modals(page):
    """Dismiss any modal dialogs (session expired, cookie consent, alerts, etc.)."""
    try:
        # Handle native browser dialogs
        page.on("dialog", lambda dialog: dialog.accept())
    except Exception:
        pass
    try:
        # Qualtrics session modals, cookie banners, etc.
        modal_buttons = page.locator(
            "button:has-text('OK'), button:has-text('Continue'), "
            "button:has-text('Accept'), button:has-text('Got it'), "
            "button:has-text('Close'), input[value='OK'], "
            "[role='dialog'] button, .modal button, .dialog button, "
            ".QDialog button, #QDialog button"
        )
        count = await modal_buttons.count()
        for i in range(count):
            btn = modal_buttons.nth(i)
            try:
                if await btn.is_visible(timeout=1000):
                    text = (await btn.inner_text(timeout=1000)).strip()
                    await btn.click(timeout=3000)
                    print(f"  [dismissed modal: '{text[:40]}']")
                    await asyncio.sleep(0.5)
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


async def _click_next_after_captcha(page):
    """After solving a CAPTCHA, click the Next/arrow button to advance past the CAPTCHA page.
    Uses AJAX-aware body text change detection since Qualtrics doesn't do full page reloads."""
    try:
        _nb = page.locator("#NextButton, #next-button, input[type='submit']")
        if await _nb.count() > 0:
            pre_body = ""
            try:
                pre_body = await page.evaluate("() => document.body.innerText.substring(0, 300)")
            except Exception:
                pass
            await asyncio.sleep(random.uniform(0.5, 1.0))
            try:
                await _nb.first.scroll_into_view_if_needed(timeout=3000)
            except Exception:
                pass
            try:
                await human_click(page, _nb.first)
            except Exception:
                # JS fallback
                await page.evaluate("() => { const btn = document.getElementById('NextButton') || document.getElementById('next-button'); if (btn) btn.click(); }")
            print("  [clicked Next after CAPTCHA]")
            # Wait for AJAX page transition
            for _wi in range(20):
                await asyncio.sleep(0.5)
                try:
                    post_body = await page.evaluate("() => document.body.innerText.substring(0, 300)")
                    if post_body != pre_body:
                        break
                except Exception:
                    break
            try:
                await page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
    except Exception as e:
        print(f"  [post-CAPTCHA Next click error (non-fatal): {e}]")


async def _human_warmup(page):
    """Simulate a real person landing on a page — mouse movements, scrolling, reading.
    This helps pass invisible reCAPTCHA v3 and other behavioral bot detection."""
    global _last_mouse_x, _last_mouse_y
    try:
        vp = page.viewport_size or {"width": 1280, "height": 800}
        w, h = vp["width"], vp["height"]

        # 1. Move mouse from edge to center (person moving cursor into the page)
        await page.mouse.move(random.randint(0, 30), random.randint(h // 3, h // 2))
        await asyncio.sleep(random.uniform(0.1, 0.3))
        center_x = w * random.uniform(0.3, 0.6)
        center_y = h * random.uniform(0.25, 0.45)
        await human_mouse_move(page, center_x, center_y)
        await asyncio.sleep(random.uniform(0.5, 1.0))

        # 2. Read the page — scroll down slowly (like reading)
        for _ in range(random.randint(2, 4)):
            await page.mouse.wheel(0, random.randint(40, 120))
            await asyncio.sleep(random.uniform(0.3, 0.8))

        # 3. Drift cursor around (reading different parts)
        for _ in range(random.randint(3, 6)):
            target_x = random.uniform(w * 0.15, w * 0.75)
            target_y = random.uniform(h * 0.2, h * 0.7)
            await human_mouse_move(page, target_x, target_y)
            await asyncio.sleep(random.uniform(0.2, 0.6))

        # 4. Scroll back up a little (re-reading top)
        await page.mouse.wheel(0, random.randint(-80, -30))
        await asyncio.sleep(random.uniform(0.3, 0.6))

        # 5. Brief pause (person thinking/reading)
        await asyncio.sleep(random.uniform(0.5, 1.5))
    except Exception as e:
        print(f"  [warmup error (non-fatal): {e}]")


# ── reCAPTCHA Solver (Playwright port) ────────────────────────────────────────

RECAPTCHA_TEMP_DIR = os.getenv("TEMP") if os.name == "nt" else "/tmp"


def _process_recaptcha_audio(audio_url: str) -> str:
    """Download reCAPTCHA audio challenge, convert to wav, and transcribe."""
    mp3_path = os.path.join(RECAPTCHA_TEMP_DIR, f"recaptcha_{random.randrange(1, 10000)}.mp3")
    wav_path = os.path.join(RECAPTCHA_TEMP_DIR, f"recaptcha_{random.randrange(1, 10000)}.wav")
    try:
        urllib.request.urlretrieve(audio_url, mp3_path)
        sound = pydub.AudioSegment.from_mp3(mp3_path)
        sound.export(wav_path, format="wav")
        recognizer = speech_recognition.Recognizer()
        with speech_recognition.AudioFile(wav_path) as source:
            audio = recognizer.record(source)
        return recognizer.recognize_google(audio)
    finally:
        for path in (mp3_path, wav_path):
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass


async def _is_recaptcha_solved(recaptcha_frame) -> bool:
    """Check if reCAPTCHA is solved by inspecting the anchor's aria-checked attribute."""
    try:
        anchor = recaptcha_frame.locator("#recaptcha-anchor")
        if await anchor.count() > 0:
            aria = await anchor.first.get_attribute("aria-checked")
            if aria == "true":
                return True
    except Exception:
        pass
    return False


def _identify_recaptcha_target(instruction_b64: str) -> str:
    """Use vision LLM to read the reCAPTCHA instruction and return the target object name."""
    result = call_llm_vision(
        system_prompt=(
            "You are reading a reCAPTCHA challenge instruction bar. "
            "Identify the primary object the user is asked to select. "
            "For example, if it says 'Select all squares with motorcycles', return 'motorcycles'. "
            "If it says 'Select all images with traffic lights', return 'traffic lights'. "
            "If the instruction says to click skip or verify, return 'skip'. "
            "Respond with ONLY the object name in lowercase, nothing else."
        ),
        user_text="What object does this reCAPTCHA instruction ask you to select?",
        image_b64=instruction_b64,
        max_tokens=30,
    )
    return result.strip().lower()


def _tile_contains_object(tile_b64: str, object_name: str) -> bool:
    """Use vision LLM to check if a single tile contains the target object."""
    result = call_llm_vision(
        system_prompt=(
            f"You are checking if an image tile contains a '{object_name}' or a recognizable part of a '{object_name}'. "
            "Respond with ONLY 'true' if you are certain the object is present. "
            "If you are unsure or cannot tell confidently, respond with ONLY 'false'."
        ),
        user_text=f"Does this image clearly contain a '{object_name}'?",
        image_b64=tile_b64,
        max_tokens=10,
    )
    return result.strip().lower() == "true"


async def _solve_recaptcha_image_grid(page, challenge_frame, recaptcha_frame) -> bool:
    """Solve reCAPTCHA v2 image grid challenges using vision LLM.
    Inspired by ai-captcha-bypass: screenshot instruction + each tile, ask LLM to classify."""

    MAX_ROUNDS = 5

    for round_num in range(MAX_ROUNDS):
        print(f"  [reCAPTCHA image grid: round {round_num + 1}/{MAX_ROUNDS}]")

        # Screenshot the instruction bar
        try:
            instruction_el = challenge_frame.locator(".rc-imageselect-instructions")
            await instruction_el.wait_for(timeout=5000)
            instruction_bytes = await instruction_el.screenshot()
            instruction_b64 = base64.b64encode(instruction_bytes).decode()
        except Exception as e:
            print(f"  [reCAPTCHA image: could not screenshot instructions: {e}]")
            return False

        # Identify what object to look for
        object_name = _identify_recaptcha_target(instruction_b64)
        print(f"  [reCAPTCHA image: looking for '{object_name}']")

        if object_name == "skip" or not object_name:
            # Instructions say to skip or couldn't parse
            try:
                verify_btn = challenge_frame.locator("#recaptcha-verify-button")
                await verify_btn.click()
                await asyncio.sleep(1.0)
            except Exception:
                pass
            if await _is_recaptcha_solved(recaptcha_frame):
                print("  [reCAPTCHA image: solved after skip]")
                return True
            continue

        # Find all grid tiles
        try:
            table = challenge_frame.locator("table.rc-imageselect-table-33, table.rc-imageselect-table-42, table.rc-imageselect-table-44, table[class*='rc-imageselect-table']")
            await table.wait_for(timeout=5000)
            tiles = challenge_frame.locator("td.rc-imageselect-tile, td[role='button']")
            tile_count = await tiles.count()
            if tile_count == 0:
                # Fallback: try all td in the table
                tiles = table.locator("td")
                tile_count = await tiles.count()
        except Exception as e:
            print(f"  [reCAPTCHA image: could not find tiles: {e}]")
            return False

        print(f"  [reCAPTCHA image: {tile_count} tiles found]")

        # Screenshot each tile and check with vision LLM
        tiles_to_click = []
        for i in range(tile_count):
            try:
                tile_bytes = await tiles.nth(i).screenshot()
                tile_b64 = base64.b64encode(tile_bytes).decode()
                if _tile_contains_object(tile_b64, object_name):
                    tiles_to_click.append(i)
                    print(f"    tile {i}: YES")
                else:
                    print(f"    tile {i}: no")
            except Exception as e:
                print(f"    tile {i}: error ({e})")

        if not tiles_to_click:
            print("  [reCAPTCHA image: no matching tiles found, clicking verify anyway]")
        else:
            print(f"  [reCAPTCHA image: clicking tiles {tiles_to_click}]")

        # Click the matching tiles
        for i in tiles_to_click:
            try:
                await tiles.nth(i).click()
                await asyncio.sleep(random.uniform(0.15, 0.35))
            except Exception as e:
                print(f"  [reCAPTCHA image: failed to click tile {i}: {e}]")

        await asyncio.sleep(random.uniform(0.3, 0.6))

        # Click verify
        try:
            verify_btn = challenge_frame.locator("#recaptcha-verify-button")
            await verify_btn.click()
            await asyncio.sleep(1.5)
        except Exception as e:
            print(f"  [reCAPTCHA image: could not click verify: {e}]")
            return False

        # Check if solved
        if await _is_recaptcha_solved(recaptcha_frame):
            print("  [reCAPTCHA image: solved via image grid!]")
            return True

        # Check if challenge frame disappeared (might be solved)
        try:
            challenge_visible = await challenge_frame.locator("body").is_visible()
            if not challenge_visible:
                if await _is_recaptcha_solved(recaptcha_frame):
                    return True
        except Exception:
            if await _is_recaptcha_solved(recaptcha_frame):
                return True

        print("  [reCAPTCHA image: not solved yet, new challenge may have appeared]")

    print("  [reCAPTCHA image: exhausted all rounds]")
    return False


async def solve_recaptcha(page) -> bool:
    """Detect and solve reCAPTCHA on the current page. Returns True if solved or none found.
    Strategy: checkbox click → audio challenge → vision-based image grid fallback."""
    # Check if a reCAPTCHA iframe exists (use .last for duplicate iframe handling)
    recaptcha_frame = page.frame_locator("iframe[title='reCAPTCHA']").last
    try:
        checkbox = recaptcha_frame.locator(".recaptcha-checkbox-border, .rc-anchor-content")
        if await checkbox.count() == 0:
            return True  # No reCAPTCHA on this page
    except Exception:
        return True  # No reCAPTCHA on this page

    print("  [reCAPTCHA detected, attempting to solve...]")

    # Click the checkbox
    await asyncio.sleep(random.uniform(0.2, 0.4))
    try:
        await checkbox.first.click(timeout=10000)
    except Exception:
        try:
            anchor = recaptcha_frame.locator("#recaptcha-anchor")
            await anchor.click(timeout=10000)
        except Exception:
            # Last resort: force click (bypasses overlay checks)
            try:
                await checkbox.first.click(force=True, timeout=5000)
            except Exception as e:
                print(f"  [reCAPTCHA: could not click checkbox: {e}]")
                return False

    await asyncio.sleep(random.uniform(0.2, 0.4))

    # Check if solved just by clicking
    if await _is_recaptcha_solved(recaptcha_frame):
        print("  [reCAPTCHA solved by checkbox click]")
        return True

    # Challenge appeared — try audio first, then fall back to image grid
    # Use .last because after reload there can be 2 challenge iframes (old + new)
    challenge_frame = page.frame_locator("iframe[title*='recaptcha challenge']").last
    audio_failed = False

    # ── Attempt 1: Audio challenge ──
    try:
        audio_btn = challenge_frame.locator("#recaptcha-audio-button")
        await audio_btn.wait_for(timeout=5000)
        await asyncio.sleep(random.uniform(0.1, 0.2))
        await audio_btn.click()
        await asyncio.sleep(random.uniform(0.1, 0.2))

        # Check for bot detection
        body_text = await challenge_frame.locator("body").inner_text()
        if "try again later" in body_text.lower():
            print("  [reCAPTCHA audio: bot detected, falling back to image grid]")
            audio_failed = True
        else:
            # Try audio transcription
            try:
                audio_source = challenge_frame.locator("#audio-source")
                await audio_source.wait_for(state="attached", timeout=5000)
                src = await audio_source.get_attribute("src")
                if src:
                    text_response = _process_recaptcha_audio(src)
                    print(f"  [reCAPTCHA audio transcription: {text_response}]")
                    audio_input = challenge_frame.locator("#audio-response")
                    await audio_input.fill(text_response.lower())
                    await asyncio.sleep(random.uniform(0.1, 0.2))
                    verify_btn = challenge_frame.locator("#recaptcha-verify-button")
                    await verify_btn.click()
                    await asyncio.sleep(random.uniform(0.2, 0.4))
                    if await _is_recaptcha_solved(recaptcha_frame):
                        print("  [reCAPTCHA solved via audio challenge]")
                        return True
                    print("  [reCAPTCHA audio: verification failed, falling back to image grid]")
                    audio_failed = True
                else:
                    audio_failed = True
            except Exception as e:
                print(f"  [reCAPTCHA audio failed: {e}, falling back to image grid]")
                audio_failed = True
    except Exception:
        print("  [reCAPTCHA: no audio button, trying image grid directly]")
        audio_failed = True

    # ── Attempt 2: Vision-based image grid ──
    if audio_failed:
        # Switch back to image challenge if we're on audio
        try:
            image_btn = challenge_frame.locator("#recaptcha-image-button")
            if await image_btn.count() > 0:
                await image_btn.click()
                await asyncio.sleep(random.uniform(0.3, 0.6))
        except Exception:
            pass  # May already be on image challenge

        return await _solve_recaptcha_image_grid(page, challenge_frame, recaptcha_frame)

    return False


# ── Cloudflare Turnstile Solver ───────────────────────────────────────────────

async def solve_turnstile(page) -> bool:
    """Detect and solve Cloudflare Turnstile on the current page. Returns True if solved or none found."""
    # Check for Turnstile widget via multiple selectors
    has_turnstile = False
    for selector in [".cf-turnstile", "iframe[src*='challenges.cloudflare.com/turnstile']", "[name=cf-turnstile-response]"]:
        try:
            if await page.locator(selector).count() > 0:
                has_turnstile = True
                break
        except Exception:
            pass

    if not has_turnstile:
        return True  # No Turnstile on this page

    print("  [Turnstile detected, attempting to solve...]")
    await asyncio.sleep(random.uniform(0.5, 1.5))

    for attempt in range(30):
        # Check if already solved (token present in hidden input)
        try:
            token = await page.input_value("[name=cf-turnstile-response]")
            if token and len(token) > 10:
                print(f"  [Turnstile solved: {token[:30]}...]")
                return True
        except Exception:
            pass

        # Every few attempts, try clicking the widget
        if attempt % 4 == 0:
            # Try clicking the Turnstile div directly
            try:
                turnstile_div = page.locator(".cf-turnstile")
                if await turnstile_div.count() > 0:
                    await turnstile_div.first.click(timeout=2000)
            except Exception:
                pass

            # Try clicking inside the Turnstile iframe checkbox
            try:
                for iframe_sel in [
                    "iframe[src*='challenges.cloudflare.com/turnstile']",
                    "iframe[src*='challenges.cloudflare.com']",
                ]:
                    iframe = page.frame_locator(iframe_sel)
                    # Turnstile has a checkbox-like input inside
                    for inner_sel in ["input[type='checkbox']", "#challenge-stage", "body"]:
                        el = iframe.locator(inner_sel)
                        if await el.count() > 0:
                            await el.first.click(timeout=2000)
                            break
            except Exception:
                pass

        await asyncio.sleep(0.5)

    print("  [Turnstile: failed to solve after max attempts]")
    return False


async def solve_captcha_with_vision(page) -> bool:
    """AI vision-based CAPTCHA fallback. Screenshots the page and asks the LLM to
    identify and describe any CAPTCHA, then attempts to interact with it.
    Handles image-grid CAPTCHAs, text CAPTCHAs, and click-based challenges."""

    # Look for common CAPTCHA indicators
    captcha_selectors = [
        "iframe[title*='captcha' i]",
        "iframe[title*='challenge' i]",
        "iframe[src*='captcha']",
        "iframe[src*='arkoselabs']",
        ".h-captcha",
        ".g-recaptcha",
        "[data-captcha]",
        "img[alt*='captcha' i]",
        "img[src*='captcha']",
        "#captcha",
        ".captcha",
    ]
    has_captcha = False
    for sel in captcha_selectors:
        try:
            if await page.locator(sel).count() > 0:
                has_captcha = True
                break
        except Exception:
            pass

    if not has_captcha:
        return True  # No CAPTCHA detected

    print("  [Vision CAPTCHA fallback: analyzing page screenshot...]")

    try:
        screenshot_bytes = await page.screenshot(type="png")
        image_b64 = base64.b64encode(screenshot_bytes).decode("utf-8")

        analysis = call_llm_vision(
            system_prompt=(
                "You are analyzing a webpage screenshot for CAPTCHA challenges. "
                "Identify the type of CAPTCHA present (image grid, text input, slider, click challenge, etc). "
                "If it's a text CAPTCHA, read the text/numbers shown. "
                "If it's an image selection grid (like 'select all traffic lights'), describe which grid cells match. "
                "Be specific and concise. If no CAPTCHA is visible, say 'NO_CAPTCHA'."
            ),
            user_text="What CAPTCHA do you see on this page? Describe it and provide the solution if possible.",
            image_b64=image_b64,
            max_tokens=300,
        )

        if "NO_CAPTCHA" in analysis.upper():
            return True

        print(f"  [Vision CAPTCHA analysis: {analysis[:120]}...]")

        # Handle text-based CAPTCHAs (extract text answer and type it in)
        text_captcha_input = None
        for sel in ["input[name*='captcha' i]", "#captcha-input", ".captcha-input", "input[placeholder*='captcha' i]", "input[placeholder*='code' i]"]:
            try:
                loc = page.locator(sel)
                if await loc.count() > 0:
                    text_captcha_input = loc.first
                    break
            except Exception:
                pass

        if text_captcha_input:
            # Ask LLM to extract just the answer
            answer = call_llm(
                system_prompt="Extract ONLY the CAPTCHA answer text/numbers from this analysis. Return just the answer, nothing else.",
                user_prompt=analysis,
                max_tokens=50,
            ).strip()
            if answer and answer.upper() != "NO_CAPTCHA":
                print(f"  [Vision CAPTCHA: typing answer '{answer}']")
                await text_captcha_input.fill(answer)
                await asyncio.sleep(random.uniform(0.1, 0.2))
                # Try to submit
                for btn_sel in ["button[type='submit']", "input[type='submit']", "button:has-text('Verify')", "button:has-text('Submit')"]:
                    try:
                        btn = page.locator(btn_sel)
                        if await btn.count() > 0:
                            await btn.first.click()
                            break
                    except Exception:
                        pass
                await asyncio.sleep(2.0)
                print("  [Vision CAPTCHA: answer submitted]")
                return True

        print("  [Vision CAPTCHA: no actionable solution found, continuing...]")
        return False

    except Exception as e:
        print(f"  [Vision CAPTCHA fallback error: {e}]")
        return False


_captcha_fail_count = 0

async def solve_captchas(page) -> bool:
    """Try to solve any CAPTCHA present on the page (reCAPTCHA, Turnstile, or vision fallback)."""
    global _captcha_fail_count
    # Skip if we've already failed too many times (avoid infinite CAPTCHA loop)
    if _captcha_fail_count >= 3:
        print(f"  [skipping CAPTCHA solve — already failed {_captcha_fail_count} times]")
        return True  # Pretend solved so the flow continues
    # Wait for Qualtrics body to become active (Inactive class blocks clicks)
    try:
        for _wi in range(10):
            body_cls = await page.evaluate("() => document.body.className || ''")
            if "Inactive" not in body_cls:
                break
            await asyncio.sleep(0.5)
    except Exception:
        pass
    recaptcha_ok = await solve_recaptcha(page)
    turnstile_ok = await solve_turnstile(page)
    if recaptcha_ok and turnstile_ok:
        _captcha_fail_count = 0  # Reset on success
        return True
    # If known solvers didn't handle it, try vision-based fallback
    result = await solve_captcha_with_vision(page)
    if not result:
        _captcha_fail_count += 1
        print(f"  [CAPTCHA fail #{_captcha_fail_count}]")
    else:
        _captcha_fail_count = 0
    return result


# ── Qualtrics Page Parser ────────────────────────────────────────────────────

async def parse_qualtrics_page(page):
    """Parse all questions on the current Qualtrics page.
    Handles both real Qualtrics DOM (div.QuestionOuter) and test server format (section.question)."""
    return await page.evaluate("""() => {
        const questions = [];

        // Find question containers: real Qualtrics uses div.QuestionOuter, test server uses section.question
        const containers = document.querySelectorAll('.QuestionOuter, section.question');

        containers.forEach(section => {
            const q = {};
            q.id = section.id;
            q.classes = section.className;
            const cls = ' ' + section.className.toUpperCase() + ' ';

            // ── Type detection ──
            // Real Qualtrics: classes like MC, TE, Slider, Matrix, RO (rank order), DB, DD
            // Test server: classes like mc, te, slider, matrix, rank, db, dd
            q.type = 'unknown';
            if (cls.includes(' MC ')) q.type = 'mc';
            else if (cls.includes(' TE ')) q.type = 'te';
            else if (cls.includes(' SLIDER ')) q.type = 'slider';
            else if (cls.includes(' MATRIX ')) q.type = 'matrix';
            else if (cls.includes(' RO ') || cls.includes(' RANK ')) q.type = 'rank';
            else if (cls.includes(' DB ')) q.type = 'db';
            else if (cls.includes(' DD ')) q.type = 'dropdown';
            else if (cls.includes(' META ')) q.type = 'db';  // Qualtrics Meta = descriptive block
            else if (cls.includes(' TIMING ')) q.type = 'db';  // Qualtrics Timing = hidden timer

            // Check for checkbox (MC with checkboxes)
            if (q.type === 'mc' && section.querySelector('input[type="checkbox"]')) {
                q.type = 'checkbox';
            }
            // Qualtrics uses MultipleAnswer class for checkboxes
            if (q.type === 'mc' && section.querySelector('.MultipleAnswer, .MultiAnswer')) {
                q.type = 'checkbox';
            }

            // ── Question text ──
            // Real Qualtrics: .QuestionText, Test server: .question-display
            const display = section.querySelector('.QuestionText, .question-display');
            q.text = display ? display.textContent.trim() : '';

            // ── MC / checkbox options ──
            q.options = [];
            // Real Qualtrics: li.Selection inside ul.ChoiceStructure
            // Horizontal scale (SAVR): labels inside .ScaleSection or .ChoiceStructure without li
            // Test server: div.choice
            let choiceEls = section.querySelectorAll('li.Selection, div.choice, .ChoiceRow');
            // Fallback for horizontal scale: if no standard choices, find all radios and their labels
            if (choiceEls.length === 0) {
                const radios = section.querySelectorAll('input[type="radio"], input[type="checkbox"]');
                const seenTexts = new Set();
                radios.forEach(r => {
                    let text = '';
                    if (r.id) {
                        const labels = document.querySelectorAll('label[for="' + r.id + '"]');
                        for (const l of labels) {
                            const t = l.textContent.trim();
                            if (t && !l.classList.contains('q-radio')) { text = t; break; }
                        }
                    }
                    if (text && !seenTexts.has(text)) {
                        seenTexts.add(text);
                        q.options.push({ text: text, inputId: r.id, inputType: r.type });
                    }
                });
            }
            choiceEls.forEach(choiceEl => {
                // Real Qualtrics: label.SingleAnswer or label.MultipleAnswer or span.LabelWrapper
                // Test server: .choice-label or .choice-content
                const labelText = choiceEl.querySelector(
                    'label.SingleAnswer, label.MultipleAnswer, .LabelWrapper label, ' +
                    '.choice-label, .choice-content, .display-with-image-display'
                );
                const text = labelText ? labelText.textContent.trim() : choiceEl.textContent.trim();
                const input = choiceEl.querySelector('input[type="radio"], input[type="checkbox"]');
                if (text) {
                    q.options.push({
                        text: text,
                        inputId: input ? input.id : '',
                        inputType: input ? input.type : '',
                    });
                }
            });

            // ── Text inputs ──
            q.textInputs = [];
            section.querySelectorAll('textarea, input[type="text"], .InputText').forEach(el => {
                if (el.className && el.className.includes('recaptcha')) return;
                q.textInputs.push({ tag: el.tagName, id: el.id, classes: el.className || '' });
            });

            // ── Images (for attention checks / math CAPTCHAs) ──
            q.hasImage = !!section.querySelector('img:not([src*="logo"]):not([width="1"])');

            // ── Slider info ──
            // Real Qualtrics: uses different slider markup
            const sliderMin = section.querySelector('.slider-min, .MinLabel, .track-min');
            const sliderMax = section.querySelector('.slider-max, .MaxLabel, .track-max');
            if (sliderMin && sliderMax) {
                q.sliderRange = {
                    min: parseInt(sliderMin.textContent.trim()) || 0,
                    max: parseInt(sliderMax.textContent.trim()) || 100
                };
            }
            // Qualtrics multi-row sliders: extract row labels (brand names)
            // These have tracks (.track, [class*="track"]) with labels
            q.sliderRows = [];
            if (q.type === 'slider') {
                // Try many possible label selectors (Qualtrics varies across survey versions)
                const sliderLabelSels = '.Statement, .statement, .LeftLabel, .RowLabel, .BrandLabel, .SliderStatement, .ChoiceDescription, .slider-label';
                section.querySelectorAll(sliderLabelSels).forEach(el => {
                    const t = el.textContent.trim();
                    if (t && t.length > 1 && t.length < 100) q.sliderRows.push(t);
                });
                // Fallback: if no labels found, look for text in table cells next to tracks
                if (q.sliderRows.length === 0) {
                    const tracks = section.querySelectorAll('[class*="track" i], [class*="slider" i]');
                    const seen = new Set();
                    tracks.forEach(track => {
                        let row = track.closest('tr') || track.parentElement;
                        if (!row) return;
                        for (const child of row.children) {
                            if (child.contains(track) || track.contains(child)) continue;
                            const t = child.textContent.trim();
                            if (t && t.length > 1 && t.length < 100 && !/^\\d+$/.test(t) && !seen.has(t)) {
                                seen.add(t);
                                q.sliderRows.push(t);
                            }
                        }
                    });
                }
            }

            // Matrix: rows and columns
            // Real Qualtrics: .ChoiceRow for rows, .Scale th headers for columns
            q.matrixRows = [];
            q.matrixCols = [];
            section.querySelectorAll('.choice-header, .statement, .ChoiceRow .RowLabel, .LeftLabel').forEach(el => {
                const t = el.textContent.trim();
                if (t) q.matrixRows.push(t);
            });
            section.querySelectorAll('.scale-header, .header-label, .Scale .TopLabel, .ColumnLabel').forEach(el => {
                const t = el.textContent.trim();
                if (t) q.matrixCols.push(t);
            });

            // Dropdown options
            q.dropdownOptions = [];
            section.querySelectorAll('select option').forEach(opt => {
                const t = opt.textContent.trim();
                if (t && t !== '-- Click to select --' && t !== '' && t !== '- Select -') {
                    q.dropdownOptions.push(t);
                }
            });

            // Rank items
            // Real Qualtrics: .RankItem or sortable list items
            q.rankItems = [];
            section.querySelectorAll('.rank-item, .draggable-choice, .RankItem, .SortableChoice').forEach(el => {
                const t = el.textContent.trim();
                if (t) q.rankItems.push(t);
            });

            questions.push(q);
        });
        return questions;
    }""")


async def is_end_of_survey(page):
    has_next = await page.locator("#NextButton, #next-button").count() > 0
    if not has_next:
        return True
    content = await page.locator("body").inner_text()
    lower = content.lower()
    if ("thank you" in lower or "thanks" in lower) and ("recorded" in lower or "completed" in lower):
        return True
    return False


async def try_handle_consent_page(page):
    """Handle consent/agreement pages that may not parse as standard questions.
    Looks for radio buttons, checkboxes, or clickable labels containing 'agree' text."""
    try:
        # Look for any clickable element containing agree/consent text
        # Common patterns: radio buttons, checkboxes, labels, links
        consent_selectors = [
            # Radio/checkbox labels with agree text
            "label",
            ".choice",
            ".choice-label",
            ".choice-content",
            # Radio/checkbox inputs near agree text
            ".question-display a",
            # Standalone links or buttons
            "a",
            "button",
        ]

        body_text = await page.locator("body").inner_text()
        body_lower = body_text.lower()

        # Only try consent handling if the page looks like a consent page
        if not any(kw in body_lower for kw in ["agree", "consent", "accept", "acknowledge", "i wish to proceed"]):
            return False

        print(f"  [detected consent/agreement page]")
        await asyncio.sleep(random.uniform(0.1, 0.2))  # brief pause

        # Strategy 1: Find clickable elements with "agree" text (not "do not agree" / "disagree")
        for selector in consent_selectors:
            elements = page.locator(selector)
            count = await elements.count()
            for i in range(count):
                el = elements.nth(i)
                try:
                    text = (await el.inner_text(timeout=2000)).strip().lower()
                except Exception:
                    continue
                # Match "I agree" but not "I do not agree" or "disagree"
                if ("agree" in text or "i accept" in text or "i wish to proceed" in text) \
                   and "do not" not in text and "disagree" not in text and "don't" not in text:
                    if len(text) < 200:  # avoid clicking huge text blocks
                        await human_click(page, el)
                        print(f"  [clicked consent: '{text[:60]}']")
                        return True

        # Strategy 2: Find radio inputs inside question sections and click the first "agree" one
        radios = page.locator("section input[type='radio']")
        radio_count = await radios.count()
        for i in range(radio_count):
            radio = radios.nth(i)
            parent = page.locator(f"label[for='{await radio.get_attribute('id')}']")
            if await parent.count() > 0:
                label_text = (await parent.first.inner_text()).strip().lower()
                if "agree" in label_text and "do not" not in label_text and "disagree" not in label_text:
                    await human_click(page, parent.first)
                    print(f"  [clicked consent radio: '{label_text[:60]}']")
                    return True

        # Strategy 3: Click any unchecked checkbox on a consent page (e.g. "I have read and agree")
        checkboxes = page.locator("section input[type='checkbox']")
        cb_count = await checkboxes.count()
        if cb_count == 1:
            cb = checkboxes.first
            if not await cb.is_checked():
                await human_click(page, cb)
                print(f"  [clicked consent checkbox]")
                return True

        return False
    except Exception as e:
        print(f"  [consent handler error: {e}]")
        return False


# ── Question Handlers ────────────────────────────────────────────────────────

def _section(page, section_id):
    """Locate a section by its id, escaping CSS special characters."""
    return page.locator(f"[id=\"{section_id}\"]")


async def _click_choice(page, choice_el):
    """Click a choice element reliably — targets a VISIBLE label, falls back to input."""
    # Prefer visible text labels — NOT label.q-radio which is aria-hidden on real Qualtrics
    # Real Qualtrics: label.SingleAnswer or label.MultipleAnswer (visible text)
    #   label.q-radio is the hidden custom radio indicator — skip it
    # Test server: .choice-label, .choice-content, or plain label
    label_selectors = [
        "label.SingleAnswer",
        "label.MultipleAnswer",
        ".LabelWrapper label",
        ".choice-label",
        ".choice-content",
    ]
    for sel in label_selectors:
        lbl = choice_el.locator(sel)
        if await lbl.count() > 0:
            try:
                if await lbl.first.is_visible(timeout=1000):
                    await human_click(page, lbl.first)
                    return
            except Exception:
                pass
    # Fallback: any visible label
    all_labels = choice_el.locator("label")
    for li in range(await all_labels.count()):
        try:
            if await all_labels.nth(li).is_visible(timeout=500):
                await human_click(page, all_labels.nth(li))
                return
        except Exception:
            pass
    # Fallback: click the input directly (handles tiny elements)
    inp = choice_el.locator("input[type='radio'], input[type='checkbox']")
    if await inp.count() > 0:
        try:
            await inp.first.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        await inp.first.click(timeout=5000, force=True)
        return
    # Last resort: click the choice element itself
    await human_click(page, choice_el)


def _choices(section):
    """Locate choice elements — handles both real Qualtrics (li.Selection) and test server (div.choice)."""
    return section.locator("li.Selection, div.choice, .ChoiceRow")


async def handle_mc(page, section_id, options, answer):
    section = _section(page, section_id)
    choices = _choices(section)
    count = await choices.count()
    answer_lower = answer.strip().lower()

    # If standard selectors found nothing, use JS to enumerate all radios + labels in this question
    if count == 0:
        print(f"  [mc: no choices via standard selectors, trying JS radio fallback]")
        radio_info = await page.evaluate("""(sectionId) => {
            const section = document.getElementById(sectionId) || document.querySelector('[id="' + sectionId + '"]');
            if (!section) return [];
            const radios = section.querySelectorAll('input[type="radio"]');
            return Array.from(radios).map(r => {
                // Find visible label text for this radio
                let text = '';
                // 1. label[for=id]
                if (r.id) {
                    const labels = document.querySelectorAll('label[for="' + r.id + '"]');
                    for (const l of labels) {
                        const t = l.textContent.trim();
                        if (t && !l.classList.contains('q-radio')) { text = t; break; }
                    }
                }
                // 2. Closest parent with text
                if (!text) {
                    let parent = r.closest('li, td, div.Selection, label, .ScalePoint');
                    if (parent) text = parent.textContent.trim();
                }
                return { id: r.id, name: r.name, text: text };
            }).filter(r => r.text);
        }""", section_id)
        if radio_info:
            print(f"  [mc: found {len(radio_info)} radios via JS: {[r['text'][:30] for r in radio_info]}]")
            best_radio = None
            best_score = 0
            for r in radio_info:
                r_lower = r["text"].strip().lower()
                if r_lower == answer_lower:
                    best_radio = r
                    break
                if answer_lower in r_lower or r_lower in answer_lower:
                    score = min(len(r_lower), len(answer_lower))
                    if score > best_score:
                        best_radio = r
                        best_score = score
            if not best_radio:
                # Fuzzy: pick the one with most word overlap
                answer_words = set(answer_lower.split())
                for r in radio_info:
                    r_words = set(r["text"].strip().lower().split())
                    overlap = len(answer_words & r_words)
                    if overlap > best_score:
                        best_radio = r
                        best_score = overlap
            if not best_radio:
                best_radio = random.choice(radio_info)
                print(f"  (no match, picking random radio)")
            # Click via JS (most reliable for unusual layouts)
            rid = best_radio["id"]
            if rid:
                await page.evaluate(f"""() => {{
                    const r = document.getElementById("{rid}");
                    if (r) {{ r.click(); r.checked = true; r.dispatchEvent(new Event('change', {{bubbles: true}})); }}
                }}""")
                print(f"  [clicked radio: {best_radio['text'][:50]}]")
            else:
                # Click by label text
                label = section.locator(f"label:has-text('{best_radio['text'][:40]}')")
                if await label.count() > 0:
                    await human_click(page, label.first)
            return

    best_match = -1
    best_score = 0
    for i in range(count):
        opt_text = (await choices.nth(i).inner_text()).strip().lower()
        if opt_text == answer_lower:
            best_match = i
            break
        if answer_lower in opt_text or opt_text in answer_lower:
            score = min(len(opt_text), len(answer_lower))
            if score > best_score:
                best_match = i
                best_score = score

    # Simulate scanning — hover over a few options before clicking (skip if only 1 option)
    if count > 2 and best_match >= 0:
        scan_count = min(count, random.randint(2, min(4, count)))
        scan_indices = random.sample(range(count), scan_count)
        if best_match not in scan_indices:
            scan_indices[-1] = best_match
        for idx in scan_indices:
            try:
                await choices.nth(idx).scroll_into_view_if_needed(timeout=2000)
                await asyncio.sleep(random.uniform(0.1, 0.2))
                box = await choices.nth(idx).bounding_box(timeout=2000)
                if box:
                    hover_x = box["x"] + box["width"] * random.uniform(0.2, 0.5)
                    hover_y = box["y"] + box["height"] * 0.5
                    await human_mouse_move(page, hover_x, hover_y)
                    await asyncio.sleep(random.uniform(0.2, 0.6))
            except Exception:
                pass

    if best_match >= 0:
        await _click_choice(page, choices.nth(best_match))
    else:
        idx = random.randint(0, max(0, count - 1))
        await _click_choice(page, choices.nth(idx))
        print(f"  (no match for '{answer[:40]}', picked option {idx})")


async def handle_checkbox(page, section_id, answer):
    section = _section(page, section_id)
    choices = _choices(section)
    count = await choices.count()

    # Parse which options the LLM selected (one per line)
    selected = [line.strip().lower() for line in answer.split("\n") if line.strip()]

    checked_count = 0
    for i in range(count):
        opt_text = (await choices.nth(i).inner_text()).strip().lower()
        for sel in selected:
            if sel in opt_text or opt_text in sel:
                # Pause between selections — person scans and thinks before each pick
                if checked_count > 0:
                    await asyncio.sleep(random.uniform(0.4, 1.0))
                await _click_choice(page, choices.nth(i))
                checked_count += 1
                await asyncio.sleep(random.uniform(0.15, 0.35))
                break


async def handle_text(page, section_id, answer):
    section = _section(page, section_id)

    # Check for multiple text inputs (e.g., Calories/Carbs/Fat/Protein fields)
    all_inputs = section.locator("textarea, input[type='text'], input.InputText")
    input_count = await all_inputs.count()

    if input_count > 1:
        # Multi-input question: find labels for each input and parse answer per field
        field_info = await page.evaluate("""(sectionId) => {
            const section = document.getElementById(sectionId);
            if (!section) return [];
            const inputs = section.querySelectorAll('textarea, input[type="text"], input.InputText');
            return Array.from(inputs).map(inp => {
                let label = '';
                // Try <label for="id">
                if (inp.id) {
                    const lbl = document.querySelector('label[for="' + inp.id + '"]');
                    if (lbl) label = lbl.textContent.trim();
                }
                // Try parent row/container text
                if (!label) {
                    let container = inp.parentElement;
                    for (let i = 0; i < 4 && container; i++) {
                        for (const child of container.children) {
                            if (child.contains(inp)) continue;
                            const t = child.textContent.trim();
                            if (t && t.length > 1 && t.length < 100) { label = t; break; }
                        }
                        if (label) break;
                        container = container.parentElement;
                    }
                }
                return { id: inp.id, label: label };
            });
        }""", section_id)

        labels = [f.get("label", "") for f in field_info]
        print(f"  [multi-input: {input_count} fields: {labels}]")

        # Ask LLM for per-field values
        fields_prompt = "\n".join(f"  - {l}" for l in labels if l)
        multi_answer = await get_answer(
            f"For each field below, give ONLY the numeric value (just the number, nothing else). One per line in the same order:\n{fields_prompt}",
            "te"
        )

        # Parse values — one per line
        values = [line.strip() for line in multi_answer.strip().split("\n") if line.strip()]
        # Extract just numbers from each value
        for i in range(input_count):
            val = values[i] if i < len(values) else "0"
            # Try to extract just the number
            nums = re.findall(r'[\d.]+', val)
            val = nums[0] if nums else val
            try:
                inp = all_inputs.nth(i)
                await human_type(page, inp, val)
                lbl = labels[i] if i < len(labels) else f"field {i}"
                print(f"  [filled '{lbl[:25]}': {val}]")
            except Exception as e:
                print(f"  [multi-input field {i} error: {e}]")
            await asyncio.sleep(random.uniform(0.2, 0.5))
        return

    # Single input
    textarea = all_inputs.first
    if await all_inputs.count() > 0:
        await human_type(page, textarea, answer)
    else:
        print("  (no text input found)")


async def handle_slider(page, section_id, answer, slider_range):
    section = _section(page, section_id)

    # ── Qualtrics multi-row slider (e.g., rate each brand 1-7 with NA) ──
    # These have multiple slider tracks, one per row. No .slider-background class.
    # Detect by looking for Qualtrics slider tracks in the section.
    qualtrics_slider_info = await page.evaluate("""(sectionId) => {
        const section = document.getElementById(sectionId) || document.querySelector('[id="' + sectionId + '"]');
        if (!section) return null;
        const body = section.querySelector('.QuestionBody') || section;

        // Step 1: Find all slider track elements (class-agnostic + Qualtrics-specific)
        const allEls = body.querySelectorAll('*');
        const trackEls = [];
        const seenTracks = new Set();
        for (const el of allEls) {
            const cls = (el.className || '').toString();
            const isTrack = cls.match(/track/i) || cls.match(/SliderBar/i) || cls.match(/slider-bar/i);
            if (!isTrack) continue;
            const rect = el.getBoundingClientRect();
            if (rect.width < 80 || rect.height > 50 || rect.height <= 0) continue;
            let dominated = false;
            for (const existing of seenTracks) {
                if (existing.contains(el) || el.contains(existing)) { dominated = true; break; }
            }
            if (dominated) continue;
            seenTracks.add(el);
            trackEls.push({ el, rect });
        }
        // Also try input[type="range"]
        body.querySelectorAll('input[type="range"]').forEach(el => {
            const rect = el.getBoundingClientRect();
            if (rect.width >= 80) trackEls.push({ el, rect });
        });

        if (trackEls.length === 0) return null;

        // Step 2: For each track, find its label by structural DOM traversal
        function getLabel(trackEl) {
            let container = trackEl;
            for (let i = 0; i < 8; i++) {
                container = container.parentElement;
                if (!container || container === body || container === section) break;
                const tag = container.tagName;
                if (tag === 'TR' || (tag === 'DIV' && container.children.length >= 2)) {
                    // Try known label selectors first (case-insensitive via multiple variants)
                    const labelSels = ['.Statement', '.statement', '.LeftLabel', '.RowLabel',
                                       '.BrandLabel', '.SliderStatement', '.ChoiceDescription',
                                       '.label', '.slider-label', 'td:first-child', 'th:first-child'];
                    for (const sel of labelSels) {
                        try {
                            const lbl = container.querySelector(sel);
                            if (lbl && !trackEl.contains(lbl) && !lbl.contains(trackEl)) {
                                const t = lbl.textContent.trim();
                                if (t && t.length > 1 && t.length < 100) return t;
                            }
                        } catch(e) {}
                    }
                    // Fallback: text from direct children that aren't the track subtree
                    let texts = [];
                    for (const child of container.children) {
                        if (child.contains(trackEl) || trackEl.contains(child)) continue;
                        if (child.querySelector && child.querySelector('input[type="checkbox"]')) continue;
                        const t = child.textContent.trim();
                        if (t && t.length > 1 && t.length < 100 && !/^\\d+$/.test(t)) {
                            texts.push(t);
                        }
                    }
                    if (texts.length > 0) return texts[0];
                    // For <tr>: try each <td>
                    if (tag === 'TR') {
                        for (const td of container.querySelectorAll('td, th')) {
                            if (td.contains(trackEl) || trackEl.contains(td)) continue;
                            if (td.querySelector('input[type="checkbox"]')) continue;
                            const t = td.textContent.trim();
                            if (t && t.length > 1 && t.length < 100 && !/^\\d+$/.test(t)) return t;
                        }
                    }
                }
            }
            return '';
        }

        // Collect all checkboxes with their positions for Y-coordinate matching
        const allCheckboxes = [];
        body.querySelectorAll('input[type="checkbox"]').forEach(cb => {
            const cbRect = cb.getBoundingClientRect();
            if (cbRect.width > 0 && cbRect.height > 0) {
                allCheckboxes.push({ id: cb.id, y: cbRect.y + cbRect.height / 2, x: cbRect.x });
            }
        });

        const rows = trackEls.map(({el, rect}, ri) => {
            const label = getLabel(el);
            // Find nearest NA checkbox by Y-proximity (between this track and next track)
            let naId = '';
            const trackBottomY = rect.y + rect.height;
            const nextTrackY = ri + 1 < trackEls.length ? trackEls[ri + 1].rect.y : Infinity;
            let bestDist = Infinity;
            for (const cb of allCheckboxes) {
                // Checkbox should be below this track but above the next track
                if (cb.y >= trackBottomY - 10 && cb.y < nextTrackY) {
                    const dist = cb.y - trackBottomY;
                    if (dist < bestDist) {
                        bestDist = dist;
                        naId = cb.id;
                    }
                }
            }
            return { label, x: rect.x, y: rect.y, width: rect.width, height: rect.height, naId };
        });

        // Fallback: if structural traversal found no labels, try Y-coordinate pairing
        // Qualtrics often puts labels BELOW tracks as flat siblings
        if (rows.length > 0 && rows.every(r => !r.label)) {
            // Collect all text elements in the body that could be brand labels
            const textEls = [];
            body.querySelectorAll('*').forEach(el => {
                // Only leaf-ish elements (no track/checkbox children)
                if (el.querySelector && (el.querySelector('[class*="track" i]') || el.querySelector('input[type="checkbox"]'))) return;
                const t = el.textContent.trim();
                if (!t || t.length <= 1 || t.length > 80) return;
                if (/^\\d+$/.test(t) || /^(NA|N\\/A)$/i.test(t)) return;
                // Check this element's own text (not children's text) to avoid double-counting
                let ownText = '';
                for (const node of el.childNodes) {
                    if (node.nodeType === 3) ownText += node.textContent.trim();
                }
                // Use either leaf text or elements with mostly own text
                if (el.children.length === 0 || (ownText && ownText.length > 1)) {
                    const rect = el.getBoundingClientRect();
                    if (rect.height > 0 && rect.width > 0) {
                        textEls.push({ text: t, y: rect.y + rect.height / 2, x: rect.x });
                    }
                }
            });

            // Pair each track with the nearest text element BELOW it (label.y > track.y)
            for (let ri = 0; ri < rows.length; ri++) {
                const trackY = rows[ri].y + rows[ri].height;
                let bestText = '';
                let bestDist = Infinity;
                const nextTrackY = ri + 1 < rows.length ? rows[ri + 1].y : Infinity;
                for (const te of textEls) {
                    // Label must be below this track but above the next track
                    if (te.y > trackY && te.y < nextTrackY) {
                        const dist = te.y - trackY;
                        if (dist < bestDist) {
                            bestDist = dist;
                            bestText = te.text;
                        }
                    }
                }
                if (bestText) rows[ri].label = bestText;
            }

            // If still empty, try ABOVE (label.y < track.y)
            if (rows.every(r => !r.label)) {
                for (let ri = 0; ri < rows.length; ri++) {
                    const trackY = rows[ri].y;
                    const prevTrackBottom = ri > 0 ? (rows[ri - 1].y + rows[ri - 1].height) : -Infinity;
                    let bestText = '';
                    let bestDist = Infinity;
                    for (const te of textEls) {
                        if (te.y < trackY && te.y > prevTrackBottom) {
                            const dist = trackY - te.y;
                            if (dist < bestDist) {
                                bestDist = dist;
                                bestText = te.text;
                            }
                        }
                    }
                    if (bestText) rows[ri].label = bestText;
                }
            }
        }

        // Debug info
        let debug = '';
        if (rows.length > 0 && rows.every(r => !r.label)) {
            const firstTrack = trackEls[0].el;
            let p = firstTrack;
            const ancestry = [];
            for (let i = 0; i < 6 && p; i++) {
                ancestry.push(p.tagName + '.' + (p.className || '').toString().replace(/\\s+/g, '.').substring(0, 60));
                p = p.parentElement;
            }
            debug = 'ancestry=' + ancestry.join(' < ');
            const allText = [];
            body.querySelectorAll('*').forEach(el => {
                if (el.children.length === 0) {
                    const t = el.textContent.trim();
                    if (t && t.length > 1 && t.length < 80) allText.push(t);
                }
            });
            debug += ' | texts=' + allText.slice(0, 20).join('; ');
        }

        return { rows, debug };
    }""", section_id)

    if qualtrics_slider_info and qualtrics_slider_info.get("rows"):
        rows = qualtrics_slider_info["rows"]
        labels_found = sum(1 for r in rows if r.get("label"))
        print(f"  [qualtrics slider: {len(rows)} tracks, {labels_found} labels found]")
        if qualtrics_slider_info.get("debug"):
            print(f"  [slider debug: {qualtrics_slider_info['debug'][:300]}]")
        for r in rows[:3]:
            print(f"    row: label='{r.get('label', '')[:40]}' naId='{r.get('naId', '')}'")

        # Parse LLM answer: expect "Brand | number" or "Brand | NA" per line
        row_values = {}
        for line in answer.split("\n"):
            if "|" in line:
                parts = line.split("|", 1)
                brand = parts[0].strip().lower()
                val = parts[1].strip().lower()
                row_values[brand] = val
            elif re.search(r'\d+', line):
                num = re.search(r'\d+', line).group()
                row_values["_default"] = num

        # Determine scale range from question text (default 1-7)
        s_min, s_max = 1, 7
        if slider_range:
            s_min, s_max = slider_range["min"], slider_range["max"]

        for row in rows:
            label = row["label"].lower().strip()
            # Find matching value from LLM answer
            target_val = None
            for ai_label, ai_val in row_values.items():
                if ai_label == "_default":
                    continue
                # Fuzzy match: either label contains the AI label or vice versa
                if ai_label in label or label in ai_label or (len(ai_label) > 3 and any(w in label for w in ai_label.split())):
                    if ai_val == "na" or ai_val == "n/a":
                        # NA checkboxes are unreliable — always use a neutral slider value instead
                        target_val = random.randint(s_min + 1, max(s_min + 2, (s_min + s_max) // 2))
                        print(f"  [slider NA→neutral: {row['label'][:30]} → {target_val}]")
                        break
                    try:
                        target_val = int(ai_val)
                    except ValueError:
                        target_val = None
                    break

            if target_val == -999:
                await asyncio.sleep(random.uniform(0.2, 0.5))
                continue
            if target_val is None:
                # Use default or random variation around midpoint
                default_str = row_values.get("_default", "")
                if default_str:
                    target_val = int(default_str)
                else:
                    target_val = random.randint(s_min + 1, s_max - 1) if s_max - s_min > 2 else (s_min + s_max) // 2

            target_val = max(s_min, min(s_max, target_val))
            ratio = (target_val - s_min) / max(1, s_max - s_min)

            # Click the track at the right position AND set value via JS
            tx = row["x"] + row["width"] * ratio
            ty = row["y"] + row["height"] / 2
            try:
                await human_mouse_move(page, tx, ty)
                await asyncio.sleep(random.uniform(0.05, 0.15))
                # Mouse down + move + up (drag-like) to trigger Qualtrics slider handler
                await page.mouse.down()
                await asyncio.sleep(0.05)
                await page.mouse.move(tx + random.uniform(-2, 2), ty)
                await asyncio.sleep(0.05)
                await page.mouse.up()
                print(f"  [slider: {row['label'][:25]} → {target_val}]")
            except Exception as e:
                print(f"  [slider click failed for {row['label'][:25]}: {e}]")

            # Also set value via JS to ensure Qualtrics registers the answer
            row_idx = rows.index(row)
            await page.evaluate("""(params) => {
                const section = document.getElementById(params.sectionId);
                if (!section) return;
                const inputs = section.querySelectorAll('input[type="hidden"], input[type="text"], input[type="number"]');
                let rowIdx = params.rowIdx;
                for (const inp of inputs) {
                    const id = inp.id || '';
                    const name = inp.name || '';
                    if (id.includes('~' + (rowIdx + 1) + '~') || id.includes('_' + (rowIdx + 1) + '_') ||
                        id.includes('~' + (rowIdx + 1)) || name.includes('[' + (rowIdx + 1) + ']')) {
                        inp.value = params.val.toString();
                        inp.dispatchEvent(new Event('input', {bubbles: true}));
                        inp.dispatchEvent(new Event('change', {bubbles: true}));
                        break;
                    }
                }
                // Also try Qualtrics internal API
                try {
                    if (window.Qualtrics && window.Qualtrics.SurveyEngine) {
                        var qe = window.Qualtrics.SurveyEngine.getInstance(params.sectionId);
                        if (qe && qe.setChoiceValue) qe.setChoiceValue(rowIdx + 1, params.val);
                    }
                } catch(e) {}
            }""", {"sectionId": section_id, "rowIdx": row_idx, "val": target_val})
            await asyncio.sleep(random.uniform(0.3, 0.8))
        return

    # ── Simple single slider (test server format with .slider-background) ──
    slider_bg = section.locator(".slider-background").first
    try:
        await slider_bg.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass

    if not slider_range:
        slider_range = {"min": 0, "max": 100}

    try:
        target_val = int(re.search(r'\d+', answer).group())
    except (AttributeError, ValueError):
        target_val = (slider_range["min"] + slider_range["max"]) // 2
    target_val = max(slider_range["min"], min(slider_range["max"], target_val))

    try:
        box = await slider_bg.bounding_box(timeout=3000)
    except Exception:
        box = None
    if not box:
        print("  (slider bounding box not found)")
        return

    ratio = (target_val - slider_range["min"]) / max(1, slider_range["max"] - slider_range["min"])
    target_x = box["x"] + box["width"] * ratio
    target_y = box["y"] + box["height"] / 2

    # Start from left side, drag to target
    start_x = box["x"] + 10
    await human_mouse_move(page, start_x, target_y)
    await asyncio.sleep(0.1)
    await page.mouse.down()
    await asyncio.sleep(0.05)

    steps = random.randint(10, 18)
    for i in range(steps + 1):
        t = i / steps
        x = start_x + (target_x - start_x) * t + random.gauss(0, 1.5)
        y = target_y + random.gauss(0, 0.8)
        await page.mouse.move(x, y)
        await asyncio.sleep(random.uniform(0.02, 0.04))

    await page.mouse.move(target_x, target_y)
    await asyncio.sleep(0.05)
    await page.mouse.up()


async def handle_matrix(page, section_id, answer, matrix_rows, matrix_cols):
    """Handle matrix/grid questions. AI returns 'row | col' per line."""
    section = _section(page, section_id)

    # Parse AI response into row->col mapping
    row_choices = {}
    for line in answer.split("\n"):
        if "|" in line:
            parts = line.split("|", 1)
            row_text = parts[0].strip().lower()
            col_text = parts[1].strip().lower()
            row_choices[row_text] = col_text

    # For each row in the matrix, find and click the right radio
    rows = section.locator("tr, .choice-row, .matrix-row")
    row_count = await rows.count()

    for i in range(row_count):
        row_el = rows.nth(i)
        row_text_el = row_el.locator(".choice-header, .statement, td:first-child")
        if await row_text_el.count() == 0:
            continue

        row_text = (await row_text_el.first.inner_text()).strip().lower()

        # Find matching col from AI answer
        target_col = None
        for ai_row, ai_col in row_choices.items():
            if ai_row in row_text or row_text in ai_row:
                target_col = ai_col
                break

        if not target_col:
            # Default: pick a middle-ish option
            radios = row_el.locator("input[type='radio']")
            radio_count = await radios.count()
            if radio_count > 0:
                mid = radio_count // 2 + random.randint(-1, 1)
                mid = max(0, min(radio_count - 1, mid))
                await human_click(page, radios.nth(mid))
                await asyncio.sleep(random.uniform(0.05, 0.15))
            continue

        # Find the right column radio
        radios = row_el.locator("input[type='radio']")
        radio_count = await radios.count()
        clicked = False

        # Try matching by column header position
        for ci, col_header in enumerate(matrix_cols):
            if target_col in col_header.lower() or col_header.lower() in target_col:
                if ci < radio_count:
                    await human_click(page, radios.nth(ci))
                    clicked = True
                    break

        if not clicked and radio_count > 0:
            mid = radio_count // 2
            await human_click(page, radios.nth(mid))

        # Pause between rows — person reads next statement before answering
        await asyncio.sleep(random.uniform(0.4, 1.0))


async def handle_dropdown(page, section_id, answer):
    section = _section(page, section_id)
    selects = section.locator("select")
    sel_count = await selects.count()
    if sel_count == 0:
        return

    answer_lines = [l.strip() for l in answer.split("\n") if l.strip()]

    for si in range(sel_count):
        sel = selects.nth(si)
        # Scroll into view and pause like scanning options before picking
        try:
            await sel.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        await asyncio.sleep(random.uniform(0.5, 1.2))
        options = await sel.locator("option").all_inner_texts()
        valid = [o.strip() for o in options if o.strip() and "click to select" not in o.lower()]
        if not valid:
            continue

        matched = False
        # Try the corresponding answer line first (if multi-line answer)
        candidates = [answer_lines[si]] if si < len(answer_lines) else answer_lines
        for line in candidates:
            line_lower = line.lower()
            for opt in valid:
                opt_lower = opt.lower()
                if opt_lower == line_lower or line_lower in opt_lower or opt_lower in line_lower:
                    await sel.select_option(label=opt)
                    matched = True
                    break
            if matched:
                break

        # Fallback: try full answer against this select's options
        if not matched:
            answer_lower = answer.strip().lower()
            for opt in valid:
                opt_lower = opt.lower()
                if answer_lower in opt_lower or opt_lower in answer_lower:
                    await sel.select_option(label=opt)
                    matched = True
                    break

        # Last resort: pick a random valid option so it's not blank
        if not matched:
            await sel.select_option(label=random.choice(valid))

        await asyncio.sleep(random.uniform(0.05, 0.15))


async def handle_rank(page, section_id, answer, rank_items):
    """Handle rank-order via drag and drop. Fallback to clicking rank numbers."""
    section = _section(page, section_id)

    # Try dropdown-based ranking (Qualtrics sometimes uses dropdowns for rank)
    selects = section.locator("select")
    select_count = await selects.count()
    if select_count > 0:
        lines = [l.strip() for l in answer.split("\n") if l.strip()]
        for rank, item_text in enumerate(lines, 1):
            for i in range(select_count):
                sel = selects.nth(i)
                # Check nearby text to match
                parent = sel.locator("..")
                parent_text = (await parent.inner_text()).strip().lower()
                if item_text.lower() in parent_text:
                    await sel.select_option(label=str(rank))
                    await asyncio.sleep(random.uniform(0.05, 0.1))
                    break
        return

    # Fallback: try drag-and-drop items
    draggable_sel = ".rank-item, .draggable-choice, .ui-sortable-handle"
    drag_count = await section.locator(draggable_sel).count()
    if drag_count > 0:
        lines = [l.strip().lower() for l in answer.split("\n") if l.strip()]
        print(f"  [rank: {drag_count} draggable items, attempting drag reorder]")

        # Build desired text order from AI answer
        desired_order = []
        for line in lines:
            desired_order.append(line)

        # Drag each desired item to its target position.
        # Re-query DOM each iteration to avoid stale-index bugs.
        for target_pos, desired_text in enumerate(desired_order):
            # Re-read current DOM order
            draggables = section.locator(draggable_sel)
            current_count = await draggables.count()
            if target_pos >= current_count:
                break

            # Find which current DOM index matches desired_text
            src_idx = None
            for i in range(target_pos, current_count):
                item_text = (await draggables.nth(i).inner_text()).strip().lower()
                if desired_text in item_text or item_text in desired_text:
                    src_idx = i
                    break

            if src_idx is None or src_idx == target_pos:
                continue  # Already in place or not found

            # Drag src to target position
            src = draggables.nth(src_idx)
            dst = draggables.nth(target_pos)
            src_box = await src.bounding_box()
            dst_box = await dst.bounding_box()
            if src_box and dst_box:
                sx = src_box["x"] + src_box["width"] / 2
                sy = src_box["y"] + src_box["height"] / 2
                tx = dst_box["x"] + dst_box["width"] / 2
                ty = dst_box["y"] + dst_box["height"] / 4

                await human_mouse_move(page, sx, sy)
                await asyncio.sleep(0.1)
                await page.mouse.down()
                await asyncio.sleep(0.05)
                await human_mouse_move(page, tx, ty)
                await asyncio.sleep(0.05)
                await page.mouse.up()
                await asyncio.sleep(random.uniform(0.1, 0.2))


async def handle_unknown_with_screenshot(page, section_id, question_text):
    """Fallback: screenshot the question and use vision to answer."""
    section = _section(page, section_id)
    try:
        screenshot = await section.screenshot()
    except Exception:
        screenshot = await page.screenshot()

    print(f"  [using screenshot fallback for unknown question type]")
    answer = get_answer_from_screenshot(screenshot, f"Question text: {question_text}")
    PERSONA["history"].append({"q": question_text[:100], "a": answer[:200]})
    print(f"  [vision answer: {answer[:80]}]")

    interacted = False
    answer_lower = answer.strip().lower()
    answer_lines = [l.strip().lower() for l in answer.split("\n") if l.strip()]

    # 1. Radio buttons — match by text
    radios = section.locator("input[type='radio']")
    if await radios.count() > 0:
        choices = section.locator(".choice")
        count = await choices.count()
        for i in range(count):
            opt_text = (await choices.nth(i).inner_text()).strip().lower()
            if answer_lower in opt_text or opt_text in answer_lower:
                await human_click(page, choices.nth(i))
                interacted = True
                break
        # If no text match, try matching by line in multi-line answer
        if not interacted:
            for line in answer_lines:
                for i in range(count):
                    opt_text = (await choices.nth(i).inner_text()).strip().lower()
                    if line in opt_text or opt_text in line:
                        await human_click(page, choices.nth(i))
                        interacted = True
                        break
                if interacted:
                    break

    # 2. Dropdowns — fill ALL selects in section, not just the first
    if not interacted:
        selects = section.locator("select")
        sel_count = await selects.count()
        if sel_count > 0:
            for si in range(sel_count):
                sel = selects.nth(si)
                options = await sel.locator("option").all_inner_texts()
                valid = [o.strip() for o in options if o.strip() and "click to select" not in o.lower()]
                matched = False
                # Try matching answer text to an option
                for line in answer_lines:
                    for opt in valid:
                        if line in opt.lower() or opt.lower() in line:
                            await sel.select_option(label=opt)
                            matched = True
                            break
                    if matched:
                        break
                if not matched and answer_lower:
                    for opt in valid:
                        if answer_lower in opt.lower() or opt.lower() in answer_lower:
                            await sel.select_option(label=opt)
                            matched = True
                            break
                # Fallback: pick a random valid option so it's not left blank
                if not matched and valid:
                    await sel.select_option(label=random.choice(valid))
                interacted = True
                await asyncio.sleep(random.uniform(0.05, 0.1))

    # 3. Text inputs (all of them, not just first)
    if not interacted:
        text_inputs = section.locator("textarea, input[type='text']")
        ti_count = await text_inputs.count()
        if ti_count > 0:
            # If multi-line answer and multiple inputs, distribute lines across inputs
            for ti_idx in range(ti_count):
                inp = text_inputs.nth(ti_idx)
                cls = await inp.get_attribute("class") or ""
                if "recaptcha" in cls:
                    continue
                text_to_type = answer_lines[ti_idx] if ti_idx < len(answer_lines) else answer
                await human_type(page, inp, text_to_type)
                interacted = True
                await asyncio.sleep(random.uniform(0.05, 0.15))

    # 4. Checkboxes — match lines to checkbox labels
    if not interacted:
        checkboxes = section.locator("input[type='checkbox']")
        cb_count = await checkboxes.count()
        if cb_count > 0:
            choices = section.locator(".choice")
            ch_count = await choices.count()
            if ch_count > 0 and answer_lines:
                for i in range(ch_count):
                    opt_text = (await choices.nth(i).inner_text()).strip().lower()
                    for line in answer_lines:
                        if line in opt_text or opt_text in line:
                            await human_click(page, choices.nth(i))
                            await asyncio.sleep(random.uniform(0.05, 0.1))
                            interacted = True
                            break
            if not interacted:
                await human_click(page, checkboxes.first)
                interacted = True

    # 5. Slider — read actual min/max from DOM labels
    if not interacted:
        slider_bg = section.locator(".slider-background").first
        if await slider_bg.count() > 0:
            try:
                val = int(re.search(r'\d+', answer).group())
                # Read actual range from DOM instead of assuming 0-100
                s_min, s_max = 0, 100
                min_el = section.locator(".slider-min")
                max_el = section.locator(".slider-max")
                if await min_el.count() > 0:
                    try:
                        s_min = int((await min_el.inner_text()).strip())
                    except ValueError:
                        pass
                if await max_el.count() > 0:
                    try:
                        s_max = int((await max_el.inner_text()).strip())
                    except ValueError:
                        pass
                val = max(s_min, min(s_max, val))
                box = await slider_bg.bounding_box()
                if box:
                    ratio = (val - s_min) / max(1, s_max - s_min)
                    ratio = max(0.0, min(1.0, ratio))
                    tx = box["x"] + box["width"] * ratio
                    ty = box["y"] + box["height"] / 2
                    await human_mouse_move(page, tx, ty)
                    await page.mouse.click(tx, ty)
                    interacted = True
            except (AttributeError, ValueError):
                pass

    if not interacted:
        print(f"  [screenshot fallback: could not interact, answer was: {answer[:60]}]")
        try:
            html = await page.content()
            with open(f"screenshots/unknown_widget_{section_id}.html", "w") as hf:
                hf.write(html)
        except Exception:
            pass


# ── Main Survey Loop ─────────────────────────────────────────────────────────

async def _launch_camoufox(profile):
    """Launch Camoufox (Firefox-based anti-detection browser) with C++-level stealth."""
    from camoufox.async_api import AsyncCamoufox
    from browserforge.fingerprints import Screen

    viewport = profile["viewport"]
    tz = profile["timezone"]

    screen = Screen(
        min_width=viewport["width"],
        max_width=viewport["width"],
        min_height=viewport["height"],
        max_height=viewport["height"],
    )

    cm = AsyncCamoufox(
        headless=False,
        humanize=True,
        geoip=False,
        locale="en-US",
        screen=screen,
    )
    browser = await cm.__aenter__()
    context = await browser.new_context(
        viewport=viewport,
        locale="en-US",
        timezone_id=tz,
        extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
    )
    page = await context.new_page()
    return cm, browser, context, page


async def _launch_chromium(profile):
    """Launch Chromium via patchright/playwright with JS stealth patches."""
    pw = await async_playwright().start()

    ua = profile["ua"]
    viewport = profile["viewport"]
    tz = profile["timezone"]
    platform = profile["platform"]

    browser = await pw.chromium.launch(
        headless=False,
        channel="chrome",
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
        ],
    )
    context = await browser.new_context(
        user_agent=ua,
        viewport=viewport,
        locale="en-US",
        timezone_id=tz,
        extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
    )

    # Anti-detection: ABSOLUTE MINIMUM — any Object.defineProperty triggers reCAPTCHA Enterprise
    # Real Chrome (channel="chrome") + headless=False already provides real GPU, plugins, platform, etc.
    # ONLY remove the webdriver flag — everything else is already correct on real Chrome.
    await context.add_init_script("""
        delete Object.getPrototypeOf(navigator).webdriver;
    """)

    page = await context.new_page()
    return pw, browser, context, page


async def run_survey():
    profile = random.choice(BROWSER_PROFILES)
    ua = profile.get("ua", "")
    viewport = profile["viewport"]
    tz = profile["timezone"]
    platform_name = profile.get("platform", "")

    # Launch browser based on engine choice
    pw_instance = None
    cm_instance = None

    if BROWSER_ENGINE == "camoufox":
        print(f"[engine: camoufox (Firefox anti-detection, C++-level stealth)]")
        cm_instance, browser, context, page = await _launch_camoufox(profile)
    else:
        engine_label = "patchright" if BROWSER_ENGINE == "patchright" else "playwright"
        print(f"[engine: {engine_label} + JS stealth patches]")
        pw_instance, browser, context, page = await _launch_chromium(profile)

    try:
        print(f"Persona: {PERSONA['name']}, {PERSONA['age']}, {PERSONA['occupation']} in {PERSONA['location']}")
        if ua:
            print(f"UA: {ua[:60]}...")
        print(f"Viewport: {viewport['width']}x{viewport['height']}, TZ: {tz}")
        print(f"Survey: {SURVEY_URL}\n")

        await page.goto(SURVEY_URL)
        await page.wait_for_load_state("networkidle")

        # Wait for reCAPTCHA Enterprise scripts to load (invisible v3 — scores behavior)
        # Must warm up AFTER scripts load so behavior gets scored
        try:
            await page.wait_for_function(
                "() => !!window.grecaptcha || !!document.querySelector('script[src*=\"recaptcha\"]')",
                timeout=5000,
            )
            await asyncio.sleep(random.uniform(0.5, 1.0))
        except Exception:
            pass  # No reCAPTCHA — that's fine

        # Human warmup — simulate a real person landing on the page
        # reCAPTCHA Enterprise v3 scores based on mouse/scroll/time behavior
        await _human_warmup(page)
        # Extra dwell time — reCAPTCHA v3 penalizes fast bot-like page transitions
        await asyncio.sleep(random.uniform(1.0, 2.5))

        # Solve any visible CAPTCHAs if present on initial page (v2 checkbox style)
        await solve_captchas(page)

        page_num = 0
        answered_qids = set()  # track answered questions to avoid double-answering on validation retry

        while True:
            page_num += 1

            try:
                end_check = await is_end_of_survey(page)
            except Exception:
                print(f"\n=== Survey likely complete (page closed) ===")
                break

            if end_check:
                print(f"\n=== Survey complete (page {page_num}) ===")
                try:
                    await page.screenshot(path=f"screenshots/result_page_{page_num}.png", timeout=5000)
                except Exception:
                    pass
                break

            # Dismiss any modal dialogs (session expired, etc.) before proceeding
            await dismiss_modals(page)

            # Solve any CAPTCHAs present at page start
            try:
                await solve_captchas(page)
            except Exception as e:
                if "closed" in str(e).lower() or "target" in str(e).lower():
                    print(f"  [page died during CAPTCHA solve, breaking]")
                    break

            try:
                questions = await parse_qualtrics_page(page)
            except Exception as e:
                if "closed" in str(e).lower() or "target" in str(e).lower():
                    print(f"  [page died during parse, breaking]")
                    break
                questions = []
            # Debug: check what DOM elements exist
            if not questions:
                debug = await page.evaluate("""() => ({
                    questionOuter: document.querySelectorAll('.QuestionOuter').length,
                    sectionQuestion: document.querySelectorAll('section.question').length,
                    nextBtn: !!document.querySelector('#NextButton'),
                    bodySnippet: document.body.innerText.substring(0, 200),
                    url: window.location.href
                })""")
                print(f"\n--- Page {page_num} (0 questions) --- DEBUG: {debug['questionOuter']} QuestionOuter, {debug['sectionQuestion']} section.question, URL: {debug['url']}")
                print(f"  Body: {debug['bodySnippet'][:100]}")
            else:
                print(f"\n--- Page {page_num} ({len(questions)} questions) ---")
            try:
                await page.screenshot(path=f"screenshots/page_{page_num}.png", timeout=5000)
            except Exception:
                pass

            # Handle consent/agreement pages (may have 0 parsed questions or only db blocks)
            answerable = [q for q in questions if q.get("text") and q["type"] != "db"]
            if not answerable:
                handled_consent = await try_handle_consent_page(page)
                if handled_consent:
                    print(f"  [consent page handled]")
                elif not questions:
                    # Empty page (CAPTCHA-only, splash, or transition page) — try clicking Next
                    print(f"  [no questions on page, clicking Next to advance]")
                    await _click_next_after_captcha(page)
                    continue

            for q in questions:
                qtype = q["type"]
                qtext = q["text"]
                qid = q["id"]

                if not qtext or qtype == "db":
                    print(f"  [skip: {qtext[:50] if qtext else '(empty)'}]")
                    continue

                if qid in answered_qids:
                    print(f"  [skip: already answered {qid}]")
                    continue

                # Verify page is still alive before each question
                try:
                    await page.evaluate("1")
                except Exception:
                    print(f"  [page died before handling {qtype}, breaking out]")
                    break

                print(f"  [{qtype}] {qtext[:70]}...")

                await reading_delay(qtext)
                await maybe_scroll(page)
                n_opts = len(q.get("options", []) or []) + len(q.get("matrixCols", []) or []) + len(q.get("dropdownOptions", []) or [])
                await think_delay(qtype, num_options=n_opts, text_length=len(qtext))

                options = [o["text"] for o in q.get("options", [])] if q.get("options") else None
                slider_range = q.get("sliderRange")
                matrix_rows = q.get("matrixRows", [])
                matrix_cols = q.get("matrixCols", [])
                dropdown_opts = q.get("dropdownOptions", [])
                rank_items = q.get("rankItems", [])

                try:
                    if qtype == "mc":
                        if not options:
                            print(f"  [mc but no options parsed, raw: {q.get('options', 'MISSING')}]")
                        answer = await get_answer(qtext, qtype, options)
                        await handle_mc(page, qid, options, answer)

                    elif qtype == "checkbox" and options:
                        answer = await get_answer(qtext, qtype, options)
                        await handle_checkbox(page, qid, answer)

                    elif qtype == "te":
                        # If question has an image (math CAPTCHA / attention check), use vision
                        if q.get("hasImage"):
                            section_el = _section(page, qid)
                            try:
                                screenshot = await section_el.screenshot()
                                answer = await asyncio.to_thread(
                                    get_answer_from_screenshot, screenshot,
                                    f"This is a math/attention check. Solve any math problem shown and give ONLY the numeric answer."
                                )
                                # Extract just the number from the answer
                                nums = re.findall(r'\d+', answer)
                                answer = nums[0] if nums else answer
                                print(f"  [vision math answer: {answer}]")
                            except Exception as e:
                                print(f"  [vision fallback failed: {e}]")
                                answer = await get_answer(qtext, qtype)
                        else:
                            answer = await get_answer(qtext, qtype)
                        await handle_text(page, qid, answer)

                    elif qtype == "slider":
                        # For multi-row sliders, pass row labels as options so LLM knows what to rate
                        slider_rows = q.get("sliderRows", [])
                        slider_opts = slider_rows if slider_rows else options
                        answer = await get_answer(qtext, qtype, options=slider_opts, slider_range=slider_range)
                        await handle_slider(page, qid, answer, slider_range)

                    elif qtype == "matrix":
                        opts_for_prompt = matrix_cols if matrix_cols else options
                        answer = await get_answer(qtext, qtype, opts_for_prompt, matrix_rows=matrix_rows)
                        await handle_matrix(page, qid, answer, matrix_rows, matrix_cols)

                    elif qtype == "dropdown":
                        opts = dropdown_opts if dropdown_opts else options
                        answer = await get_answer(qtext, "dropdown", opts)
                        await handle_dropdown(page, qid, answer)

                    elif qtype == "rank":
                        items = rank_items if rank_items else (options or [])
                        answer = await get_answer(qtext, "rank", items)
                        await handle_rank(page, qid, answer, items)

                    else:
                        await handle_unknown_with_screenshot(page, qid, qtext)

                    answered_qids.add(qid)
                except Exception as e:
                    err_str = str(e)
                    print(f"  [ERROR handling {qtype}: {err_str}]")
                    # If browser/page died, break immediately — no point retrying
                    if "closed" in err_str.lower() or "target" in err_str.lower():
                        print(f"  [browser/page died, breaking out of question loop]")
                        break
                    # Don't mark as answered — will retry on next loop
                    try:
                        await page.screenshot(path=f"screenshots/error_page_{page_num}_{qid}.png", timeout=5000)
                    except Exception:
                        pass
                await asyncio.sleep(random.uniform(0.1, 0.3))

            # Remember current question IDs to detect page advance
            current_qids = set(q["id"] for q in questions if q.get("id"))

            # Click Next
            try:
                await asyncio.sleep(random.uniform(0.05, 0.15))
                next_btn = page.locator("#NextButton, #next-button")
                if await next_btn.count() > 0:
                    # Snapshot current body text to detect changes (Qualtrics uses AJAX)
                    try:
                        pre_body = await page.evaluate("() => document.body.innerText.substring(0, 300)")
                    except Exception:
                        pre_body = ""

                    try:
                        await next_btn.scroll_into_view_if_needed(timeout=3000)
                    except Exception:
                        pass
                    await asyncio.sleep(random.uniform(0.1, 0.3))
                    try:
                        await human_click(page, next_btn)
                    except Exception:
                        # Fallback: JS click (handles cases where human_click fails)
                        print(f"  [Next button human_click failed, using JS click]")
                        await page.evaluate("() => { const btn = document.getElementById('NextButton') || document.getElementById('next-button'); if (btn) btn.click(); }")

                    # Wait for page transition — works for both full-reload and AJAX
                    # Strategy: wait for body text to change OR new network requests to settle
                    for _wait_i in range(20):  # up to 10 seconds
                        await asyncio.sleep(0.5)
                        try:
                            post_body = await page.evaluate("() => document.body.innerText.substring(0, 300)")
                            if post_body != pre_body:
                                break  # DOM changed — page advanced
                        except Exception:
                            break  # page navigated away
                    try:
                        await page.wait_for_load_state("networkidle", timeout=5000)
                    except Exception:
                        pass
                    await asyncio.sleep(random.uniform(0.2, 0.5))

                    # Dismiss modals and solve any CAPTCHAs if present after page advance
                    await dismiss_modals(page)
                    await solve_captchas(page)

                    # Detect stuck splash page — Qualtrics reCAPTCHA Enterprise may block
                    try:
                        body_now = await page.evaluate("() => document.body.innerText.substring(0, 300)")
                    except Exception:
                        body_now = ""
                    if "click the button to continue" in body_now.lower():
                        print(f"  [splash page didn't advance — retrying with more human behavior]")
                        splash_retries = getattr(run_survey, '_splash_retries', 0) + 1
                        run_survey._splash_retries = splash_retries
                        if splash_retries > 3:
                            print("  [Giving up after 3 splash retries]")
                            break
                        await _human_warmup(page)
                        await asyncio.sleep(random.uniform(1.0, 2.0))
                        page_num -= 1
                        continue

                    # Check for validation errors (required questions missed)
                    # Only count VISIBLE errors with actual text — Qualtrics puts hidden
                    # .ValidationError divs on every question as placeholders.
                    validation_error = page.locator(".ValidationError, .survey-q-err, [class*='error-message']")
                    err_text = ""
                    ve_count = await validation_error.count()
                    for _vi in range(ve_count):
                        _vel = validation_error.nth(_vi)
                        try:
                            if await _vel.is_visible(timeout=1000):
                                _vt = (await _vel.inner_text(timeout=1000)).strip()
                                if _vt:
                                    err_text = _vt
                                    break
                        except Exception:
                            pass
                    if err_text:
                        print(f"  [VALIDATION ERROR: {err_text[:80]}]")
                        try:
                            await page.screenshot(path=f"screenshots/validation_error_page_{page_num}.png", timeout=5000)
                        except Exception:
                            pass

                        # Bot verification failure — reload and warm up again
                        if "verification failed" in err_text.lower():
                            print("  [Bot verification failed — reloading with more human behavior]")
                            global _captcha_fail_count
                            _captcha_fail_count = 0  # Reset CAPTCHA counter on reload
                            verification_retries = getattr(run_survey, '_verif_retries', 0) + 1
                            run_survey._verif_retries = verification_retries
                            if verification_retries > 3:
                                print("  [Giving up after 3 verification retries]")
                                break
                            await page.goto(SURVEY_URL)
                            await page.wait_for_load_state("networkidle")
                            # Wait for reCAPTCHA Enterprise to load before warmup
                            try:
                                await page.wait_for_function(
                                    "() => !!window.grecaptcha || !!document.querySelector('script[src*=\"recaptcha\"]')",
                                    timeout=5000,
                                )
                            except Exception:
                                pass
                            await asyncio.sleep(random.uniform(1.0, 2.0))
                            await _human_warmup(page)
                            await asyncio.sleep(random.uniform(1.5, 3.0))
                            await _human_warmup(page)  # extra warmup
                            await asyncio.sleep(random.uniform(1.0, 2.0))
                            await solve_captchas(page)
                            # After solving CAPTCHA, click Next to advance past the CAPTCHA page
                            await _click_next_after_captcha(page)
                            page_num = 0
                            answered_qids.clear()
                            continue

                        # Don't increment page_num, re-parse and retry this page
                        # Clear answered_qids so questions can be re-answered after validation error
                        validation_retry_count = getattr(run_survey, '_val_retry', 0) + 1
                        run_survey._val_retry = validation_retry_count
                        if validation_retry_count > 3:
                            print(f"  [Giving up on validation after {validation_retry_count} retries — force-clicking Next]")
                            run_survey._val_retry = 0
                            # Force click Next via JS to skip this question
                            await page.evaluate("() => { const btn = document.getElementById('NextButton'); if (btn) btn.click(); }")
                            await asyncio.sleep(2.0)
                            try:
                                await page.wait_for_load_state("networkidle", timeout=5000)
                            except Exception:
                                pass
                        else:
                            answered_qids.clear()
                            page_num -= 1
                        continue

                    # Verify page actually advanced by checking if QIDs changed
                    try:
                        new_questions = await parse_qualtrics_page(page)
                        new_qids = set(q["id"] for q in new_questions if q.get("id"))
                        if new_qids and new_qids == current_qids:
                            print(f"  [WARNING: page did not advance, same QIDs detected]")
                            try:
                                await page.screenshot(path=f"screenshots/stuck_page_{page_num}.png", timeout=5000)
                            except Exception:
                                pass
                            # Try clicking Next again
                            await asyncio.sleep(random.uniform(0.3, 0.6))
                            await human_click(page, next_btn)
                            try:
                                await page.wait_for_load_state("networkidle", timeout=15000)
                            except Exception:
                                pass
                            await asyncio.sleep(random.uniform(0.3, 0.5))
                    except Exception:
                        pass  # Page may have navigated away (end of survey)

                    # Page advanced successfully — clear answered tracker
                    answered_qids.clear()
                    run_survey._val_retry = 0

                else:
                    print("No next button found, survey may be complete.")
                    break
            except Exception:
                print("Page closed after clicking Next, survey likely complete.")
                break

            if page_num > 100:
                print("Safety limit (100 pages)")
                break

        await asyncio.sleep(1)

    finally:
        # Clean up browser resources regardless of success/failure
        try:
            await context.close()
        except Exception:
            pass
        try:
            await browser.close()
        except Exception:
            pass
        if pw_instance:
            try:
                await pw_instance.stop()
            except Exception:
                pass
        if cm_instance:
            try:
                await cm_instance.__aexit__(None, None, None)
            except Exception:
                pass

    # Save responses
    with open("survey_responses.json", "w") as f:
        json.dump(PERSONA["history"], f, indent=2)
    print(f"\nSaved {len(PERSONA['history'])} responses to survey_responses.json")

    # Cost estimate (Claude Sonnet 4 on OpenRouter: ~$3/M input, ~$15/M output)
    input_cost = _usage["prompt_tokens"] / 1_000_000 * 3.0
    output_cost = _usage["completion_tokens"] / 1_000_000 * 15.0
    total_cost = input_cost + output_cost
    print(f"\n--- API Usage ---")
    print(f"  LLM calls: {_usage['calls']}")
    print(f"  Input tokens: {_usage['prompt_tokens']:,}")
    print(f"  Output tokens: {_usage['completion_tokens']:,}")
    print(f"  Estimated cost: ${total_cost:.4f}")

    # Save run metadata for reproducibility
    import platform as _platform
    metadata = {
        "seed": SEED,
        "model": LLM_MODEL,
        "temperature": LLM_TEMPERATURE,
        "survey_url": SURVEY_URL,
        "browser_engine": BROWSER_ENGINE,
        "browser_profile": profile,
        "python_version": sys.version,
        "os": _platform.platform(),
        "num_responses": len(PERSONA["history"]),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "usage": _usage,
        "estimated_cost_usd": round(total_cost, 4),
    }
    with open("run_metadata.json", "w") as f:
        json.dump(metadata, f, indent=2)
    print(f"Saved run metadata to run_metadata.json")


if __name__ == "__main__":
    os.makedirs("screenshots", exist_ok=True)
    asyncio.run(run_survey())
