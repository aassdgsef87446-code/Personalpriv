import os

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from dotenv import load_dotenv

load_dotenv()

UIDAI_HOST = "tathya.uidai.gov.in"

def make_uidai_session(retries=0, log=print):
    """Session for UIDAI configured for direct connection without proxies."""
    session = requests.Session()
    retry = Retry(
        total=retries,
        connect=0,
        read=retries,
        backoff_factor=0.3,
        status_forcelist=[500, 502, 503, 504],
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))

    log("🌐 UIDAI requests running via direct connection (Proxies disabled).")
    return session

def check_uidai_reachability(timeout=8):
    """Returns (ok, message) after a TCP/HTTPS probe to UIDAI."""
    session = make_uidai_session(retries=0, log=lambda *_: None)
    try:
        res = session.get(f"https://{UIDAI_HOST}/", timeout=timeout, allow_redirects=True)
        return True, f"direct -> HTTP {res.status_code}"
    except Exception as e:
        return False, f"direct -> {e}"