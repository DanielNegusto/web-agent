from typing import Dict, List, Optional

def xpath_to_playwright_locator(xpath: str) -> str:
    return f"xpath={xpath}"

def pick_best_element(elements: List[Dict]) -> Optional[Dict]:
    scored = []
    for e in elements:
        score = 0
        if e.get('text'):
            score += 3
        if e.get('href'):
            score += 2
        if e.get('type') == 'submit':
            score -= 4
        bbox = e.get('bbox') or {}
        score += ((bbox.get('w') or 0) * (bbox.get('h') or 0)) / 1000
        scored.append((score, e))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1] if scored else None
