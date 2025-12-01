import asyncio
import os
from playwright.async_api import async_playwright

USER_DATA_DIR = os.environ.get('USER_DATA_DIR', './user_data')

class BrowserController:
    def __init__(self, headful=True):
        self.headful = headful
        self.playwright = None
        self.context = None

    async def start(self):
        self.playwright = await async_playwright().start()
        self.context = await self.playwright.chromium.launch_persistent_context(
            user_data_dir=USER_DATA_DIR,
            headless=not self.headful,
            args=['--start-maximized']
        )
        # auto-dismiss dialogs
        self.context.on('page', lambda page: page.on('dialog', lambda d: asyncio.create_task(d.dismiss())))

    async def new_page(self):
        if not self.context:
            raise RuntimeError('Browser not started')
        return await self.context.new_page()

    async def close(self):
        if self.context:
            await self.context.close()
        if self.playwright:
            await self.playwright.stop()

    async def snapshot(self, page, max_elements=20):
        """Return compact snapshot suitable for LLM (strip heavy binary data)."""
        try:
            title = await page.title()
        except Exception:
            title = ''
        try:
            url = page.url
        except Exception:
            url = ''
        try:
            visible_text = await page.evaluate('() => (document.body && document.body.innerText) ? document.body.innerText.slice(0,5000) : ""')
        except Exception:
            visible_text = ''
        try:
            screenshot = await page.screenshot(full_page=False)
        except Exception:
            screenshot = None
        js = r"""
(maxCount) => {
  const all = Array.from(document.querySelectorAll('a, button, input, textarea, [role="button"], [onclick]'));
  const vis = all.filter(e => {
    const rect = e.getBoundingClientRect();
    return rect.width>6 && rect.height>6;
  }).slice(0, maxCount);
  return vis.map(e => {
    const rect = e.getBoundingClientRect();
    return {
      tag: e.tagName.toLowerCase(),
      text: (e.innerText || e.value || e.getAttribute('aria-label') || e.getAttribute('title') || '').trim().slice(0,200),
      aria: e.getAttribute('aria-label') || null,
      name: e.getAttribute('name') || null,
      type: e.getAttribute('type') || null,
      href: e.getAttribute('href') || null,
      bbox: {x: rect.x, y: rect.y, w: rect.width, h: rect.height},
      xpath: (function(el){
        if(el.id) return 'id("'+el.id+'")';
        const parts = [];
        while(el && el.nodeType===1){
          let nb=0; let sib=el.previousSibling;
          while(sib){ if(sib.nodeType===1 && sib.nodeName===el.nodeName) nb++; sib=sib.previousSibling; }
          const idx = nb ? '['+(nb+1)+']' : '';
          parts.unshift(el.nodeName.toLowerCase()+idx);
          el=el.parentNode;
        }
        return '/'+parts.join('/');
      })(e)
    }
  });
}
        """
        try:
            elements = await page.evaluate(js, max_elements)
        except Exception:
            elements = []
        return {'title': title, 'url': url, 'visible_text': visible_text[:4000], 'screenshot': screenshot, 'elements': elements}
