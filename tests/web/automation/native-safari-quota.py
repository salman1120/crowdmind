import atexit
import json
import os
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

driver = os.environ.get("CROWDMIND_SAFARI_DRIVER_URL", "http://127.0.0.1:43517")
base = os.environ.get("CROWDMIND_WEB_URL", "http://127.0.0.1:3000")
api = os.environ.get("CROWDMIND_API_URL", "http://127.0.0.1:8000")
element_key = 'element-6066-11e4-a52e-4f735466cecf'

def send(method, path, body=None):
    req = Request(driver + path, method=method, headers={'Content-Type': 'application/json'},
                  data=json.dumps(body).encode() if body is not None else None)
    try:
        with urlopen(req, timeout=35) as response:
            return json.load(response)['value']
    except HTTPError as error:
        value = json.load(error)['value']
        raise RuntimeError(value.get('message', str(value))) from None

def reachable(url):
    try:
        with urlopen(url, timeout=2):
            return True
    except HTTPError:
        return True
    except (URLError, OSError):
        return False

def ensure_driver(timeout=15):
    # Start safaridriver ourselves when it is not already listening, then wait until it answers.
    if reachable(driver + '/status'):
        return
    port = str(urlsplit(driver).port or 43517)
    try:
        process = subprocess.Popen(['safaridriver', '-p', port], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except FileNotFoundError:
        sys.exit('safaridriver not found. It ships with Safari on macOS at /usr/bin/safaridriver.')
    atexit.register(process.terminate)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            error = process.stderr.read().decode(errors='ignore').strip()
            sys.exit(f'safaridriver exited early: {error or "no output"}. Run `safaridriver --enable` once, then retry.')
        if reachable(driver + '/status'):
            return
        time.sleep(.25)
    sys.exit(f'safaridriver did not start listening on {driver} within {timeout}s.')

for name, url in (('Web app', base), ('Mock API', api + '/runs/quota')):
    if not reachable(url):
        sys.exit(f'{name} is not running at {url}. Start Terminal 1 (mock API) and Terminal 2 (web app) first.')
ensure_driver()
try:
    session = send('POST', '/session', {'capabilities': {'alwaysMatch': {'browserName': 'safari'}}})
except (RuntimeError, URLError) as error:
    sys.exit(f'Could not open a Safari session: {error}. Enable Safari > Develop > Allow Remote Automation, '
             'run `safaridriver --enable` once, close other automated Safari windows, then retry.')
sid = '/session/' + session['sessionId']
print('Native Safari', session['capabilities']['browserVersion'], flush=True)

def run(script, *args):
    return send('POST', sid + '/execute/sync', {'script':script, 'args':args})

def element(selector):
    return send('POST', sid + '/element', {'using':'css selector','value':selector})[element_key]

def click(selector):
    send('POST', sid + '/element/' + element(selector) + '/click', {})

def wait(script, expected, timeout=18):
    deadline = time.monotonic() + timeout
    observed = None
    while time.monotonic() < deadline:
        observed = run(script)
        if observed == expected:
            return
        time.sleep(.15)
    raise AssertionError(f'{script}: expected {expected!r}, got {observed!r}')

def quota():
    with urlopen(api + '/runs/quota',timeout=5) as response:
        return json.load(response)['remaining']

try:
    try:
        send('POST', sid+'/window/rect', {'width': 375, 'height': 900})
    except RuntimeError as error:
        print('Safari window sizing:', error, flush=True)
    send('POST', sid+'/url', {'url':base})
    wait("return document.querySelector('.quota-heading .chip')?.textContent", '3 of 3 left')
    wait("return document.querySelector('.service-status.ok') !== null", True)
    assert run("return document.querySelector('link[rel=icon]').href.includes('/icon.png')")
    for field, value in {
         'name': 'Lunchbox Club', 'description': 'A weekday lunch subscription for office teams',
         'target_customer': 'Office workers in Pune', 'price_inr': '1799.00',
    }.items():
        selector = f'[name={field}]'
        assert run('return document.querySelector(arguments[0]).value', selector) == ''
        assert run('return Boolean(document.querySelector(arguments[0]).placeholder)', selector)
        send('POST', sid + '/element/' + element(selector) + '/value', {'text': value, 'value':list(value)})
    for remaining in (2, 1):
        run("document.querySelector('[name=price_inr]').value = arguments[0]", f"1799.0{remaining}")
        click('.run-button')
        wait("return document.querySelector('.quota-heading .chip')?.textContent", f'{remaining} of 3 left')
        wait("return Boolean(document.querySelector('.big-percent'))", True)
        wait("return !document.querySelector('.run-button').disabled", True)
    run("document.querySelector('[name=price_inr]').value = '1799.00'")
    click('.run-button')
    wait("return document.querySelector('dialog').open", True)
    assert 'in about' in run("return document.querySelector('#last-run-description').textContent")
    assert run("return document.activeElement.textContent") == 'Keep editing'
    click('dialog button.secondary')
    wait("return document.querySelector('dialog').open", False)
    assert quota() == 1
    assert run("return document.querySelector('[name=name]').value") == 'Lunchbox Club'
    click('.run-button')
    wait("return document.querySelector('dialog').open", True)
    click('dialog button.primary')
    wait("return document.querySelector('.quota-heading .chip')?.textContent", '0 of 3 left')
    wait("return document.querySelector('[role=timer]') !== null", True)
    wait("return Boolean(document.querySelector('.big-percent'))", True)
    assert run("return document.querySelector('.run-button').disabled")
    assert run("return document.querySelectorAll('.customer').length") == 5
    assert run("return document.querySelectorAll('.round').length") == 2
    print('Viewport', run('return {width:innerWidth,contentWidth:document.documentElement.scrollWidth}'), flush=True)
    assert run('return document.documentElement.scrollWidth === innerWidth')
    send('POST', sid+'/refresh', {})
    wait("return document.querySelector('.quota-heading .chip')?.textContent", '0 of 3 left')
    assert run("return document.querySelector('.run-button').disabled")
    print('Passed favicon, placeholders, status light, simulation report, last-run cancel/confirm, countdown and reload persistence.', flush=True)
finally:
    send('DELETE', sid)
