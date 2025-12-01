import asyncio
import json
import os
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
from agent.main import PersistentAgent
from agent.memory import Memory

app = FastAPI()
static_dir = os.path.join(os.path.dirname(__file__), 'static')
app.mount('/static', StaticFiles(directory=static_dir), name='static')

manager = None
agent_instance = None
event_queue = None

class ConnectionManager:
    def __init__(self):
        self.active = set()
        self.lock = asyncio.Lock()
    async def connect(self, ws: WebSocket):
        await ws.accept();
        async with self.lock:
            self.active.add(ws)
    async def disconnect(self, ws: WebSocket):
        async with self.lock:
            self.active.discard(ws)
    async def broadcast(self, msg: dict):
        data = json.dumps(msg, ensure_ascii=False)
        async with self.lock:
            for ws in list(self.active):
                try:
                    await ws.send_text(data)
                except Exception:
                    pass

manager = ConnectionManager()

class BroadcastMemory(Memory):
    def __init__(self, q: asyncio.Queue, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._q = q
    def push(self, record):
        super().push(record)
        try:
            self._q.put_nowait(record)
        except Exception:
            pass

async def event_broadcaster(q: asyncio.Queue):
    while True:
        ev = await q.get()
        await manager.broadcast({'type':'event','payload':ev})

async def start_agent():
    global agent_instance, event_queue
    if agent_instance:
        return agent_instance
    event_queue = asyncio.Queue(maxsize=1000)
    agent = PersistentAgent()
    agent.memory = BroadcastMemory(event_queue, max_items=500)
    loop = asyncio.get_event_loop()
    loop.create_task(agent.run())
    loop.create_task(event_broadcaster(event_queue))
    agent_instance = agent
    return agent

@app.on_event('startup')
async def on_start():
    await start_agent()

@app.get('/')
async def index():
    return FileResponse(os.path.join(static_dir, 'index.html'))

@app.websocket('/ws')
async def ws_endpoint(ws: WebSocket):
    await manager.connect(ws)
    try:
        await ws.send_text(json.dumps({'type':'status','payload':'connected'}))
        while True:
            msg = await ws.receive_text()
            try:
                data = json.loads(msg)
            except Exception:
                data = {'cmd': msg}
            cmd = data.get('cmd') or data.get('command')
            if cmd:
                agent = await start_agent()
                if hasattr(agent, 'user_queue'):
                    agent.user_queue.put(cmd)
                    await ws.send_text(json.dumps({'type':'ack','payload':cmd}))
                else:
                    agent.memory.push({'user_cmd_ws': cmd})
                    await ws.send_text(json.dumps({'type':'ack','payload':cmd}))
    except WebSocketDisconnect:
        await manager.disconnect(ws)

@app.post('/task')
async def post_task(r: Request):
    body = await r.json()
    goal = body.get('goal')
    if not goal:
        return {'status':'error','message':'no goal'}
    agent = await start_agent()
    if hasattr(agent, 'user_queue'):
        agent.user_queue.put(goal)
    else:
        agent.memory.push({'user_cmd': goal})
    return {'status':'ok'}

@app.post('/command')
async def post_command(r: Request):
    body = await r.json()
    cmd = body.get('cmd','')
    agent = await start_agent()
    if cmd.lower() in ('stop','cancel'):
        agent.current_task_cancel_event.set()
        return {'status':'ok','message':'stop requested'}
    if cmd.lower() in ('exit','shutdown'):
        agent.current_task_cancel_event.set(); agent.running = False
        return {'status':'ok','message':'shutdown requested'}
    return {'status':'error','message':'unknown'}

@app.get('/download/log')
async def download_log():
    p = os.path.join(os.getcwd(),'agent.log')
    if os.path.exists(p):
        return FileResponse(p, media_type='text/plain', filename='agent.log')
    return {'status':'error','message':'log not found'}

def run_web(host='0.0.0.0', port=8000):
    uvicorn.run('agent.web_server:app', host=host, port=port, reload=False)

if __name__ == '__main__':
    run_web()
