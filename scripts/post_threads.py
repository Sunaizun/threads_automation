"""Publish the next post from a queue file to Threads.

Posts in the queue are separated by a line containing only `---`.
A post may start with up to 20 `image: ...` lines (more than one = a carousel),
each a full public URL (https://...) or a path to a picture in this repo.
After a successful publish the post is moved to the matching posted file.

Which queue is used comes from QUEUE_FILE (default posts/queue.txt).
"""
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://graph.threads.net/v1.0"
QUEUE = Path(os.environ.get("QUEUE_FILE") or "posts/queue.txt")
POSTED = QUEUE.with_name(QUEUE.stem + "-posted.txt")
SEP = "\n---\n"

TOKEN = os.environ["THREADS_ACCESS_TOKEN"]
USER_ID = os.environ.get("THREADS_USER_ID") or "me"
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
# Where pictures stored in the repo can be downloaded from by Threads.
# Default: this repo's main branch (the repo must be PUBLIC for this to work).
IMAGE_BASE_URL = (os.environ.get("IMAGE_BASE_URL") or
                  f"https://raw.githubusercontent.com/"
                  f"{os.environ.get('GITHUB_REPOSITORY', '')}/main/").rstrip("/") + "/"


def image_url(value):
    """Turn `images/x.jpg` into a public URL; leave full URLs unchanged."""
    if value.startswith(("http://", "https://")):
        return value
    path = Path(value)
    if not path.exists():
        sys.exit(f"Image not found in the repo: {value}")
    if path.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        sys.exit(f"Threads accepts only JPEG or PNG images: {value}")
    if path.stat().st_size > 8 * 1024 * 1024:
        sys.exit(f"Image is larger than 8 MB: {value}")
    return IMAGE_BASE_URL + path.as_posix().replace(" ", "%20")


def load_queue():
    if not QUEUE.exists():
        return []
    raw = QUEUE.read_text(encoding="utf-8").replace("\r\n", "\n")
    return [p.strip() for p in raw.split(SEP) if p.strip()]


def parse(post):
    """Split a post into its text and its list of picture links (0 to 20)."""
    lines = post.split("\n")
    if re.match(r"^(style|label|card-title):", lines[0].strip(), re.I):
        sys.exit("Post not prepared yet. Run scripts/prepare_image.py first.")
    images = []
    while lines and lines[0].strip().lower().startswith("image:"):
        value = lines.pop(0).split(":", 1)[1].strip()
        if "|" in value or value.lower().split(" ")[0] in ("find", "ai", "gemini", "card", "none"):
            sys.exit(f"Picture not prepared yet: '{value}'. Run scripts/prepare_image.py first.")
        images.append(image_url(value))
    if len(images) > 20:
        sys.exit("A carousel can have at most 20 pictures.")
    return "\n".join(lines).strip(), images


def call(method, path, **params):
    params["access_token"] = TOKEN
    r = requests.request(method, f"{API}/{path}", params=params, timeout=60)
    if not r.ok:
        sys.exit(f"Threads API error {r.status_code}: {r.text}")
    return r.json()


def wait_ready(cid, delay):
    """Wait until Threads has processed a container (Meta suggests ~30 s)."""
    for _ in range(18):
        time.sleep(delay)
        status = call("GET", cid, fields="status,error_message")
        if status.get("status") == "FINISHED":
            return
        if status.get("status") in ("ERROR", "EXPIRED"):
            sys.exit(f"Container failed: {status}")
    sys.exit(f"Threads took too long to process container {cid}.")


def publish(text, images):
    if not images:
        cid = call("POST", f"{USER_ID}/threads", media_type="TEXT", text=text)["id"]
        wait_ready(cid, 5)
    elif len(images) == 1:
        cid = call("POST", f"{USER_ID}/threads", media_type="IMAGE",
                   image_url=images[0], text=text)["id"]
        wait_ready(cid, 10)
    else:
        children = []
        for url in images:
            item = call("POST", f"{USER_ID}/threads", media_type="IMAGE",
                        image_url=url, is_carousel_item="true")["id"]
            children.append(item)
        for item in children:
            wait_ready(item, 5)
        cid = call("POST", f"{USER_ID}/threads", media_type="CAROUSEL",
                   children=",".join(children), text=text)["id"]
        wait_ready(cid, 5)
    return call("POST", f"{USER_ID}/threads_publish", creation_id=cid)["id"]


def main():
    queue = load_queue()
    if not queue:
        print("Queue is empty - nothing to post.")
        return

    post = queue[0]
    text, images = parse(post)
    if len(text) > 500:
        sys.exit(f"Post is {len(text)} characters; Threads allows 500.")

    kind = "carousel" if len(images) > 1 else "image" if images else "text"
    print(f"Next post ({kind}):\n{text}")
    for url in images:
        print(f"  picture: {url}")
    if DRY_RUN:
        print("DRY_RUN is on - not publishing.")
        return

    media_id = publish(text, images)
    print(f"Published! Threads media id: {media_id}")

    QUEUE.write_text(SEP.join(queue[1:]) + ("\n" if queue[1:] else ""),
                     encoding="utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with POSTED.open("a", encoding="utf-8") as f:
        f.write(f"# {stamp} - id {media_id}\n{post}\n---\n")


if __name__ == "__main__":
    main()
