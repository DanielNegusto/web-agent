import asyncio
import os
import logging
import threading
from queue import Queue, Empty
from dotenv import load_dotenv
from typing import Optional

from agent.browser_controller import BrowserController
from agent.llm_driver import ask_action_sync
from agent.selector_utils import xpath_to_playwright_locator, pick_best_element
from agent.memory import Memory

load_dotenv()
MAX_STEPS = int(os.getenv('MAX_STEPS','60'))
LLM_TIMEOUT = float(os.getenv('LLM_TIMEOUT','12.0'))

logging.basicConfig(filename='agent.log', level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s', encoding='utf-8')
logger = logging.getLogger('agent')

user_queue = Queue()
def input_thread():
    while True:
        try:
            s = input().strip()
            user_queue.put(s)
        except Exception:
            continue
threading.Thread(target=input_thread, daemon=True).start()

class PersistentAgent:
    def __init__(self):
        self.browser: Optional[BrowserController] = None
        self.page = None
        self.current_task_cancel_event = asyncio.Event()
        self.running = True
        self.memory = Memory()
        # expose user_queue for web ui
        self.user_queue = user_queue

    async def start_browser(self):
        try:
            if self.browser:
                await self.browser.close()
            self.browser = BrowserController(headful=True)
            await self.browser.start()
            self.page = await self.browser.new_page()
            try:
                await self.page.goto('https://www.google.com')
            except Exception:
                pass
            logger.info('Browser started')
        except Exception as e:
            logger.exception('Failed to start browser: %s', e)
            self.browser = None
            self.page = None

    async def ensure_browser(self):
        if not self.browser:
            await self.start_browser()
        return self.browser is not None and self.page is not None

    async def run(self):
        await self.start_browser()
        print('Persistent agent started. Enter goals or type exit')
        logger.info('Persistent agent started')
        while self.running:
            try:
                cmd = user_queue.get_nowait()
            except Empty:
                cmd = None

            if cmd:
                cmd_lower = cmd.lower()
                if cmd_lower in ('exit','quit'):
                    print('Shutting down...')
                    self.current_task_cancel_event.set()
                    self.running = False
                    break
                if cmd_lower in ('stop','cancel'):
                    print('Stopping current task...')
                    self.current_task_cancel_event.set()
                    await asyncio.sleep(0.2)
                    self.current_task_cancel_event = asyncio.Event()
                    continue
                goal = cmd
                print(f'Received goal: {goal}')
                logger.info('Goal: %s', goal)
                await self.handle_goal_loop(goal)
                continue

            await asyncio.sleep(0.5)

        try:
            if self.browser:
                await self.browser.close()
        except Exception:
            pass
        print('Agent stopped')

    async def handle_goal_loop(self, goal: str):
        self.current_task_cancel_event = asyncio.Event()
        self.memory.push({'system_goal': goal, 'status': 'started'})
        if not await self.ensure_browser():
            print('Browser unavailable, aborting goal')
            return
        page = self.page

        # high level loop: LLM decides actions based on snapshot
        for step in range(MAX_STEPS):
            if self.current_task_cancel_event.is_set():
                print('Task cancelled')
                self.memory.push({'system_goal': goal, 'status': 'cancelled', 'step': step})
                break
            try:
                snap = await self.browser.snapshot(page, max_elements=20)
            except Exception as e:
                logger.exception('Snapshot failed: %s', e)
                await asyncio.sleep(1)
                continue

            try:
                action = await asyncio.wait_for(asyncio.to_thread(ask_action_sync, goal, snap, self.memory.last(12)), timeout=LLM_TIMEOUT)
            except asyncio.TimeoutError:
                logger.warning('LLM timeout')
                self.memory.push({'step': step, 'action': 'llm_timeout'})
                await asyncio.sleep(1)
                continue
            except Exception as e:
                logger.exception('LLM call error: %s', e)
                self.memory.push({'step': step, 'action': 'llm_error', 'error': str(e)})
                await asyncio.sleep(1)
                continue

            logger.info('Step %d action: %s', step, action)
            act = (action or {}).get('action')
            if act == 'done' and step < 2:
                logger.info('Ignored premature done')
                await asyncio.sleep(0.5)
                continue

            if act == 'navigate':
                url = action.get('url')
                if url:
                    try:
                        await page.goto(url)
                        self.memory.push({'step': step, 'action': 'navigate', 'url': url})
                    except Exception as e:
                        logger.error('Navigate failed: %s', e)
            elif act == 'click':
                xpath = action.get('xpath')
                if not xpath:
                    candidate = pick_best_element(snap.get('elements', []))
                    xpath = candidate.get('xpath') if candidate else None
                if xpath:
                    try:
                        await page.locator(xpath_to_playwright_locator(xpath)).click(timeout=8000)
                        self.memory.push({'step': step, 'action': 'click', 'xpath': xpath})
                    except Exception as e:
                        logger.error('Click failed: %s', e)
                        self.memory.push({'step': step, 'action': 'click_failed', 'error': str(e)})
            elif act == 'type':
                xpath = action.get('xpath')
                text = action.get('text','')
                if xpath:
                    try:
                        await page.locator(xpath_to_playwright_locator(xpath)).fill(text)
                        self.memory.push({'step': step, 'action': 'type', 'xpath': xpath, 'text': text})
                    except Exception as e:
                        logger.error('Type failed: %s', e)
            elif act == 'extract_text':
                xpath = action.get('xpath')
                if xpath:
                    try:
                        txt = await page.locator(xpath_to_playwright_locator(xpath)).inner_text()
                        print('Extracted:', txt[:400])
                        self.memory.push({'step': step, 'action': 'extract_text', 'text': txt})
                    except Exception as e:
                        logger.error('Extract failed: %s', e)
            elif act == 'screenshot':
                try:
                    buf = await page.screenshot(full_page=True)
                    path = f'screenshot_step_{step}.png'
                    with open(path,'wb') as f:
                        f.write(buf)
                    print('Saved', path)
                    self.memory.push({'step': step, 'action': 'screenshot', 'path': path})
                except Exception as e:
                    logger.error('Screenshot failed: %s', e)
            elif act == 'confirm':
                reason = action.get('reason','Confirm?')
                print('Confirmation requested:', reason)
                print('Type YES to confirm:')
                ans = input().strip()
                if ans.lower() == 'yes':
                    self.memory.push({'step': step, 'action': 'confirm', 'result': 'confirmed'})
                else:
                    self.memory.push({'step': step, 'action': 'confirm', 'result': 'denied'})
            elif act == 'done':
                print('Agent reported done')
                self.memory.push({'system_goal': goal, 'status': 'done'})
                break
            else:
                logger.info('Unknown action: %s', act)
                await asyncio.sleep(0.6)

            await asyncio.sleep(0.6)

        self.current_task_cancel_event = asyncio.Event()
        print('Ready for next goal')
        return

async def main_entry():
    agent = PersistentAgent()
    await agent.run()

if __name__ == '__main__':
    try:
        asyncio.run(main_entry())
    except KeyboardInterrupt:
        print('Interrupted')
