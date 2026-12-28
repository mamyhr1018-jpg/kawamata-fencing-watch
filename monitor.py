import hashlib
import json
import os
import re
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

STATE_FILE = "seen.json"
NTFY_TOPIC = os.environ["NTFY_TOPIC"]
INIT_BASELINE = os.environ.get("INIT_BASELINE", "0") == "1"

EVENT_LIST_URLS = [
    "https://fencing-jpn.jp/category/event/",
    "https://fencing-jpn.jp/category/event/page/2/",
    "https://fencing-jpn.jp/category/event/page/3/",
]

EXTRA_PAGE_URLS = [
    "https://mnhfencing.jp/news/0621kawamata/",
]

KEYWORDS = ("川俣", "kawamata", "フェンシング", "合宿", "camp", "キャンプ")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KawamataFencingWatch/1.1)"}


def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"items": {}}


def save_state(state: dict) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def notify_iphone(title: str, message: str, url: str) -> None:
    if INIT_BASELINE:
        return
    requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers={
            "Title": title.encode("utf-8"),
            "Click": url,
            "Priority": "high",
        },
        timeout=20,
    ).raise_for_status()


def is_match(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in KEYWORDS)


def collect_candidates(list_url: str) -> list[tuple[str, str]]:
    resp = requests.get(list_url, headers=HEADERS, timeout=25)
    if resp.status_code == 404:
        return []
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    found: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        href = urljoin(list_url, a["href"])
        if is_match(f"{title} {href}"):
            found.append((title or "(no title)", href))
    return found


def fetch_hash(url: str) -> str:
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    if url.lower().endswith(".pdf"):
        return sha256_bytes(r.content)
    soup = BeautifulSoup(r.text, "html.parser")
    main_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return sha256_bytes(main_text.encode("utf-8"))


def main() -> None:
    state = load_state()
    seen = state["items"]
    changed = False

    candidates: dict[str, str] = {}
    for url in EVENT_LIST_URLS:
        try:
            for title, href in collect_candidates(url):
                candidates[href] = title
        except Exception as e:
            notify_iphone("川俣合宿 監視エラー", f"{url}\n{e}", url)

    for url in EXTRA_PAGE_URLS:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=25)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
            if is_match(text):
                candidates[url] = soup.title.string.strip() if soup.title and soup.title.string else url
        except Exception as e:
            notify_iphone("川俣合宿 監視エラー", f"{url}\n{e}", url)

    for href, title in candidates.items():
        try:
            digest = fetch_hash(href)
        except Exception:
            digest = sha256_bytes(href.encode("utf-8"))

        prev = seen.get(href)
        if prev is None:
            seen[href] = {"title": title, "hash": digest}
            changed = True
            notify_iphone("川俣合宿 新着検知", f"{title}\n{href}", href)
        elif prev.get("hash") != digest:
            seen[href] = {"title": title, "hash": digest}
            changed = True
            notify_iphone("川俣合宿 要項/PDF更新", f"{title}\n{href}", href)

    if changed or not os.path.exists(STATE_FILE):
        save_state(state)


if __name__ == "__main__":
    main()
