"""Stealth module for the cairn browser client.

Provides bot-detection evasion capabilities for sites with
anti-bot protection. Treat as a compatibility tool, not a
circumvention guarantee.

Usage:
    python stealth.py test                    # Test current page detection
    python stealth.py level                   # Show current stealth level
    python stealth.py apply <level>           # Apply stealth level (0-3)
    python stealth.py check <domain>          # Check if domain needs stealth
    python stealth.py human <action>          # Simulate human behavior

Levels:
    0 - None (trusted sites like claude.ai)
    1 - Basic (playwright-stealth, delays)
    2 - Medium (+ undetected-playwright, fingerprint)
    3 - High (+ proxy rotation, full emulation)

Integration with sites/:
    map.json can specify: "stealth": {"level": 1, "delays": true}
"""

import sys
import os
import json
import time
import random

# Package lives in browser/stealth/; shared dirs (sites/) stay in browser/.
WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITES_DIR = os.path.join(WORKSPACE, 'sites')
SCRIPTS_DIR = WORKSPACE

# Stealth level configurations
STEALTH_LEVELS = {
    0: {
        "name": "none",
        "description": "No stealth - trusted sites",
        "webdriver_mask": False,
        "user_agent_spoof": False,
        "human_delays": False,
        "mouse_movements": False,
        "fingerprint_mask": False,
        "proxy_rotation": False
    },
    1: {
        "name": "basic", 
        "description": "Basic - playwright-stealth + delays",
        "webdriver_mask": True,
        "user_agent_spoof": True,
        "human_delays": True,
        "mouse_movements": False,
        "fingerprint_mask": False,
        "proxy_rotation": False
    },
    2: {
        "name": "medium",
        "description": "Medium - + fingerprint masking",
        "webdriver_mask": True,
        "user_agent_spoof": True,
        "human_delays": True,
        "mouse_movements": True,
        "fingerprint_mask": True,
        "proxy_rotation": False
    },
    3: {
        "name": "high",
        "description": "High - + proxy rotation, full emulation",
        "webdriver_mask": True,
        "user_agent_spoof": True,
        "human_delays": True,
        "mouse_movements": True,
        "fingerprint_mask": True,
        "proxy_rotation": True
    }
}

# Known site protection levels
KNOWN_PROTECTIONS = {
    "claude.ai": 0,
    "github.com": 0,
    "google.com": 2,
    "cloudflare.com": 3,
    "linkedin.com": 2,
    "facebook.com": 2,
    "instagram.com": 2,
    "twitter.com": 1,
    "amazon.com": 2,
}


def get_site_stealth_config(domain):
    """Get stealth config from site map or defaults."""
    map_path = os.path.join(SITES_DIR, domain, 'map.json')
    if os.path.exists(map_path):
        with open(map_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data.get('stealth', {})
    return {}


def get_recommended_level(domain):
    """Get recommended stealth level for domain."""
    # Check site map first
    config = get_site_stealth_config(domain)
    if 'level' in config:
        return config['level']
    
    # Check known protections
    for known_domain, level in KNOWN_PROTECTIONS.items():
        if known_domain in domain:
            return level
    
    # Default: basic stealth for unknown sites
    return 1


def test_detection():
    """Test bot detection on current page."""
    sys.path.insert(0, SCRIPTS_DIR)
    from browser import Browser
    
    page = Browser.connect()
    if not page:
        print("Failed to connect to browser")
        return None
    
    # Run detection tests
    results = page.evaluate('''() => {
        const tests = {};
        
        // 1. WebDriver flag
        tests.webdriver = {
            value: navigator.webdriver,
            passed: navigator.webdriver !== true,
            description: "navigator.webdriver should be undefined or false"
        };
        
        // 2. Chrome runtime
        tests.chrome_runtime = {
            value: !!window.chrome?.runtime?.id,
            passed: true,  // Just informational
            description: "Chrome runtime presence"
        };
        
        // 3. Plugins
        tests.plugins = {
            value: navigator.plugins.length,
            passed: navigator.plugins.length > 0,
            description: "Should have plugins (real browsers have 3+)"
        };
        
        // 4. Languages
        tests.languages = {
            value: navigator.languages,
            passed: navigator.languages && navigator.languages.length > 0,
            description: "Should have language preferences"
        };
        
        // 5. WebGL Vendor
        try {
            const canvas = document.createElement('canvas');
            const gl = canvas.getContext('webgl');
            const debugInfo = gl.getExtension('WEBGL_debug_renderer_info');
            tests.webgl_vendor = {
                value: gl.getParameter(debugInfo.UNMASKED_VENDOR_WEBGL),
                passed: true,
                description: "WebGL vendor"
            };
            tests.webgl_renderer = {
                value: gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL),
                passed: !gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL).includes('SwiftShader'),
                description: "WebGL renderer (SwiftShader = headless)"
            };
        } catch(e) {
            tests.webgl = {value: 'error', passed: false, description: e.message};
        }
        
        // 6. User Agent
        tests.user_agent = {
            value: navigator.userAgent,
            passed: !navigator.userAgent.includes('HeadlessChrome'),
            description: "Should not contain HeadlessChrome"
        };
        
        // 7. Hardware concurrency
        tests.hardware_concurrency = {
            value: navigator.hardwareConcurrency,
            passed: navigator.hardwareConcurrency >= 2,
            description: "Should have 2+ logical processors"
        };
        
        // 8. DevTools detection (checks if debugger was ever opened)
        tests.devtools_protocol = {
            value: "Check CDP signals separately",
            passed: true,
            description: "CDP detection requires external test"
        };
        
        // Summary
        const passed = Object.values(tests).filter(t => t.passed).length;
        const total = Object.keys(tests).length;
        
        return {
            tests: tests,
            passed: passed,
            total: total,
            score: Math.round(passed / total * 100)
        };
    }''')
    
    Browser.disconnect()
    
    # Print results
    print(f"\n=== Bot Detection Test ===")
    print(f"Score: {results['score']}% ({results['passed']}/{results['total']} passed)\n")
    
    for name, test in results['tests'].items():
        status = "PASS" if test['passed'] else "FAIL"
        value_str = str(test['value'])[:50]
        print(f"[{status}] {name}: {value_str}")
        print(f"       {test['description']}\n")
    
    return results


def human_delay(min_ms=100, max_ms=500):
    """Add human-like delay."""
    delay = random.randint(min_ms, max_ms) / 1000
    time.sleep(delay)
    return delay


def human_typing(page, selector, text, wpm=200):
    """Type text with human-like speed and mistakes."""
    sys.path.insert(0, SCRIPTS_DIR)
    from browser import Browser
    
    if page is None:
        page = Browser.connect()
    
    # Focus element
    page.click(selector)
    human_delay(50, 150)
    
    # Type character by character with variable delays
    for char in text:
        # Occasional typo and correction (2% chance)
        if random.random() < 0.02:
            wrong_char = chr(ord(char) + random.choice([-1, 1]))
            page.keyboard.type(wrong_char)
            human_delay(100, 200)
            page.keyboard.press('Backspace')
            human_delay(50, 100)
        
        page.keyboard.type(char)
        
        # Variable delay based on character
        if char in ' .,!?':
            human_delay(100, 300)  # Longer pause after punctuation
        else:
            # ~200 WPM = ~250ms per character on average
            base_delay = 60000 / (wpm * 5)  # 5 chars per word avg
            human_delay(int(base_delay * 0.5), int(base_delay * 1.5))


def human_mouse_move(page, x, y):
    """Move mouse with human-like curve."""
    sys.path.insert(0, SCRIPTS_DIR)
    from browser import Browser
    
    if page is None:
        page = Browser.connect()
    
    # Get current position (approximate)
    current = page.evaluate('() => ({x: window.innerWidth/2, y: window.innerHeight/2})')
    
    # Create path with slight curves
    steps = random.randint(5, 15)
    for i in range(steps):
        progress = (i + 1) / steps
        # Add slight randomness to path
        noise_x = random.randint(-10, 10)
        noise_y = random.randint(-10, 10)
        
        new_x = current['x'] + (x - current['x']) * progress + noise_x
        new_y = current['y'] + (y - current['y']) * progress + noise_y
        
        page.mouse.move(new_x, new_y)
        human_delay(10, 30)
    
    # Final position
    page.mouse.move(x, y)


def human_scroll(page, direction='down', amount=None):
    """Scroll with human-like behavior."""
    sys.path.insert(0, SCRIPTS_DIR)
    from browser import Browser
    
    if page is None:
        page = Browser.connect()
    
    if amount is None:
        amount = random.randint(200, 500)
    
    if direction == 'up':
        amount = -amount
    
    # Scroll in small increments
    remaining = abs(amount)
    sign = 1 if amount > 0 else -1
    
    while remaining > 0:
        step = min(remaining, random.randint(50, 150))
        page.mouse.wheel(0, step * sign)
        remaining -= step
        human_delay(20, 80)


def show_level_info():
    """Show stealth level information."""
    print("\n=== Stealth Levels ===\n")
    for level, config in STEALTH_LEVELS.items():
        print(f"Level {level}: {config['name']}")
        print(f"  {config['description']}")
        features = [k for k, v in config.items() if v is True]
        if features:
            print(f"  Features: {', '.join(features)}")
        print()


def check_domain(domain):
    """Check recommended stealth level for domain."""
    level = get_recommended_level(domain)
    config = STEALTH_LEVELS[level]
    
    print(f"\n=== Stealth Check: {domain} ===")
    print(f"Recommended level: {level} ({config['name']})")
    print(f"Description: {config['description']}")
    
    # Check if site has custom config
    site_config = get_site_stealth_config(domain)
    if site_config:
        print(f"\nCustom config in map.json:")
        print(json.dumps(site_config, indent=2))
    
    return level


def apply_stealth(page, level):
    """Apply stealth configuration to page."""
    config = STEALTH_LEVELS.get(level, STEALTH_LEVELS[1])
    
    if level == 0:
        print("Level 0: No stealth applied")
        return
    
    # Check if playwright-stealth is available
    try:
        from playwright_stealth import Stealth
        Stealth().apply_stealth_sync(page)
        print("Applied: playwright-stealth")
    except ImportError:
        try:
            from playwright_stealth import stealth_sync
            stealth_sync(page)
            print("Applied: playwright-stealth")
        except ImportError:
            print("WARNING: playwright-stealth not installed")
            print("Install with: pip install playwright-stealth")
    except Exception as e:
        print(f"WARNING: playwright-stealth failed: {e}")
    
    if config['human_delays']:
        print("Enabled: human delays between actions")
    
    if config['mouse_movements']:
        print("Enabled: human-like mouse movements")
    
    if level >= 2:
        print("Level 2+: Consider using undetected-playwright")
        print("Install with: pip install undetected-playwright")
    
    if level >= 3:
        print("Level 3: Proxy rotation recommended")
        print("Configure proxies in site map.json")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    
    cmd = sys.argv[1].lower()
    
    if cmd == 'test':
        test_detection()
    elif cmd == 'level':
        show_level_info()
    elif cmd == 'check' and len(sys.argv) > 2:
        check_domain(sys.argv[2])
    elif cmd == 'apply' and len(sys.argv) > 2:
        level = int(sys.argv[2])
        sys.path.insert(0, SCRIPTS_DIR)
        from browser import Browser
        page = Browser.connect()
        if page:
            apply_stealth(page, level)
            Browser.disconnect()
    elif cmd == 'human':
        if len(sys.argv) > 2:
            action = sys.argv[2]
            if action == 'delay':
                delay = human_delay()
                print(f"Delayed {delay:.3f}s")
            elif action == 'scroll':
                sys.path.insert(0, SCRIPTS_DIR)
                from browser import Browser
                page = Browser.connect()
                human_scroll(page)
                Browser.disconnect()
                print("Human scroll completed")
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
