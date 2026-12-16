"""Publish the next post from posts/queue.txt to Threads.

Posts in the queue are separated by a line containing only `---`.
A post may start with an optional line `image: https://...` (public image URL).
After a successful publish the post is moved to posts/posted.txt.
"""
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://graph.threads.net/v1.0"
QUEUE = Path("posts/queue.txt")
POSTED = Path("posts/posted.txt")
SEP = "\n---\n"

TOKEN = os.environ["THREADS_ACCESS_TOKEN"]
USER_ID = os.environ.get("THREADS_USER_ID", "me")
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"


def load_queue():
    if not QUEUE.exists():
        return []
    raw = QUEUE.read_text(encoding="utf-8").replace("\r\n", "\n")
    return [p.strip() for p in raw.split(SEP) if p.strip()]


def parse(post):
    lines = post.split("\n")
    image = None
    if lines[0].lower().startswith("image:"):
        image = lines[0].split(":", 1)[1].strip()
        lines = lines[1:]
    return "\n".join(lines).strip(), image


def call(method, path, **params):
    params["access_token"] = TOKEN
    r = requests.request(method, f"{API}/{path}", params=params, timeout=60)
    if not r.ok:
        sys.exit(f"Threads API error {r.status_code}: {r.text}")
    return r.json()


def publish(text, image):
    if image:
        container = call("POST", f"{USER_ID}/threads",
                         media_type="IMAGE", image_url=image, text=text)
    else:
        container = call("POST", f"{USER_ID}/threads",
                         media_type="TEXT", text=text)
    cid = container["id"]

    # Wait until Threads has processed the container (Meta suggests ~30 s).
    for _ in range(12):
        time.sleep(5 if not image else 10)
        status = call("GET", cid, fields="status,error_message")
        if status.get("status") == "FINISHED":
            break
        if status.get("status") in ("ERROR", "EXPIRED"):
            sys.exit(f"Container failed: {status}")

    return call("POST", f"{USER_ID}/threads_publish", creation_id=cid)["id"]


def main():
    queue = load_queue()
    if not queue:
        print("Queue is empty - nothing to post.")
        return

    post = queue[0]
    text, image = parse(post)
    if len(text) > 500:
        sys.exit(f"Post is {len(text)} characters; Threads allows 500.")

    print(f"Next post:\n{text}\n(image: {image})")
    if DRY_RUN:
        print("DRY_RUN is on - not publishing.")
        return

    media_id = publish(text, image)
    print(f"Published! Threads media id: {media_id}")

    QUEUE.write_text(SEP.join(queue[1:]) + ("\n" if queue[1:] else ""),
                     encoding="utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with POSTED.open("a", encoding="utf-8") as f:
        f.write(f"# {stamp} - id {media_id}\n{post}\n---\n")


if __name__ == "__main__":
    main()
