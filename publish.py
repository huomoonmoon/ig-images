#!/usr/bin/env python3
"""雲端發文（GitHub Actions 執行）：從 queue/ 挑最舊、還沒發的一篇發到 @symbiosis_ore。

queue/post-NN/ 裡放 01.jpg…（2–10 張）與 caption.txt；有 reel.mp4 的改發 Reels；發完寫 published.json。
流程依 Meta〈內容發佈〉：圖片 JPEG、公開網址 → 每張建 is_carousel_item 容器 → CAROUSEL 容器
→ 等 status_code=FINISHED → media_publish。權杖來自 GitHub secret IG_TOKEN。
DRY_RUN=1 時建好輪播容器就停，不發佈。
"""
import datetime, glob, json, os, subprocess, time, urllib.error, urllib.parse, urllib.request

PAGES = "https://huomoonmoon.github.io/ig-images"
IG_ID = "17841442829112510"
API = "https://graph.instagram.com/v26.0"
TOKEN = os.environ["IG_TOKEN"].strip()
DRY = os.environ.get("DRY_RUN") == "1"


def call(method, path, tries=3, **params):
    data = urllib.parse.urlencode(params).encode() if method == "POST" else None
    url = f"{API}/{path}" + ("" if method == "POST" else "?" + urllib.parse.urlencode(params))
    req = urllib.request.Request(url, data=data, method=method, headers={"Authorization": f"Bearer {TOKEN}"})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            err = e.read().decode()[:300]
            retry = '"is_transient":true' in err or e.code >= 500
        except OSError as e:  # 含 URLError 與等回應逾時
            err, retry = str(e), True
        if not retry or i + 1 == tries:
            raise SystemExit(f"API 錯誤 {path}：{err}")
        print(f"暫時性錯誤，{i + 1} 分鐘後重試 {path}：{err}")
        time.sleep(60 * (i + 1))


def publish(cid):
    """media_publish 不能盲目重試：失敗後先看容器是否其實已發佈，避免同一篇發兩次。"""
    for i in range(3):
        try:
            return call("POST", f"{IG_ID}/media_publish", tries=1, creation_id=cid)["id"]
        except SystemExit as e:
            print(e)
            time.sleep(60)
            if call("GET", cid, fields="status_code").get("status_code") == "PUBLISHED":
                return call("GET", f"{IG_ID}/media", fields="id", limit=1)["data"][0]["id"]
    raise SystemExit("media_publish 重試 3 次仍失敗")


SLOTS = {1: 12, 5: 13}  # 週二 12:00 UTC（台灣 20:00）、週六 13:00 UTC（台灣 21:00）


def slot_wait(now, published):
    """離發文時間還有幾秒；負數＝已經晚了，要立刻補發；None＝這個時段已經發過。
    排程可能拖到隔天（UTC）才啟動，所以往回找最近的發文日，不能只看今天星期幾。"""
    days = (now - datetime.timedelta(days=i) for i in range(7))
    day = next(d for d in days if d.weekday() in SLOTS)
    target = day.replace(hour=SLOTS[day.weekday()], minute=0, second=0, microsecond=0)
    since = target - datetime.timedelta(hours=20)  # 約台灣發文日 00:00 起，當天手動發過也算
    if any(t > since for t in published):
        return None
    return (target - now).total_seconds()


def wait_for_slot():
    """GitHub 排程常延遲數小時，所以 cron 提早觸發，在這裡等到發文時間。"""
    now = datetime.datetime.now(datetime.timezone.utc)
    published = [datetime.datetime.fromisoformat(json.load(open(d))["published_at"].rstrip("Z")).replace(tzinfo=datetime.timezone.utc)
                 for d in glob.glob("queue/post-*/published.json")]
    wait = slot_wait(now, published)
    if wait is None:
        print("這個時段已經發過，不再發")
        raise SystemExit(0)
    if wait > 5.5 * 3600:  # 超過 job 時限，交給較晚那個 cron
        print("離發文時間太久，交給下一個排程")
        raise SystemExit(0)
    if wait > 0:
        print(f"等 {wait / 60:.0f} 分鐘")
        time.sleep(wait)
    else:
        print(f"晚了 {-wait / 3600:.1f} 小時，立刻補發")


def wait_finished(cid, what):
    for _ in range(30):
        s = call("GET", cid, fields="status_code").get("status_code")
        if s == "FINISHED":
            return
        if s in ("ERROR", "EXPIRED"):
            raise SystemExit(f"{what}容器狀態 {s}")
        time.sleep(10)
    raise SystemExit(f"{what}容器 5 分鐘內沒處理完")


def story(post):
    """發完輪播順便發限動（霍霍 2026-11-27）：用 story.jpg（封面補成 9:16），沒有就用 01.jpg。
    API 發的限動不能附「回到貼文」的連結貼紙，只是封面圖。失敗只回報，不影響已發的輪播。"""
    img = f"{post}/story.jpg" if os.path.exists(f"{post}/story.jpg") else f"{post}/01.jpg"
    try:
        sid = call("POST", f"{IG_ID}/media", media_type="STORIES", image_url=f"{PAGES}/{img}")["id"]
        wait_finished(sid, "限動")
        if DRY:
            print(f"[dry-run] 限動容器已建好（{img}），未發佈")
            return
        print(f"已發限動 {call('POST', f'{IG_ID}/media_publish', tries=1, creation_id=sid)['id']}")
    except SystemExit as e:
        print(f"限動失敗：{e.code}")
        if not DRY:
            subprocess.run(["gh", "issue", "create", "-t", "IG 限動發文失敗（輪播已發）",
                            "-b", f"{post}：{e.code}\n\n記錄：{os.environ.get('RUN_URL', '')}"], check=False)


def done(post, mid):
    """先記下已發佈再查連結：查連結失敗也不能讓同一篇下次又發一次。"""
    rec = {"published_at": datetime.datetime.utcnow().isoformat() + "Z", "media_id": mid, "permalink": ""}

    def save():
        with open(f"{post}/published.json", "w") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)

    save()
    rec["permalink"] = call("GET", mid, fields="permalink").get("permalink", "")
    save()
    print(f"已發佈 {post} {rec['permalink']}")
    return rec["permalink"]


def reel(post):
    """短影片（霍霍 2026-12-10 同意）：資料夾放 reel.mp4＋caption.txt，可加 cover.jpg 當封面。
    輪播只推給既有粉絲，Reels 才會推給沒追蹤的人。不發限動。"""
    caption = open(f"{post}/caption.txt", encoding="utf-8").read().strip()
    url = f"{PAGES}/{post}/reel.mp4"
    urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30)
    extra = {"cover_url": f"{PAGES}/{post}/cover.jpg"} if os.path.exists(f"{post}/cover.jpg") else {}
    cid = call("POST", f"{IG_ID}/media", media_type="REELS", video_url=url, caption=caption,
               share_to_feed="true", **extra)["id"]
    wait_finished(cid, "Reels")
    if DRY:
        print(f"[dry-run] {post}：Reels 草稿已建好，未發佈")
        return
    done(post, publish(cid))
    print(f"剩餘存稿 {len(pending())} 篇")


def pending():
    return [d for d in sorted(glob.glob("queue/post-*")) if not os.path.exists(f"{d}/published.json")]


def main():
    todo = pending()
    if not todo:
        raise SystemExit("存稿用完了，沒有可發的篇")
    post = todo[0]
    if os.path.exists(f"{post}/reel.mp4"):
        return reel(post)
    imgs = sorted(glob.glob(f"{post}/0[1-9].jpg")) + sorted(glob.glob(f"{post}/10.jpg"))
    if not 2 <= len(imgs) <= 10:
        raise SystemExit(f"{post} 圖片數 {len(imgs)} 不在 2–10 張")
    caption = open(f"{post}/caption.txt", encoding="utf-8").read().strip()
    urls = [f"{PAGES}/{p}" for p in imgs]
    for u in urls:  # 確認 Pages 上真的抓得到
        urllib.request.urlopen(urllib.request.Request(u, method="HEAD"), timeout=30)
    kids = [call("POST", f"{IG_ID}/media", image_url=u, is_carousel_item="true")["id"] for u in urls]
    cid = call("POST", f"{IG_ID}/media", media_type="CAROUSEL", children=",".join(kids), caption=caption)["id"]
    wait_finished(cid, "輪播")
    if DRY:
        print(f"[dry-run] {post}：{len(kids)} 張已建成輪播草稿，未發佈")
        story(post)
        return
    link = done(post, publish(cid))
    story(post)
    left = len(pending())
    print(f"剩餘存稿 {left} 篇")
    if left <= 2:  # 開 issue，GitHub 會寄信通知
        subprocess.run(["gh", "issue", "create", "-t", f"IG 存稿剩 {left} 篇，該做下一批了",
                        "-b", f"剛發佈 {post}（{link}）。請跟 Claude 說「做一批」。"], check=False)


if __name__ == "__main__":
    try:
        if os.environ.get("SCHEDULED") == "1":
            wait_for_slot()
        main()
    except (SystemExit, Exception) as e:
        why = e.code if isinstance(e, SystemExit) else repr(e).replace(TOKEN, "***")  # issue 是公開的
        if why not in (None, 0) and not DRY:  # 任何失敗都開 issue，GitHub 會寄信通知
            subprocess.run(["gh", "issue", "create", "-t", "IG 發文失敗",
                            "-b", f"{why}\n\n記錄：{os.environ.get('RUN_URL', '')}"], check=False)
        raise
