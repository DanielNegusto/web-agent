import os
import json
import re

from dotenv import load_dotenv
from openai import OpenAI, APIError

load_dotenv()

OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
if not OPENAI_API_KEY:
    raise RuntimeError('OPENAI_API_KEY not set')
client = OpenAI(api_key=OPENAI_API_KEY)
MODEL = os.getenv('OPENAI_MODEL', 'gpt-4o-mini')
MAX_PAYLOAD_CHARS = int(os.getenv('MAX_PAYLOAD_CHARS','6000'))

def _prepare_payload(goal: str, snapshot: dict, memory_history: list):
    snap = dict(snapshot)
    snap.pop('screenshot', None)
    goal_short = goal.strip()[:400]
    title = (snap.get('title') or '')[:200]
    url = snap.get('url') or ''
    visible = (snap.get('visible_text') or '')[:1200]
    elements = snap.get('elements', [])[:12]
    for e in elements:
        if 'text' in e:
            e['text'] = e['text'][:150]
    payload = {'goal': goal_short, 'page': {'title': title, 'url': url, 'visible_text': visible, 'elements': elements}, 'previous': memory_history[-6:]}
    s = json.dumps(payload, ensure_ascii=False)
    if len(s) > MAX_PAYLOAD_CHARS:
        payload['page']['visible_text'] = payload['page']['visible_text'][:500]
        payload['page']['elements'] = payload['page']['elements'][:6]
    return payload

def ask_action_sync(goal: str, snapshot: dict, memory_history: list):
    system = (
        "You are an autonomous web agent's decision engine.\n"
        "You receive a GOAL (what the user wants), and a PAGE SNAPSHOT describing visible elements.\n"
        "You MUST return a single JSON object (and nothing else) describing the next action.\n"
        "Schema: {action: string, xpath?: string, text?: string, url?: string, reason?: string}\n"
        "Allowed actions: click, type, navigate, extract_text, screenshot, confirm, done.\n"
        "Constraints: Do NOT use any hard-coded assumptions about sites. Determine which element to interact with from provided elements list (each element includes an xpath). If referring to an element, prefer returning its xpath. If you cannot find what to do, return {\"action\":\"done\"}.\n"
    )
    payload = _prepare_payload(goal, snapshot, memory_history)
    user_content = json.dumps(payload, ensure_ascii=False)
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role":"system","content":system},{"role":"user","content":user_content}],
            temperature=0.15,
            max_tokens=700,
        )
    except APIError as e:
        print('OpenAI API error:', e)
        return {'action': 'done', 'reason':'api_error'}
    text = resp.choices[0].message.content
    m = re.search(r"\{[\s\S]*\}", text)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            return {'action':'done','reason':'parse_error'}
    return {'action':'done','reason':'no_json'}
