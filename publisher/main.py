"""Бот-публікатор «Холодна голова».

Кожен запуск:
1. Публікує пости з Notion «Контент-план», у яких Статус = Готово і настав час.
2. Збирає нові коментарі з Instagram і Threads у Notion «Коментарі».
3. Публікує схвалені відповіді на коментарі.
4. Оновлює статистику опублікованих постів.

Запуск: python publisher/main.py          — звичайний цикл
        python publisher/main.py whoami   — перевірити токени
        python publisher/main.py preview  — намалювати тестові слайди в ./preview
"""
import datetime as dt
import json
import os
import sys
import time

import requests

from render import render_slides

NOTION = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
IG = "https://graph.instagram.com/v22.0"
TH = "https://graph.threads.net/v1.0"

CONTENT_DB = os.environ.get("CONTENT_DB") or "439ee293adf281d4826bcf8bff00a428"
COMMENTS_DB = os.environ.get("COMMENTS_DB") or "439ee293adf281b18346dcb038fbe93d"
NOTION_TOKEN = os.environ.get("NOTION_TOKEN", "")
IG_TOKEN = os.environ.get("IG_TOKEN", "")
TH_TOKEN = os.environ.get("THREADS_TOKEN", "")
HANDLE = os.environ.get("HANDLE") or "@holodna.holova"
AUTO_REPLY = os.environ.get("AUTO_REPLY", "0") == "1"
TG_TOKEN = os.environ.get("TG_TOKEN", "")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()
TG_CHANNEL = os.environ.get("TG_CHANNEL", "").strip()              # @канал для новин (бот — адмін каналу)
NEWS_STALE_H = int(os.environ.get("NEWS_STALE_H") or 3)            # новина, що запізнилась на N годин, не виходить
AUTO_APPROVE_MIN = int(os.environ.get("AUTO_APPROVE_MIN") or 20)   # 0 = вимкнено
REVIEW_AHEAD_H = int(os.environ.get("REVIEW_AHEAD_H") or 36)      # на перевірку йдуть пости найближчих N годин

S = requests.Session()


# ---------- Notion ----------

def notion(method, path, **kw):
    r = S.request(method, NOTION + path, timeout=60, headers={
        "Authorization": f"Bearer {NOTION_TOKEN}", "Notion-Version": NOTION_VERSION}, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"Notion {r.status_code}: {r.text[:400]}")
    return r.json()


def query(db, flt, sorts=None):
    out, cursor = [], None
    while True:
        body = {"filter": flt, "page_size": 100}
        if sorts:
            body["sorts"] = sorts
        if cursor:
            body["start_cursor"] = cursor
        j = notion("POST", f"/databases/{db}/query", json=body)
        out += j["results"]
        if not j.get("has_more"):
            return out
        cursor = j["next_cursor"]


def text_of(page, name):
    v = page["properties"].get(name) or {}
    arr = v.get("title") or v.get("rich_text") or []
    return "".join(t["plain_text"] for t in arr)


def select_of(page, name):
    s = (page["properties"].get(name) or {}).get("select")
    return s["name"] if s else ""


def rich(s):
    s = s or ""
    return [{"type": "text", "text": {"content": s[i:i + 2000]}} for i in range(0, len(s), 2000)]


def update(pid, props):
    notion("PATCH", f"/pages/{pid}", json={"properties": props})


def set_status(pid, status, error=None):
    props = {"Статус": {"select": {"name": status}}}
    if error is not None:
        props["Помилка"] = {"rich_text": rich(error[:1900])}
    update(pid, props)


def notion_upload(name, data):
    j = notion("POST", "/file_uploads", json={"filename": name, "content_type": "image/jpeg"})
    r = S.post(f"{NOTION}/file_uploads/{j['id']}/send", timeout=120,
               headers={"Authorization": f"Bearer {NOTION_TOKEN}", "Notion-Version": NOTION_VERSION},
               files={"file": (name, data, "image/jpeg")})
    if r.status_code >= 400:
        raise RuntimeError(f"Notion upload {r.status_code}: {r.text[:300]}")
    return j["id"]


# ---------- Meta API ----------

def graph(method, url, token, **params):
    params["access_token"] = token
    if method == "GET":
        r = S.get(url, params=params, timeout=60)
    else:
        r = S.post(url, data=params, timeout=60)
    try:
        j = r.json()
    except ValueError:
        j = {"raw": r.text[:300]}
    if r.status_code >= 400 or "error" in j:
        err = j.get("error", j)
        raise RuntimeError(f"{url.split('/')[2]} {r.status_code}: {json.dumps(err, ensure_ascii=False)[:500]}")
    return j


def wait_ready(base, cid, token, field):
    for _ in range(40):
        st = graph("GET", f"{base}/{cid}", token, fields=field).get(field)
        if st in ("FINISHED", "PUBLISHED"):
            return
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Контейнер {cid} має статус {st}")
        time.sleep(4)
    raise RuntimeError(f"Контейнер {cid} не підготувався вчасно")


_cache = {}


def ig_me():
    if "ig" not in _cache:
        _cache["ig"] = graph("GET", f"{IG}/me", IG_TOKEN, fields="user_id,username")
    return _cache["ig"]


def th_me():
    if "th" not in _cache:
        _cache["th"] = graph("GET", f"{TH}/me", TH_TOKEN, fields="id,username")
    return _cache["th"]


def publish_instagram(caption, urls):
    if not urls:
        raise RuntimeError("Для Instagram потрібна хоча б одна картинка (заповни «Слайди» або «Медіа»)")
    me = os.environ.get("IG_USER_ID") or ig_me()["user_id"]
    if len(urls) == 1:
        cid = graph("POST", f"{IG}/{me}/media", IG_TOKEN, image_url=urls[0], caption=caption)["id"]
    else:
        kids = [graph("POST", f"{IG}/{me}/media", IG_TOKEN, image_url=u, is_carousel_item="true")["id"]
                for u in urls[:10]]
        for k in kids:
            wait_ready(IG, k, IG_TOKEN, "status_code")
        cid = graph("POST", f"{IG}/{me}/media", IG_TOKEN, media_type="CAROUSEL",
                    children=",".join(kids), caption=caption)["id"]
    wait_ready(IG, cid, IG_TOKEN, "status_code")
    mid = graph("POST", f"{IG}/{me}/media_publish", IG_TOKEN, creation_id=cid)["id"]
    link = graph("GET", f"{IG}/{mid}", IG_TOKEN, fields="permalink").get("permalink")
    return mid, link


def publish_threads(text, urls, topic=""):
    if len(text) > 500:
        raise RuntimeError(f"Текст має {len(text)} символів, а Threads дозволяє максимум 500")
    extra = {"topic_tag": topic} if topic else {}
    if not urls:
        cid = graph("POST", f"{TH}/me/threads", TH_TOKEN, media_type="TEXT", text=text, **extra)["id"]
    elif len(urls) == 1:
        cid = graph("POST", f"{TH}/me/threads", TH_TOKEN, media_type="IMAGE", image_url=urls[0],
                    text=text, **extra)["id"]
    else:
        kids = [graph("POST", f"{TH}/me/threads", TH_TOKEN, media_type="IMAGE", image_url=u,
                      is_carousel_item="true")["id"] for u in urls[:20]]
        for k in kids:
            wait_ready(TH, k, TH_TOKEN, "status")
        cid = graph("POST", f"{TH}/me/threads", TH_TOKEN, media_type="CAROUSEL",
                    children=",".join(kids), text=text, **extra)["id"]
    wait_ready(TH, cid, TH_TOKEN, "status")
    mid = graph("POST", f"{TH}/me/threads_publish", TH_TOKEN, creation_id=cid)["id"]
    link = graph("GET", f"{TH}/{mid}", TH_TOKEN, fields="permalink").get("permalink")
    return mid, link


# ---------- 1. Пости ----------

def media_urls(page):
    out = []
    for f in page["properties"]["Медіа"]["files"]:
        out.append(f["file"]["url"] if f["type"] == "file" else f["external"]["url"])
    return out


def ensure_media(page):
    fmt = select_of(page, "Формат") or "Текст"
    if fmt == "Текст":
        return []
    if not page["properties"]["Медіа"]["files"]:
        slides = text_of(page, "Слайди")
        if not slides.strip():
            raise RuntimeError("Немає ні картинок у «Медіа», ні тексту в «Слайди»")
        jpgs = render_slides(slides, HANDLE)
        if fmt == "Фото":
            jpgs = jpgs[:1]
        files = []
        for i, data in enumerate(jpgs, 1):
            fid = notion_upload(f"slide{i}.jpg", data)
            files.append({"type": "file_upload", "file_upload": {"id": fid}, "name": f"slide{i}.jpg"})
        update(page["id"], {"Медіа": {"files": files}})
    page = notion("GET", f"/pages/{page['id']}")  # свіжі підписані посилання на файли
    urls = media_urls(page)
    return urls[:1] if fmt == "Фото" else urls


def publish_due():
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    pages = query(CONTENT_DB, {"and": [
        {"property": "Статус", "select": {"equals": "Готово"}},
        {"property": "Дата публікації", "date": {"on_or_before": now}},
    ]}, sorts=[{"property": "Дата публікації", "direction": "ascending"}])
    for page in pages:
        title = text_of(page, "Назва")
        platform = select_of(page, "Платформа")
        if platform == "Telegram":
            if not (TG_TOKEN and TG_CHANNEL):
                continue  # канал ще не налаштований — новина чекає
            if news_stale(page):
                set_status(page["id"], "Відхилено", f"Новина запізнилась більше ніж на {NEWS_STALE_H} год — не опублікована")
                continue
        try:
            set_status(page["id"], "Публікується")
            urls = ensure_media(page)
            text = text_of(page, "Текст")
            if platform == "Instagram" and not IG_TOKEN:
                manual_instagram(page, text, urls, title)
                continue
            if platform == "Instagram":
                mid, link = publish_instagram(text, urls)
            elif platform == "Threads":
                if not TH_TOKEN:
                    raise RuntimeError("Немає THREADS_TOKEN")
                mid, link = publish_threads(text, urls, text_of(page, "Тема спільноти").strip())
            elif platform == "Telegram":
                mid, link = publish_telegram(text, urls)
            else:
                raise RuntimeError("Не вибрано платформу")
            props = {"Статус": {"select": {"name": "Опубліковано"}},
                     "Media ID": {"rich_text": rich(mid)}, "Помилка": {"rich_text": []}}
            if link:
                props["Посилання"] = {"url": link}
            update(page["id"], props)
            print(f"✓ {platform}: {title} → {link}")
            if platform != "Telegram":  # новин багато — про кожну не сповіщаємо
                tg_send(f"✅ Опубліковано в {platform}: {title}\n{link or ''}")
        except Exception as e:
            print(f"✗ {platform}: {title}: {e}")
            set_status(page["id"], "Помилка", str(e))
            tg_send(f"⚠️ Не вдалося опублікувати в {platform}: {title}\n{str(e)[:500]}")


def news_stale(page):
    d = (page["properties"]["Дата публікації"].get("date") or {}).get("start")
    try:
        t = dt.datetime.fromisoformat(d.replace("Z", "+00:00"))
        if not t.tzinfo:
            t = t.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return False
    return dt.datetime.now(dt.timezone.utc) - t > dt.timedelta(hours=NEWS_STALE_H)


def publish_telegram(text, urls):
    """Новина в Telegram-канал: звичайний текст, прев'ю першого посилання (джерела) увімкнене."""
    if not text.strip():
        raise RuntimeError("Порожній текст")
    if urls:
        if len(text) > 1024:
            raise RuntimeError(f"Підпис до фото має {len(text)} символів, а Telegram дозволяє 1024")
        m = tg("sendPhoto", chat_id=TG_CHANNEL, photo=urls[0], caption=text)
    else:
        if len(text) > 4096:
            raise RuntimeError(f"Текст має {len(text)} символів, а Telegram дозволяє 4096")
        m = tg("sendMessage", chat_id=TG_CHANNEL, text=text)
    ch = m.get("chat") or {}
    link = f"https://t.me/{ch['username']}/{m['message_id']}" if ch.get("username") else None
    return str(m["message_id"]), link


# ---------- 2. Коментарі ----------

def iso(ts):
    try:
        return dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").isoformat()
    except Exception:
        return dt.datetime.now(dt.timezone.utc).isoformat()


def recent_posts(days):
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).date().isoformat()
    return query(CONTENT_DB, {"and": [
        {"property": "Статус", "select": {"equals": "Опубліковано"}},
        {"property": "Дата публікації", "date": {"on_or_after": since}},
        {"property": "Платформа", "select": {"does_not_equal": "Telegram"}},
    ]})


def sync_comments(posts):
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=40)).date().isoformat()
    known = {text_of(p, "Comment ID") for p in query(COMMENTS_DB, {"property": "Дата", "date": {"on_or_after": since}})}
    added = 0
    for post in posts:
        mid = text_of(post, "Media ID").strip()
        platform = select_of(post, "Платформа")
        if not mid:
            continue
        try:
            if platform == "Instagram" and IG_TOKEN:
                own = ig_me().get("username")
                items = graph("GET", f"{IG}/{mid}/comments", IG_TOKEN, fields="id,text,username,timestamp").get("data", [])
            elif platform == "Threads" and TH_TOKEN:
                own = th_me().get("username")
                items = graph("GET", f"{TH}/{mid}/replies", TH_TOKEN, fields="id,text,username,timestamp").get("data", [])
            else:
                continue
        except Exception as e:
            print(f"✗ коментарі {platform} {mid}: {e}")
            continue
        for c in items:
            if c["id"] in known or c.get("username") == own or not c.get("text"):
                continue
            notion("POST", "/pages", json={"parent": {"database_id": COMMENTS_DB}, "properties": {
                "Коментар": {"title": rich(c["text"][:1900])},
                "Платформа": {"select": {"name": platform}},
                "Автор": {"rich_text": rich(c.get("username", ""))},
                "Comment ID": {"rich_text": rich(c["id"])},
                "Пост": {"rich_text": rich(mid)},
                "Статус": {"select": {"name": "Нова"}},
                "Дата": {"date": {"start": iso(c.get("timestamp", ""))}},
            }})
            known.add(c["id"])
            added += 1
    if added:
        print(f"+ нових коментарів: {added}")


# ---------- 3. Відповіді ----------

def send_replies():
    statuses = ["Схвалено"] + (["Відповідь готова"] if AUTO_REPLY else [])
    pages = query(COMMENTS_DB, {"or": [{"property": "Статус", "select": {"equals": s}} for s in statuses]})
    for p in pages:
        reply = text_of(p, "Відповідь").strip()
        cid = text_of(p, "Comment ID").strip()
        platform = select_of(p, "Платформа")
        if not reply or not cid:
            continue
        try:
            if platform == "Instagram":
                graph("POST", f"{IG}/{cid}/replies", IG_TOKEN, message=reply)
            else:
                c = graph("POST", f"{TH}/me/threads", TH_TOKEN, media_type="TEXT", text=reply[:500],
                          reply_to_id=cid)["id"]
                wait_ready(TH, c, TH_TOKEN, "status")
                graph("POST", f"{TH}/me/threads_publish", TH_TOKEN, creation_id=c)
            update(p["id"], {"Статус": {"select": {"name": "Опубліковано"}}})
            print(f"↩ відповідь у {platform}")
        except Exception as e:
            print(f"✗ відповідь {platform}: {e}")
            update(p["id"], {"Статус": {"select": {"name": "Помилка"}}})


# ---------- 4. Статистика ----------

def metrics(items):
    return {m["name"]: (m.get("values") or [{}])[0].get("value", (m.get("total_value") or {}).get("value", 0))
            for m in items}


def update_stats(posts):
    for post in posts:
        mid = text_of(post, "Media ID").strip()
        platform = select_of(post, "Платформа")
        if not mid:
            continue
        try:
            if platform == "Instagram" and IG_TOKEN:
                m = metrics(graph("GET", f"{IG}/{mid}/insights", IG_TOKEN, metric="reach,likes,comments,saved")["data"])
                new = {"Охоплення": m.get("reach"), "Лайки": m.get("likes"),
                       "Коментарі": m.get("comments"), "Збереження": m.get("saved")}
            elif platform == "Threads" and TH_TOKEN:
                m = metrics(graph("GET", f"{TH}/{mid}/insights", TH_TOKEN, metric="views,likes,replies")["data"])
                new = {"Охоплення": m.get("views"), "Лайки": m.get("likes"), "Коментарі": m.get("replies")}
            else:
                continue
        except Exception as e:
            print(f"✗ статистика {platform} {mid}: {e}")
            continue
        props = {k: {"number": v} for k, v in new.items()
                 if v is not None and post["properties"][k]["number"] != v}
        if props:
            update(post["id"], props)


# ---------- 5. Telegram: перевірка і схвалення ----------

def tg(method, **data):
    r = S.post(f"https://api.telegram.org/bot{TG_TOKEN}/{method}", json=data, timeout=60)
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(f"Telegram {method}: {j.get('description')}")
    return j["result"]


def tg_on():
    return bool(TG_TOKEN and TG_CHAT_ID)


def tg_send(text, buttons=None, reply_to=None):
    if not tg_on():
        return None
    data = {"chat_id": TG_CHAT_ID, "text": text[:4000], "disable_web_page_preview": True}
    if buttons:
        data["reply_markup"] = {"inline_keyboard": buttons}
    if reply_to:
        data["reply_to_message_id"] = reply_to
    try:
        return tg("sendMessage", **data)
    except Exception as e:
        print(f"✗ Telegram: {e}")
        return None


def when_of(page):
    d = (page["properties"]["Дата публікації"].get("date") or {}).get("start")
    if not d:
        return "без дати"
    try:
        t = dt.datetime.fromisoformat(d.replace("Z", "+00:00"))
        if t.tzinfo:
            t = t.astimezone(dt.timezone(dt.timedelta(hours=2)))
        return t.strftime("%d.%m %H:%M")
    except Exception:
        return d


def manual_instagram(page, text, urls, title):
    """Без IG_TOKEN: надсилаємо готові слайди й підпис у Telegram, людина викладає сама."""
    if not tg_on():
        raise RuntimeError("Немає IG_TOKEN і не налаштований Telegram для ручної публікації")
    if urls:
        tg("sendMediaGroup", chat_id=TG_CHAT_ID, media=[{"type": "photo", "media": u} for u in urls[:10]])
    pid = page["id"].replace("-", "")
    tg_send(f"📸 Час викласти в Instagram: «{title}»\n\n"
            f"1. Збережи картинки вище (по порядку).\n2. Скопіюй підпис з наступного повідомлення.\n"
            f"3. Опублікуй і натисни «✅ Виклав».")
    tg_send(text or "(без підпису)", [[{"text": "✅ Виклав", "callback_data": f"am{pid}"}]])
    # статус «Публікується», щоб не надсилати повторно; «Опубліковано» — після кнопки
    print(f"📸 Instagram вручну: {title}")


def auto_approve():
    """Пости, на які не відповіли AUTO_APPROVE_MIN хвилин, схвалюються автоматично."""
    if AUTO_APPROVE_MIN <= 0:
        return
    border = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=AUTO_APPROVE_MIN)).isoformat()
    pages = query(CONTENT_DB, {"and": [
        {"property": "Статус", "select": {"equals": "На перевірці"}},
        {"property": "TG", "checkbox": {"equals": True}},
        {"property": "Надіслано в TG", "date": {"on_or_before": border}},
    ]})
    for p in pages:
        update(p["id"], {"Статус": {"select": {"name": "Готово"}}})
        msg_id = p["properties"]["TG msg"]["number"]
        if msg_id:
            try:
                tg("editMessageReplyMarkup", chat_id=TG_CHAT_ID, message_id=int(msg_id),
                   reply_markup={"inline_keyboard": [[{"text": f"⏱ Автосхвалено ({AUTO_APPROVE_MIN} хв без відповіді)",
                                                        "callback_data": "x"}]]})
            except Exception:
                pass
        print(f"⏱ автосхвалено: {text_of(p, 'Назва')}")


def send_posts_for_review():
    ahead = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=REVIEW_AHEAD_H)).isoformat()
    pages = query(CONTENT_DB, {"and": [
        {"property": "Статус", "select": {"equals": "На перевірці"}},
        {"property": "TG", "checkbox": {"equals": False}},
        {"property": "Дата публікації", "date": {"on_or_before": ahead}},
    ]}, sorts=[{"property": "Дата публікації", "direction": "ascending"}])
    for page in pages:
        try:
            urls = ensure_media(page)
            if urls:
                media = [{"type": "photo", "media": u} for u in urls[:10]]
                tg("sendMediaGroup", chat_id=TG_CHAT_ID, media=media)
            head = f"📝 {select_of(page, 'Платформа')} · {select_of(page, 'Формат') or 'Текст'} · {when_of(page)}"
            text = f"{head}\n«{text_of(page, 'Назва')}»\n\n{text_of(page, 'Текст')}"
            text += "\n\n✏️ Щоб змінити текст — дай відповідь (reply) на це повідомлення новим текстом."
            if AUTO_APPROVE_MIN > 0:
                text += f"\n⏱ Без відповіді {AUTO_APPROVE_MIN} хв — схвалю сам."
            pid = page["id"].replace("-", "")
            msg = tg_send(text, [[{"text": "✅ Публікувати", "callback_data": f"ap{pid}"},
                                  {"text": "❌ Відхилити", "callback_data": f"rp{pid}"}]])
            if msg:
                update(page["id"], {"TG": {"checkbox": True}, "TG msg": {"number": msg["message_id"]},
                                    "Надіслано в TG": {"date": {"start": dt.datetime.now(dt.timezone.utc).isoformat()}}})
        except Exception as e:
            print(f"✗ TG пост {text_of(page, 'Назва')}: {e}")


def send_replies_for_review():
    pages = query(COMMENTS_DB, {"and": [
        {"property": "Статус", "select": {"equals": "Відповідь готова"}},
        {"property": "TG", "checkbox": {"equals": False}},
    ]})
    for p in pages:
        pid = p["id"].replace("-", "")
        text = (f"💬 {select_of(p, 'Платформа')} · @{text_of(p, 'Автор')}:\n«{text_of(p, 'Коментар')}»\n\n"
                f"Моя відповідь:\n{text_of(p, 'Відповідь')}\n\n✏️ Щоб змінити — дай відповідь (reply) на це повідомлення.")
        msg = tg_send(text, [[{"text": "✅ Відповісти", "callback_data": f"ac{pid}"},
                              {"text": "❌ Пропустити", "callback_data": f"rc{pid}"}]])
        if msg:
            update(p["id"], {"TG": {"checkbox": True}, "TG msg": {"number": msg["message_id"]}})


def process_updates():
    updates = tg("getUpdates", timeout=0, allowed_updates=["message", "callback_query"])
    if not updates:
        return
    for u in updates:
        try:
            if "callback_query" in u:
                q = u["callback_query"]
                if str(q["message"]["chat"]["id"]) != TG_CHAT_ID:
                    continue
                data = q.get("data", "")
                action, kind, pid = data[0], data[1], data[2:]
                if kind == "m":
                    update(pid, {"Статус": {"select": {"name": "Опубліковано"}}})
                    try:
                        tg("editMessageReplyMarkup", chat_id=TG_CHAT_ID, message_id=q["message"]["message_id"],
                           reply_markup={"inline_keyboard": [[{"text": "✅ Опубліковано", "callback_data": "x"}]]})
                        tg("answerCallbackQuery", callback_query_id=q["id"], text="Записав як опубліковане")
                    except Exception:
                        pass
                    continue
                if kind == "p":
                    status = "Готово" if action == "a" else "Відхилено"
                else:
                    status = "Схвалено" if action == "a" else "Пропущено"
                update(pid, {"Статус": {"select": {"name": status}}})
                label = {"Готово": "✅ Схвалено — вийде за розкладом", "Відхилено": "❌ Відхилено",
                         "Схвалено": "✅ Відповідь піде найближчим запуском", "Пропущено": "❌ Пропущено"}[status]
                try:
                    tg("editMessageReplyMarkup", chat_id=TG_CHAT_ID, message_id=q["message"]["message_id"],
                       reply_markup={"inline_keyboard": [[{"text": label, "callback_data": "x"}]]})
                    tg("answerCallbackQuery", callback_query_id=q["id"], text=label)
                except Exception:
                    pass
            elif "message" in u:
                m = u["message"]
                if str(m["chat"]["id"]) != TG_CHAT_ID or not m.get("text"):
                    continue
                ref = (m.get("reply_to_message") or {}).get("message_id")
                if not ref:
                    continue
                flt = {"property": "TG msg", "number": {"equals": ref}}
                posts = query(CONTENT_DB, flt)
                if posts:
                    update(posts[0]["id"], {"Текст": {"rich_text": rich(m["text"])}})
                    tg_send("✏️ Текст оновлено. Тепер натисни «✅ Публікувати» під постом.", reply_to=ref)
                    continue
                comments = query(COMMENTS_DB, flt)
                if comments:
                    update(comments[0]["id"], {"Відповідь": {"rich_text": rich(m["text"])}})
                    tg_send("✏️ Відповідь оновлено. Тепер натисни «✅ Відповісти».", reply_to=ref)
        except Exception as e:
            print(f"✗ TG оновлення: {e}")
    tg("getUpdates", offset=updates[-1]["update_id"] + 1, timeout=0)  # позначити як прочитані


# ---------- запуск ----------

def whoami():
    if IG_TOKEN:
        print("Instagram:", ig_me())
    if TH_TOKEN:
        print("Threads:", th_me())
    db = notion("GET", f"/databases/{CONTENT_DB}")
    print("Notion:", "".join(t["plain_text"] for t in db["title"]), "— доступ є")
    if TG_TOKEN:
        print("Telegram-бот:", tg("getMe").get("username"))
        for u in tg("getUpdates", timeout=0):
            chat = (u.get("message") or {}).get("chat")
            if chat:
                print(f"  чат: {chat.get('first_name', '')} @{chat.get('username', '')} → TG_CHAT_ID = {chat['id']}")
        if TG_CHAT_ID:
            tg_send("👋 Бот «Холодної голови» підключено. Сюди приходитимуть пости й відповіді на перевірку.")


def preview():
    os.makedirs("preview", exist_ok=True)
    sample = ("Пасивного доходу не існує.\nЄ відкладена праця.\n---\nКвартира в оренду?\n"
              "Спочатку — роки накопичень.\n---\nПитання до вас\nЯкий «пасивний» дохід пробували ви?")
    for i, b in enumerate(render_slides(sample, HANDLE), 1):
        with open(f"preview/slide{i}.jpg", "wb") as f:
            f.write(b)
    print("Слайди збережено в ./preview")


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "run").strip() or "run"
    if mode == "preview":
        return preview()
    if not NOTION_TOKEN:
        sys.exit("Немає NOTION_TOKEN")
    if mode == "whoami":
        return whoami()
    if tg_on():
        try:
            process_updates()
        except Exception as e:
            print(f"✗ Telegram оновлення: {e}")
        try:
            auto_approve()
        except Exception as e:
            print(f"✗ автосхвалення: {e}")
    publish_due()
    send_replies()
    # Коментарі й статистика — не частіше ніж раз на 20 хв (цикл крутиться кожні 2 хв).
    mark = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "hg_last_heavy")
    try:
        last = float(open(mark).read())
    except Exception:
        last = 0
    if time.time() - last >= 20 * 60:
        posts = recent_posts(14)
        sync_comments(posts)
        update_stats(posts)
        with open(mark, "w") as f:
            f.write(str(time.time()))
    if tg_on():
        send_posts_for_review()
        send_replies_for_review()
    print("Готово:", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))


if __name__ == "__main__":
    main()
