# cairn browser client - drives any CDP-compatible browser.
# No browser binary is bundled: point DEVIN_BROWSER_BIN at a
# Chromium/Chrome executable, or set DEVIN_CDP_PORT to attach to
# an already-running browser. Profile is created EMPTY at runtime --
# never commit a populated profile (passwords/history/bookmarks live
# inside it). See docs/browser.md.

from playwright.sync_api import sync_playwright
import os
import sys
import socket
import subprocess
import time
import json
import base64
import urllib.request
import websocket
import atexit

WORKSPACE = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR = os.path.join(WORKSPACE, "profile")
SCREENSHOTS_DIR = os.path.join(WORKSPACE, "screenshots")
DOWNLOADS_DIR = os.path.join(WORKSPACE, "downloads")
CDP_PORT = int(os.environ.get('DEVIN_BROWSER_CDP_PORT',
                              os.environ.get('DEVIN_CDP_PORT', '9225')))
PID_FILE = os.path.join(WORKSPACE, "browser.pid")
BROWSER_LOG = os.path.normpath(os.path.join(WORKSPACE, "..", "memory", "browser_log.jsonl"))

def _find_chromium():
    """Resolve a Chromium-family executable. Order:
    DEVIN_BROWSER_BIN env -> browser/bin/*/chrome* -> PATH."""
    env = os.environ.get('DEVIN_BROWSER_BIN')
    if env and os.path.exists(env):
        return env
    bindir = os.path.join(WORKSPACE, 'bin')
    if os.path.isdir(bindir):
        for root, _dirs, files in os.walk(bindir):
            for name in ('chrome', 'chrome.exe', 'chromium',
                         'chromium.exe', 'headless_shell',
                         'headless_shell.exe'):
                cand = os.path.join(root, name)
                if name in files and os.path.exists(cand):
                    return cand
    for name in ('chrome', 'chromium', 'google-chrome',
                 'google-chrome-stable', 'chrome.exe', 'chromium.exe'):
        from shutil import which
        hit = which(name)
        if hit:
            return hit
    return None
ACTIVE_TAB_FILE = os.path.join(WORKSPACE, "active_tab.json")

os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
os.makedirs(DOWNLOADS_DIR, exist_ok=True)


def _current_url():
    try:
        tabs = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{CDP_PORT}/json", timeout=2).read())
        pages = [t for t in tabs if t.get("type") == "page"]
        return pages[0].get("url", "") if pages else ""
    except Exception:
        return ""


def _blog_cmd(t0, failed):
    try:
        rec = {
            "ts": int(time.time()), "tool": "browser.py",
            "cmd": sys.argv[1] if len(sys.argv) > 1 else "-",
            "args": [a[:200] for a in sys.argv[2:]],
            "ms": int((time.time() - t0) * 1000),
            "failed": bool(failed),
        }
        u = _current_url()
        if u:
            rec["url"] = u[:300]
        with open(BROWSER_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


class Browser:
    """Browser manager - singleton pattern."""

    _instance = None
    _playwright = None
    _browser = None
    _page = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @staticmethod
    def is_running():
        """Check if browser is running."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            return s.connect_ex(('127.0.0.1', CDP_PORT)) == 0

    @classmethod
    def _connect_cdp(cls, playwright):
        """Connect Playwright to this fork's local CDP endpoint."""
        endpoint = f"http://127.0.0.1:{CDP_PORT}"
        return playwright.chromium.connect_over_cdp(
            endpoint,
            headers={"Origin": endpoint}
        )

    @classmethod
    def start_server(cls):
        """Start browser if not running."""
        if cls.is_running():
            print(f"[OK] Browser already running on port {CDP_PORT}")
            return True

        chromium = _find_chromium()
        if not chromium:
            print("[ERROR] No Chromium-family binary found.")
            print("Set DEVIN_BROWSER_BIN=/path/to/chrome, or drop a")
            print("build into browser/bin/. Alternatively launch any")
            print(f"Chromium yourself with --remote-debugging-port="
                  f"{CDP_PORT} and use the")
            print("other commands directly (attach mode).")
            return False

        os.makedirs(PROFILE_DIR, exist_ok=True)
        args = [
            chromium,
            f"--remote-debugging-port={CDP_PORT}",
            f"--user-data-dir={PROFILE_DIR}",
            f"--remote-allow-origins={os.environ.get('DEVIN_CDP_ALLOW_ORIGINS', 'http://127.0.0.1:' + str(CDP_PORT))}",
            "--disable-blink-features=AutomationControlled",
            "--disable-infobars",
            "--disable-session-crashed-bubble",
            "--hide-crash-restore-bubble",
            "--no-first-run",
            "--no-default-browser-check",
            "--start-maximized"
        ]
        lang = os.environ.get('DEVIN_BROWSER_LANG')
        if lang:
            args.insert(2, f"--lang={lang}")

        popen_kw = {}
        if os.name == 'nt':
            popen_kw['creationflags'] = (subprocess.DETACHED_PROCESS |
                                         subprocess.CREATE_NEW_PROCESS_GROUP)
        proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **popen_kw
        )

        with open(PID_FILE, 'w') as f:
            f.write(str(proc.pid))

        for _ in range(30):
            if cls.is_running():
                print(f"[OK] Browser started (PID: {proc.pid})")
                return True
            time.sleep(0.5)

        print("[ERROR] Browser failed to start")
        return False

    @classmethod
    def stop_server(cls):
        """Stop browser gracefully."""
        if not cls.is_running():
            print("[OK] Browser not running")
            return

        def wait_stopped(timeout):
            deadline = time.time() + timeout
            while time.time() < deadline:
                if not cls.is_running():
                    return True
                time.sleep(0.25)
            return not cls.is_running()

        def listener_pids():
            pids = set()
            try:
                import psutil
                for conn in psutil.net_connections(kind='tcp'):
                    if conn.status == 'LISTEN' and conn.laddr and conn.laddr.port == CDP_PORT and conn.pid:
                        pids.add(int(conn.pid))
            except Exception:
                pass
            return pids

        p = None
        try:
            p = sync_playwright().start()
            browser = cls._connect_cdp(p)
            browser.close()
        except Exception:
            pass
        finally:
            try:
                if p is not None:
                    p.stop()
            except Exception:
                pass

        if not wait_stopped(10):
            pids = set()
            if os.path.exists(PID_FILE):
                try:
                    with open(PID_FILE, 'r') as f:
                        pids.add(int(f.read().strip()))
                except Exception:
                    pass
            pids.update(listener_pids())
            for pid in sorted(pids):
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
                except Exception:
                    pass
            wait_stopped(10)

        # Clean up PID file (move to _trash if exists)
        if os.path.exists(PID_FILE):
            import shutil
            trash = os.path.join(WORKSPACE, '_trash')
            os.makedirs(trash, exist_ok=True)
            shutil.move(PID_FILE, os.path.join(trash, f'browser_{int(time.time())}.pid'))

        if cls.is_running():
            print(f"[WARN] Browser still running on port {CDP_PORT}")
        else:
            print("[OK] Browser stopped")

    @classmethod
    def _load_active_tab(cls):
        """Load active tab keyword from file."""
        if os.path.exists(ACTIVE_TAB_FILE):
            try:
                with open(ACTIVE_TAB_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                return data.get('keyword')
            except Exception:
                pass
        return None

    @classmethod
    def _save_active_tab(cls, keyword):
        """Save active tab keyword to file."""
        with open(ACTIVE_TAB_FILE, 'w', encoding='utf-8') as f:
            json.dump({'keyword': keyword}, f)

    @classmethod
    def connect(cls):
        """Connect to browser, returns page object. Respects active tab from switch."""
        if not cls.is_running():
            if not cls.start_server():
                return None

        if cls._page is not None:
            try:
                cls._page.url
                return cls._page
            except Exception:
                cls.disconnect()

        cls._playwright = sync_playwright().start()
        cls._browser = cls._connect_cdp(cls._playwright)

        # Try to connect to saved active tab
        keyword = cls._load_active_tab()
        if keyword:
            for ctx in cls._browser.contexts:
                for page in ctx.pages:
                    if keyword.lower() in page.url.lower() or keyword.lower() in page.title().lower():
                        cls._page = page
                        cls._setup_auto_inject(cls._page)
                        cls._inject_helpers(cls._page)
                        return cls._page

        # Fallback: first page
        context = cls._browser.contexts[0] if cls._browser.contexts else cls._browser.new_context()
        cls._page = context.pages[0] if context.pages else context.new_page()

        cls._setup_auto_inject(cls._page)
        cls._inject_helpers(cls._page)

        return cls._page

    @classmethod
    def _setup_auto_inject(cls, page):
        """Auto-inject helpers on every new document."""
        try:
            client = page.context.new_cdp_session(page)
            client.send('Page.addScriptToEvaluateOnNewDocument', {
                'source': cls._get_helpers_script()
            })
        except Exception:
            pass

    @classmethod
    def _get_helpers_script(cls):
        return '''
            if (window.__browserHelpers) return;
            window.__browserHelpers = true;
            window.__refMap = window.__refMap || {};
            window.__refCounter = window.__refCounter || 0;

            window.__readPage = () => ({
                title: document.title,
                url: location.href,
                text: document.body?.innerText?.slice(0, 3000) || '',
                headings: Array.from(document.querySelectorAll('h1,h2,h3')).map(h => h.innerText).slice(0, 15),
                links: document.querySelectorAll('a').length,
                forms: document.querySelectorAll('form').length,
                inputs: document.querySelectorAll('input,select,textarea').length
            });

            window.__getElements = (sel) => {
                const elements = document.querySelectorAll(sel || 'a, button, input, select, textarea, [role="button"], [onclick]');
                return Array.from(elements).map((el, idx) => {
                    let ref = null;
                    for (const [k, v] of Object.entries(window.__refMap)) {
                        if (v.deref?.() === el || v === el) { ref = k; break; }
                    }
                    if (!ref) {
                        ref = 'ref_' + (++window.__refCounter);
                        window.__refMap[ref] = typeof WeakRef !== 'undefined' ? new WeakRef(el) : el;
                    }
                    return {
                        ref: ref,
                        tag: el.tagName.toLowerCase(),
                        type: el.type || null,
                        text: (el.innerText || el.value || el.placeholder || '').slice(0, 100),
                        href: el.href || null,
                        name: el.name || null,
                        id: el.id || null
                    };
                });
            };

            window.__clickRef = (ref) => {
                const entry = window.__refMap[ref];
                const el = entry?.deref?.() || entry;
                if (el) { el.click(); return true; }
                return false;
            };
        '''

    @classmethod
    def _inject_helpers(cls, page):
        try:
            page.evaluate('() => { ' + cls._get_helpers_script() + ' }')
        except Exception:
            pass  # extensions (e.g. Language Reactor) may block cross-origin eval

    @classmethod
    def disconnect(cls):
        """Disconnect from browser (keeps it running)."""
        if cls._browser:
            cls._browser.close()
            cls._browser = None
        if cls._playwright:
            cls._playwright.stop()
            cls._playwright = None
        cls._page = None

    # === Tabs (shared browser) ===

    @classmethod
    def tabs(cls):
        """List all open tabs."""
        data = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{CDP_PORT}/json').read())
        return [{'title': t.get('title', ''), 'url': t.get('url', ''), 'id': t.get('id', '')}
                for t in data if t.get('type') == 'page']

    @classmethod
    def new_tab(cls, url='about:blank'):
        """Open a new tab (agent-owned)."""
        # Get browser websocket
        version = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{CDP_PORT}/json/version').read())
        ws = websocket.create_connection(version['webSocketDebuggerUrl'])
        ws.send(json.dumps({'id': 1, 'method': 'Target.createTarget', 'params': {'url': url}}))
        result = json.loads(ws.recv())
        ws.close()
        target_id = result.get('result', {}).get('targetId', '')
        print(f"[OK] New tab: {url} (id: {target_id})")
        return target_id

    @classmethod
    def switch_tab(cls, keyword):
        """Switch to tab by keyword in title or URL. Persists across CLI calls."""
        for tab in cls.tabs():
            if keyword.lower() in tab['title'].lower() or keyword.lower() in tab['url'].lower():
                cls._save_active_tab(keyword)
                # Reconnect page to this tab
                cls.disconnect()
                cls._playwright = sync_playwright().start()
                cls._browser = cls._connect_cdp(cls._playwright)
                for ctx in cls._browser.contexts:
                    for page in ctx.pages:
                        if keyword.lower() in page.url.lower() or keyword.lower() in page.title().lower():
                            cls._page = page
                            cls._inject_helpers(page)
                            print(f"[OK] Switched to: {page.title()}")
                            return page
                break
        print(f"[ERROR] Tab not found: {keyword}")
        return None

    # === Stealth ===

    @classmethod
    def apply_stealth(cls, level=None):
        """Apply stealth to current page. Auto-detects level from domain if not specified."""
        page = cls.connect()
        if not page:
            return False
        try:
            from stealth import get_recommended_level, apply_stealth as _apply
            if level is None:
                from urllib.parse import urlparse
                domain = urlparse(page.url).hostname or ''
                level = get_recommended_level(domain)
            _apply(page, level)
            return True
        except Exception as e:
            print(f"[WARNING] Stealth not applied: {e}")
            return False

    # === Navigation ===

    @classmethod
    def goto(cls, url, smart=False, stealth=True):
        """Navigate to URL. Applies stealth automatically based on domain."""
        page = cls.connect()
        if not page:
            return None
        page.goto(url)
        cls._inject_helpers(page)
        if stealth:
            try:
                from stealth import get_recommended_level, apply_stealth as _apply
                from urllib.parse import urlparse
                domain = urlparse(url).hostname or ''
                level = get_recommended_level(domain)
                if level > 0:
                    _apply(page, level)
            except Exception:
                pass  # stealth is best-effort
        if smart:
            try:
                rendering = page.evaluate('''() => {
                    if (document.querySelector('link[href*="/_next/static"]')) return 'ssr';
                    if (document.querySelector('[data-sveltekit-hydrate]')) return 'ssr';
                    if (document.getElementById('__nuxt')) return 'ssr';
                    if (document.querySelector('#app') || document.querySelector('#root')) return 'spa';
                    return 'static';
                }''')
                if rendering == 'ssr':
                    time.sleep(0.5)
                elif rendering == 'spa':
                    try:
                        page.wait_for_selector('main, [role="main"], article, .content', timeout=3000)
                    except Exception:
                        time.sleep(1)
            except Exception:
                time.sleep(1)  # fallback wait when extensions block eval
        return page.url

    @classmethod
    def url(cls):
        page = cls.connect()
        return page.url if page else None

    @classmethod
    def title(cls):
        page = cls.connect()
        return page.title() if page else None

    # === Reading ===

    @classmethod
    def read(cls):
        """Quick page summary."""
        page = cls.connect()
        if not page:
            return None
        return page.evaluate('''() => {
            if (window.__readPage) return window.__readPage();
            return {
                title: document.title,
                url: location.href,
                text: document.body?.innerText?.slice(0, 3000) || '',
                headings: Array.from(document.querySelectorAll('h1,h2,h3')).map(h => h.innerText).slice(0, 15),
                links: document.querySelectorAll('a').length,
                forms: document.querySelectorAll('form').length,
                inputs: document.querySelectorAll('input,select,textarea').length
            };
        }''')

    @classmethod
    def elements(cls, selector=None):
        """Get interactive elements with refs."""
        page = cls.connect()
        if not page:
            return None
        sel = selector or 'a, button, input, select, textarea, [role="button"], [onclick]'
        return page.evaluate('''(sel) => {
            if (window.__getElements) return window.__getElements(sel);
            const elements = document.querySelectorAll(sel);
            return Array.from(elements).map((el, idx) => ({
                idx: idx,
                tag: el.tagName.toLowerCase(),
                type: el.type || null,
                text: (el.innerText || el.value || el.placeholder || '').slice(0, 100),
                href: el.href || null,
                name: el.name || null,
                id: el.id || null
            }));
        }''', sel)

    @classmethod
    def forms(cls):
        """Get form details."""
        page = cls.connect()
        if not page:
            return None
        return page.evaluate('''() => {
            return Array.from(document.querySelectorAll('form')).map((f, fidx) => ({
                idx: fidx,
                action: f.action,
                method: f.method,
                id: f.id,
                fields: Array.from(f.querySelectorAll('input,select,textarea')).map((i, iidx) => ({
                    idx: iidx,
                    tag: i.tagName.toLowerCase(),
                    type: i.type,
                    name: i.name,
                    id: i.id,
                    value: i.type === 'password' ? '[hidden]' : (i.value || '').slice(0, 50),
                    placeholder: i.placeholder,
                    required: i.required
                }))
            }));
        }''')

    @classmethod
    def visible_text(cls):
        page = cls.connect()
        return page.inner_text('body') if page else None

    # === Actions ===

    @classmethod
    def click(cls, selector):
        page = cls.connect()
        if page:
            page.click(selector)
            return True
        return False

    @classmethod
    def click_text(cls, text):
        page = cls.connect()
        if page:
            page.click(f'text="{text}"')
            return True
        return False

    @classmethod
    def click_ref(cls, ref):
        page = cls.connect()
        if not page:
            return False
        return page.evaluate('''(ref) => {
            if (window.__clickRef) return window.__clickRef(ref);
            return false;
        }''', ref)

    @classmethod
    def fill(cls, selector, value):
        page = cls.connect()
        if page:
            page.fill(selector, value)
            return True
        return False

    @classmethod
    def type_text(cls, selector, text):
        page = cls.connect()
        if page:
            page.type(selector, text)
            return True
        return False

    @classmethod
    def select(cls, selector, value):
        page = cls.connect()
        if page:
            page.select_option(selector, value)
            return True
        return False

    @classmethod
    def wait(cls, selector, timeout=10000):
        page = cls.connect()
        if page:
            page.wait_for_selector(selector, timeout=timeout)
            return True
        return False

    @classmethod
    def evaluate(cls, js):
        page = cls.connect()
        return page.evaluate(js) if page else None

    # === Screenshot ===

    @classmethod
    def screenshot(cls, name=None):
        page = cls.connect()
        if not page:
            return None
        if name is None:
            name = f"shot_{int(time.time())}.png"
        path = os.path.join(SCREENSHOTS_DIR, name)
        page.screenshot(path=path)
        return path

    @classmethod
    def screenshot_css(cls, name=None):
        """Capture with Playwright's explicit CSS-pixel screenshot scale."""
        page = cls.connect()
        if not page:
            return None
        if name is None:
            name = f"shot_css_{int(time.time())}.png"
        path = os.path.join(SCREENSHOTS_DIR, name)
        page.screenshot(path=path, scale="css")
        return path

    @classmethod
    def screenshot_cdp(cls, name=None):
        """Capture the current page through a direct CDP Page.captureScreenshot call."""
        page = cls.connect()
        if not page:
            return None
        if name is None:
            name = f"shot_cdp_{int(time.time())}.png"
        path = os.path.join(SCREENSHOTS_DIR, name)
        session = page.context.new_cdp_session(page)
        try:
            result = session.send("Page.captureScreenshot", {
                "format": "png",
                "fromSurface": True,
                "captureBeyondViewport": False,
            })
            with open(path, "wb") as image_file:
                image_file.write(base64.b64decode(result["data"]))
        finally:
            session.detach()
        return path

    @classmethod
    def scroll(cls, direction="down", amount=3):
        page = cls.connect()
        if not page:
            return False
        dims = page.evaluate('({w: window.innerWidth, h: window.innerHeight})')
        page.mouse.move(dims['w'] // 2, dims['h'] // 2)
        delta = amount * 300
        if direction == "up":
            delta = -delta
        page.mouse.wheel(0, delta)
        time.sleep(0.3)
        return True


# CLI interface
if __name__ == "__main__":
    _bt0 = time.time()
    _blog_exc = []
    _orig_excepthook = sys.excepthook

    def _hook(*a):
        _blog_exc.append(True)
        _orig_excepthook(*a)

    sys.excepthook = _hook
    atexit.register(lambda: _blog_cmd(_bt0, bool(_blog_exc)))
    if len(sys.argv) < 2:
        print("""cairn browser client

Usage: python browser.py <command> [args]

Commands:
  start              Start browser
  stop               Stop browser
  status             Check if running
  tabs               List open tabs
  new_tab <url>      Open new tab
  switch <keyword>   Switch to tab by keyword
  goto <url> [-s]    Navigate (-s: smart wait)
  read               Quick page summary
  text               Full visible text
  elements [sel]     Interactive elements
  forms              Form details
  click <selector>   Click element
  click_text <text>  Click by text
  fill <sel> <val>   Fill input
  type <sel> <text>  Type text
  select <sel> <val> Select dropdown
  wait <sel> [ms]    Wait for element
  scroll <dir> [n]   Scroll up/down
  eval <js>          Execute JavaScript
  screenshot [name]  Take screenshot
  screenshot_css [name]   Take screenshot at explicit CSS scale
  screenshot_cdp [name]  Take screenshot through CDP Page.captureScreenshot
  stealth [level]    Apply stealth (auto-detect or specify 0-3)
  stealth_test       Test bot detection on current page
  stealth_check <d>  Check recommended level for domain
""")
        sys.exit(1)

    cmd = sys.argv[1].lower()

    if cmd == "start":
        Browser.start_server()
    elif cmd == "stop":
        Browser.stop_server()
    elif cmd == "status":
        if Browser.is_running():
            print(f"[RUNNING] Port {CDP_PORT}")
        else:
            print("[STOPPED]")
    elif cmd == "tabs":
        for i, t in enumerate(Browser.tabs(), 1):
            print(f"{i}. {t['title'][:60]}")
            print(f"   {t['url'][:80]}")
    elif cmd == "new_tab" and len(sys.argv) > 2:
        Browser.new_tab(sys.argv[2])
    elif cmd == "switch" and len(sys.argv) > 2:
        Browser.switch_tab(sys.argv[2])
        Browser.disconnect()
    elif cmd == "goto" and len(sys.argv) > 2:
        smart = "--smart" in sys.argv or "-s" in sys.argv
        url_arg = [a for a in sys.argv[2:] if not a.startswith("-")][0]
        print(f"URL: {Browser.goto(url_arg, smart=smart)}")
        Browser.disconnect()
    elif cmd == "read":
        data = Browser.read()
        print(json.dumps(data, indent=2, ensure_ascii=False))
        Browser.disconnect()
    elif cmd == "text":
        text = Browser.visible_text()
        sys.stdout.buffer.write(text.encode('utf-8'))
        Browser.disconnect()
    elif cmd == "elements":
        sel = sys.argv[2] if len(sys.argv) > 2 else None
        data = Browser.elements(sel)
        print(json.dumps(data[:30], indent=2, ensure_ascii=False))
        if len(data) > 30:
            print(f"... total: {len(data)}")
        Browser.disconnect()
    elif cmd == "forms":
        print(json.dumps(Browser.forms(), indent=2, ensure_ascii=False))
        Browser.disconnect()
    elif cmd == "click" and len(sys.argv) > 2:
        Browser.click(sys.argv[2])
        print(f"[OK] Clicked: {sys.argv[2]}")
        Browser.disconnect()
    elif cmd == "click_text" and len(sys.argv) > 2:
        Browser.click_text(sys.argv[2])
        print(f"[OK] Clicked text: {sys.argv[2]}")
        Browser.disconnect()
    elif cmd == "fill" and len(sys.argv) > 3:
        Browser.fill(sys.argv[2], sys.argv[3])
        print(f"[OK] Filled: {sys.argv[2]}")
        Browser.disconnect()
    elif cmd == "type" and len(sys.argv) > 3:
        Browser.type_text(sys.argv[2], sys.argv[3])
        print(f"[OK] Typed in: {sys.argv[2]}")
        Browser.disconnect()
    elif cmd == "select" and len(sys.argv) > 3:
        Browser.select(sys.argv[2], sys.argv[3])
        print(f"[OK] Selected: {sys.argv[3]} in {sys.argv[2]}")
        Browser.disconnect()
    elif cmd == "wait" and len(sys.argv) > 2:
        timeout = int(sys.argv[3]) if len(sys.argv) > 3 else 10000
        Browser.wait(sys.argv[2], timeout)
        print(f"[OK] Found: {sys.argv[2]}")
        Browser.disconnect()
    elif cmd == "scroll":
        direction = sys.argv[2] if len(sys.argv) > 2 else "down"
        amount = int(sys.argv[3]) if len(sys.argv) > 3 else 3
        Browser.scroll(direction, amount)
        print(f"[OK] Scrolled {direction} {amount}")
        Browser.disconnect()
    elif cmd == "eval" and len(sys.argv) > 2:
        result = Browser.evaluate(sys.argv[2])
        print(json.dumps(result, indent=2, ensure_ascii=False) if isinstance(result, (dict, list)) else result)
        Browser.disconnect()
    elif cmd == "screenshot":
        name = sys.argv[2] if len(sys.argv) > 2 else None
        path = Browser.screenshot(name)
        print(f"Saved: {path}")
        Browser.disconnect()
    elif cmd == "screenshot_css":
        name = sys.argv[2] if len(sys.argv) > 2 else None
        path = Browser.screenshot_css(name)
        print(f"Saved: {path}")
        Browser.disconnect()
    elif cmd == "screenshot_cdp":
        name = sys.argv[2] if len(sys.argv) > 2 else None
        path = Browser.screenshot_cdp(name)
        print(f"Saved: {path}")
        Browser.disconnect()
    elif cmd == "stealth":
        level = int(sys.argv[2]) if len(sys.argv) > 2 else None
        Browser.apply_stealth(level)
        Browser.disconnect()
    elif cmd == "stealth_test":
        from stealth import test_detection
        test_detection()
    elif cmd == "stealth_check" and len(sys.argv) > 2:
        from stealth import check_domain
        check_domain(sys.argv[2])
    else:
        print(f"Unknown command or missing args: {cmd}")
