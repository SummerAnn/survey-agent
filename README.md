# Qualtrics Survey Agent

An AI agent that completes Qualtrics surveys end-to-end with human-like behavior.

## What it does

- Opens a real browser, navigates to a Qualtrics survey, and answers every question
- Generates answers from a fixed persona ("Mia", 24, Chicago) using Claude Sonnet 4 via OpenRouter
- Handles: multiple choice, checkboxes, text entry, sliders, matrix/Likert, dropdowns, rank order, and reCAPTCHA v2
- Simulates human behavior: bezier-curve mouse movements, realistic typing with occasional typos, reading/thinking delays

## Setup

### 1. Clone the repo

```bash
git clone <this-repo-url>
cd survey_agent
```

### 2. Create a virtual environment (Python 3.11+)

```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 4. Set your OpenRouter API key

Get a key at https://openrouter.ai (needs access to `anthropic/claude-sonnet-4`).

```bash
cp .env.example .env
# Edit .env and paste your real key
```

Or export it directly:

```bash
export OPENROUTER_API_KEY=sk-or-v1-your-key-here
```

## Run

```bash
# Run against a specific Qualtrics survey
python survey_agent.py "https://chicagobooth.az1.qualtrics.com/jfe/form/SV_xxxxx"

# Run against the default practice survey
python survey_agent.py
```

A browser window will open. The agent navigates the survey, answers each question, clicks Next, and saves all responses to `survey_responses.json` when done.

## Options

Set these as environment variables or in your `.env` file:

| Variable | Default | Description |
|---|---|---|
| `SEED` | random | Fixed seed for deterministic Python-side randomness |
| `LLM_MODEL` | `anthropic/claude-sonnet-4` | OpenRouter model ID |
| `LLM_TEMPERATURE` | `0.8` | LLM sampling temperature |
| `BROWSER_ENGINE` | `patchright` | `patchright`, `camoufox`, or `playwright` |

### Reproducing a run

Python-side randomness (browser profile, timing, typos) is seeded. To reproduce:

```bash
SEED=42 python survey_agent.py "https://..."
```

LLM output will still vary slightly across runs due to sampling temperature. Set `LLM_TEMPERATURE=0` for near-deterministic LLM responses.

## Cost

Each run costs roughly $0.02-0.10 in OpenRouter API credits depending on survey length.

## Requirements

- Python 3.11+
- macOS, Linux, or Windows (any OS supported by Playwright)
- An OpenRouter API key
