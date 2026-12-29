"""Short-lived public browser sessions. No personal profile, local files or debug socket."""
import asyncio
import base64
import os
import html
import json
import re
import secrets
from collections import deque
from contextlib import AsyncExitStack
import socket

import aiohttp
from playwright.async_api import async_playwright, Error as BrowserError
from starlette.responses import JSONResponse
from yarl import URL
from .web import MAX_BYTES, public_socket

IDLE = 300
LIMIT = 4
sessions = {}


def checked(value):
    url = URL(value)
    if url.scheme not in ('http','https') or not url.host or url.user is not None or url.port not in (80,443):
        raise ValueError('Public HTTP(S) only')
    return url


def event_summary(name, event):
    # Do not copy request bodies, headers, cookies or query strings into logs.
    item = {'method':name}
    for field in ('requestId','type','timestamp','errorText'):
        if field in event:
            item[field] = event[field]
    resource = event.get('request') or event.get('response') or {}
    if resource:
        item['url'] = resource.get('url','').split('?')[0].split('#')[0][:300]
        item.update({k:resource[k] for k in ('status','mimeType') if k in resource})
        if 'method' in resource:
            item['httpMethod'] = resource['method']
    if 'args' in event:
        item['message'] = ' '.join(str(x.get('value',x.get('type','')))[:200] for x in event['args'][:4])[:500]
    if 'exceptionDetails' in event:
        item['message'] = event['exceptionDetails'].get('text','')[:300]
    return item


class Session:
    def __init__(self, owner):
        self.owner = owner
        self.stack = AsyncExitStack()
        self.busy = True
        self.timer = None
        self.post = None
        self.dialog = None
        self.events = []
        self.files = {}
        self.debuggers = {}
        self.expected_download = None
        self.remaining = 0

    async def start(self):
        # Chrome and its HTTP client share a lifetime, not a cookie jar.
        client = aiohttp.ClientSession(connector=aiohttp.TCPConnector(family=socket.AF_INET, socket_factory=public_socket, limit=8),
            cookie_jar=aiohttp.DummyCookieJar(), timeout=aiohttp.ClientTimeout(total=12), trust_env=False)
        self.client = await self.stack.enter_async_context(client)
        pw = await self.stack.enter_async_context(async_playwright())
        self.browser = await pw.chromium.launch(executable_path=os.environ.get('LTG_CHROME'), chromium_sandbox=True,
            env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}, proxy={'server':'http://127.0.0.1:1','bypass':'<-loopback>'},
            args=['--mute-audio','--disable-quic','--disable-background-networking',
                  '--force-webrtc-ip-handling-policy=disable_non_proxied_udp','--host-resolver-rules=MAP * ~NOTFOUND'])
        self.stack.push_async_callback(self.browser.close)
        self.ctx = await self.browser.new_context(accept_downloads=True, service_workers='block')
        self.stack.push_async_callback(self.ctx.close)
        self.ctx.set_default_timeout(8500)
        await self.ctx.route('**/*', self.route)
        await self.ctx.route_web_socket('**/*', lambda ws: ws.close())
        self.ctx.on('dialog', self.handle_dialog)
        self.ctx.on('page', self.limit_tabs)
        self.page = await self.ctx.new_page()

    async def guard_download(self, download):
        if download.page != self.expected_download:
            await download.cancel()
            await download.delete()
        else:
            self.expected_download = None

    async def limit_tabs(self, page):
        page.on('download', self.guard_download)
        if len(self.ctx.pages) > 6:
            await page.close()

    async def handle_dialog(self, dialog):
        answer, self.dialog = self.dialog, None
        self.events.append({'dialog':dialog.type,'message':dialog.message[:300], 'accepted':answer is not None})
        del self.events[:-5]
        if answer is None:
            await dialog.dismiss()
        else:
            await dialog.accept(answer)

    async def route(self, route):
        r = route.request
        try:
            if not self.busy or self.remaining <= 0 or r.resource_type not in ('document','script','stylesheet','xhr','fetch','image','font','other'):
                return await route.abort()
            self.remaining -= 1
            url = checked(r.url)
            data = None
            if r.method == 'POST' and self.post == url.origin() and checked(r.frame.url).origin() == self.post:
                self.post = None  # one explicitly armed, same-origin request
                data = r.post_data_buffer or b''
                if len(data) > MAX_BYTES:
                    return await route.abort()
            elif r.method != 'GET':
                return await route.abort()
            headers = {k:v for k,v in (await r.all_headers()).items() if k in ('accept','accept-language','user-agent','content-type','cookie','origin','referer')}
            async with self.client.request(r.method, url, headers=headers, data=data, allow_redirects=False) as response:
                body = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        return await route.abort()
                # Let Chromium apply cookies, origins, CSP and CORS. Never relay proxy headers.
                safe = {k.lower():v for k,v in response.headers.items() if k.lower() in (
                    'content-type','content-disposition','content-security-policy','location','x-frame-options',
                    'access-control-allow-origin','access-control-allow-credentials','x-content-type-options','referrer-policy')}
                status = response.status
                if status in (301,302,303,307,308) and 'location' in safe:
                    # Playwright skips routing after a fulfilled 30x. Force a new
                    # navigation through the public socket filter, never replay POST.
                    dest = checked(str(url.join(URL(safe.pop('location')))))
                    if r.resource_type != 'document' or (r.method=='POST' and status in (307,308)):
                        return await route.abort()
                    safe = {'content-type':'text/html; charset=utf-8', 'referrer-policy':'no-referrer'}
                    status = 200
                    body = f'<html data-ltg-redirect><meta http-equiv="refresh" content="0;url={html.escape(str(dest),quote=True)}"></html>'.encode()
                if 'Set-Cookie' in response.headers:
                    safe['set-cookie'] = '\n'.join(response.headers.getall('Set-Cookie'))
                await route.fulfill(status=status,headers=safe,body=bytes(body))
        except (BrowserError, aiohttp.ClientError, TimeoutError, ValueError):
            try:
                await route.abort()
            except BrowserError:
                pass

    async def ready(self):
        await self.page.wait_for_load_state('domcontentloaded')
        await self.page.wait_for_function("() => document.documentElement && !document.documentElement.hasAttribute('data-ltg-redirect')")

    async def goto(self, url):
        response = await self.page.goto(str(checked(url)),wait_until='domcontentloaded',timeout=14000)
        await self.ready()
        if response and response.status >= 400:
            raise ValueError('Page returned HTTP error')

    def file(self, name, content):
        if not content or len(content) > MAX_BYTES or len(self.files) >= 5:
            raise ValueError('Empty or oversized file, or session file limit reached')
        key = secrets.token_urlsafe(9)
        self.files[key] = content
        return {'file':key,'name':name[:120],'bytes':len(content)}

    async def devtools(self, step):
        # One protocol session per tab keeps node IDs and enabled domains valid
        # across calls. Never offer arbitrary browser, file or target commands.
        from .web import METHODS
        page = self.page
        method = step.get('method')
        params = step.get('params', {})
        if step['action']=='cdp' and (not isinstance(method,str) or method not in METHODS):
            return {'error':'Unsupported CDP method for this isolated tab','supported':METHODS}
        if not isinstance(params,dict) or len(json.dumps(params))>16000:
            return {'error':'CDP params must be an object up to 16000 characters'}
        if page not in self.debuggers:
            channel = await self.ctx.new_cdp_session(page)
            events = deque(maxlen=64)
            self.debuggers[page] = channel, events
            page.once('close', lambda *_: self.debuggers.pop(page,None))
            for event in ('Network.requestWillBeSent','Network.responseReceived','Network.loadingFailed',
                          'Runtime.consoleAPICalled','Runtime.exceptionThrown','Page.loadEventFired'):
                channel.on(event, lambda e, name=event: events.append(event_summary(name,e)))
        channel, events = self.debuggers[page]
        if step['action']=='cdp_events':
            batch = [events.popleft() for _ in range(min(16,len(events)))]
            return {'events':batch,'remaining':len(events)}
        if method=='DOM.getDocument' and params.get('depth',1) not in (0,1,2,3):
            return {'error':'Use DOM depth 0 through 3, then query specific nodes'}
        if method=='Runtime.evaluate' and set(params)-{'expression','awaitPromise','returnByValue','silent','throwOnSideEffect'}:
            return {'error':'Use a page expression without privileged runtime options'}
        if method in ('Network.enable','Runtime.enable','Page.enable') and params:
            return {'error':'Enable with empty parameters'}
        try:
            result = await channel.send(method,params)
        except BrowserError:
            return {'error':f'{method} failed; check parameters and current tab or document IDs'}
        if len(json.dumps(result))>24000:
            return {'error':'CDP result too large; narrow the query'}
        return result

    async def act(self, step):
        page = self.page
        op = step['action']
        text = step.get('text','')
        selector = step.get('selector')
        if selector:
            if len(selector)>300 or '>>' in selector:
                raise ValueError('CSS only')
            target = page.locator('css='+selector)
        elif op in ('click','fill','wait','select','check','hover','upload','download','read'):
            raise ValueError('Missing selector')
        if op in ('goto','new_tab'):
            if op == 'new_tab':
                if len(self.ctx.pages)>=6:
                    raise ValueError('Tab limit')
                self.page = await self.ctx.new_page()
            await self.goto(step['url'])
        elif op == 'switch':
            self.page = self.ctx.pages[step['index']]
        elif op == 'close_tab' and len(self.ctx.pages)>1:
            await page.close()
            self.page = self.ctx.pages[-1]
        elif op in ('back','forward','reload'):
            await getattr(page, {'back':'go_back','forward':'go_forward','reload':'reload'}[op])(wait_until='domcontentloaded')
        elif op in ('click','hover','check'):
            await getattr(target,op)()
        elif op == 'wait':
            await target.wait_for(state='visible')
        elif op == 'fill':
            if await target.evaluate("e=>e.type==='password'||e.type==='file'"):
                raise ValueError('No credential or file field filling')
            await target.fill(text)
        elif op == 'select':
            return await target.select_option(value=text)
        elif op == 'press':
            await page.keyboard.press(text)
        elif op == 'scroll':
            await page.evaluate('dy=>window.scrollBy(0,dy)',step.get('pixels',700))
        elif op == 'read':
            return (await target.inner_text())[:4000]
        elif op == 'dialog' and text in ('accept','dismiss'):
            self.dialog = step.get('prompt','') if text=='accept' else None
        elif op == 'screenshot':
            return self.file('viewport.jpg',await page.screenshot(type='jpeg',quality=85,timeout=6500))
        elif op == 'download':
            self.expected_download = page
            async with page.expect_download() as event:
                await target.click()
            dl = await event.value
            try:
                path = await dl.path()
                if path.stat().st_size > MAX_BYTES:
                    raise ValueError('Download too large')
                return self.file(dl.suggested_filename,path.read_bytes())
            finally:
                await dl.delete()
        elif op == 'upload':
            name = step['name']
            if not re.fullmatch(r'[\w.-]{1,100}',name) or name in ('.','..'):
                raise ValueError('Filename only')
            data = self.files[step['file']] if 'file' in step else base64.b64decode(step['base64'],validate=True)
            await target.set_input_files({'name':name,'mimeType':'application/octet-stream','buffer':data})
        elif op == 'file':
            data = self.files[step['file']]
            start = step.get('offset',0)
            chunk = data[start:start+12000]
            if not chunk:
                raise ValueError('Bad offset')
            return {'base64':base64.b64encode(chunk).decode(),'next':start+len(chunk) if start+len(chunk)<len(data) else None}
        elif op == 'evaluate':
            # Page JS only. Do not expose Python, browser process or raw CDP to clients.
            return await page.evaluate('source=>JSON.stringify((0,eval)(source))?.slice(0,4000)',text)
        elif op in ('cdp','cdp_events'):
            return await self.devtools(step)
        elif op == 'metrics':
            cdp = await self.ctx.new_cdp_session(page)
            try:
                return (await cdp.send('Page.getLayoutMetrics'))['cssContentSize']
            finally:
                await cdp.detach()
        else:
            raise ValueError('Unsupported action')

    async def run(self, data):
        self.remaining = 160
        self.events.clear()
        if data.get('url'):
            await self.goto(data['url'])
        if data.get('allow_post') is True:
            self.post = checked(self.page.url).origin()
        results = []
        for step in data.get('steps',[]):
            value = await self.act(step)
            results.append(value)
            if isinstance(value,dict) and 'error' in value:
                break
            if self.page.is_closed():
                self.page = self.ctx.pages[-1]
        page = self.page
        await self.ready()
        checked(page.url)
        text = await page.locator('body').inner_text()
        controls = await page.locator('a[href],button,input,select,textarea').evaluate_all(
            "els => els.filter(e=>e.getClientRects().length).slice(0,40).map(e=>({tag:e.localName,id:e.id.slice(0,100),name:(e.name||'').slice(0,100),label:(e.innerText||e.placeholder||e.ariaLabel||(e.type==='button'&&e.value)||'').slice(0,100)}))")
        return {'url':page.url[:2048],'title':(await page.title())[:500],'text':text[:16000], 'controls':controls,
                'completed':sum(not isinstance(v,dict) or 'error' not in v for v in results),'results':results,'dialogs':self.events,'truncated':len(text)>16000,
                'tabs':[p.url[:2048] for p in self.ctx.pages], 'active':self.ctx.pages.index(page)}


async def discard(key):
    session = sessions.pop(key,None)
    if session:
        if session.timer:
            session.timer.cancel()
        await session.stack.aclose()


async def shutdown():
    await asyncio.gather(*(discard(key) for key in list(sessions)),return_exceptions=True)


async def browse(data):
    if not isinstance(data,dict) or not isinstance(data.get('steps',[]),list) or len(data.get('steps',[])) > 24 or not isinstance(data.get('session',''),str):
        return JSONResponse({'error':'Invalid browser arguments'},422)
    persistent = bool(data.get('session'))
    if not persistent and any(isinstance(s,dict) and s.get('action') in ('screenshot','download') for s in data.get('steps',[])):
        return JSONResponse({'error':'Files require a session'},422)
    owner, key = ('stdio', data['session']) if persistent else (None,'new')
    opening = key=='new'
    if opening:
        if not data.get('url') or len(sessions)>=LIMIT or data.get('close'):
            return JSONResponse({'error':'URL required or browser capacity reached'}, 422)
        key = secrets.token_urlsafe(32)
        session = sessions[key] = Session(owner)
    else:
        session = sessions.get(key)
        if not session or not owner or session.owner != owner or session.busy:
            return JSONResponse({'error':'Session unavailable'}, 409)
        session.busy = True
        session.timer.cancel()
    keep = False
    try:
        if data.get('close'):
            return JSONResponse({'closed':True})
        async with asyncio.timeout(17):
            if opening:
                await session.start()
            result = await session.run(data)
            if persistent:
                result['session'] = key
            response = JSONResponse(result)
            keep = persistent
            return response
    except (ValueError, KeyError, IndexError, TypeError, TimeoutError, BrowserError, aiohttp.ClientError, OSError):
        return JSONResponse({'error':'Browser action failed or blocked; session closed'},422)
    finally:
        session.post = session.dialog = None
        session.busy = False
        if keep:
            def expire():
                if session.busy or session.timer is not timer:
                    return
                session.busy = True
                asyncio.create_task(discard(key))
            timer = session.timer = asyncio.get_running_loop().call_later(IDLE, expire)
        else:
            await discard(key)
