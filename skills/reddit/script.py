import os
import json
import httpx

BASE = "https://www.reddit.com"
HEADERS = {"User-Agent": "oya-ai-reader/1.0"}


def api_get(url, params=None, timeout=15):
    with httpx.Client(timeout=timeout, headers=HEADERS, follow_redirects=True) as c:
        r = c.get(url, params=params)
        r.raise_for_status()
        return r.json()


def format_post(item):
    d = item.get("data", {})
    return {
        "title": d.get("title", ""),
        "author": d.get("author", ""),
        "subreddit": d.get("subreddit", ""),
        "score": d.get("score", 0),
        "num_comments": d.get("num_comments", 0),
        "url": d.get("url", ""),
        "permalink": f"https://www.reddit.com{d.get('permalink', '')}",
        "post_id": d.get("id", ""),
        "selftext": (d.get("selftext", "") or "")[:500] or None,
        "created_utc": d.get("created_utc", 0),
    }


def format_comment(item, depth=0):
    d = item.get("data", {})
    body = d.get("body", "") or ""
    if len(body) > 500:
        body = body[:500] + "..."
    return {
        "author": d.get("author", ""),
        "body": body,
        "score": d.get("score", 0),
        "comment_id": d.get("id", ""),
        "depth": depth,
        "created_utc": d.get("created_utc", 0),
    }


# --- Actions ---


def do_get_listing(subreddit, sort, limit, time_filter=""):
    path = f"/r/{subreddit}/{sort}.json" if subreddit else f"/{sort}.json"
    params = {"limit": limit, "raw_json": 1}
    if sort == "top" and time_filter:
        params["t"] = time_filter
    data = api_get(f"{BASE}{path}", params=params)
    children = data.get("data", {}).get("children", [])
    posts = [format_post(c) for c in children if c.get("kind") == "t3"]
    return {"subreddit": subreddit or "all", "sort": sort, "posts": posts, "count": len(posts)}


def do_search(query, subreddit, time_filter, limit):
    if not query:
        return {"error": "query is required for search"}
    path = f"/r/{subreddit}/search.json" if subreddit else "/search.json"
    params = {
        "q": query,
        "limit": limit,
        "sort": "relevance",
        "raw_json": 1,
    }
    if time_filter:
        params["t"] = time_filter
    if subreddit:
        params["restrict_sr"] = "on"
    data = api_get(f"{BASE}{path}", params=params)
    children = data.get("data", {}).get("children", [])
    posts = [format_post(c) for c in children if c.get("kind") == "t3"]
    return {"query": query, "subreddit": subreddit or "all", "posts": posts, "count": len(posts)}


def do_get_comments(subreddit, post_id, limit):
    if not post_id:
        return {"error": "post_id is required for get_comments"}
    if not subreddit:
        return {"error": "subreddit is required for get_comments"}
    data = api_get(
        f"{BASE}/r/{subreddit}/comments/{post_id}.json",
        params={"limit": limit, "depth": 2, "raw_json": 1},
    )
    if not isinstance(data, list) or len(data) < 2:
        return {"error": f"Post {post_id} not found in r/{subreddit}"}

    # First listing is the post itself
    post_children = data[0].get("data", {}).get("children", [])
    post_info = format_post(post_children[0]) if post_children else {}

    # Second listing is comments
    comment_children = data[1].get("data", {}).get("children", [])
    comments = []
    for c in comment_children:
        if c.get("kind") != "t1":
            continue
        comments.append(format_comment(c, depth=0))
        # Include one level of replies
        replies = c.get("data", {}).get("replies")
        if isinstance(replies, dict):
            for rc in replies.get("data", {}).get("children", []):
                if rc.get("kind") == "t1":
                    comments.append(format_comment(rc, depth=1))

    return {"post": post_info, "comments": comments[:limit], "count": min(len(comments), limit)}


# --- Main ---

try:
    inp = json.loads(os.environ.get("INPUT_JSON", "{}"))
    action = inp.get("action", "")
    limit = max(1, min(100, int(inp.get("limit", 10) or 10)))
    subreddit = (inp.get("subreddit", "") or "").strip().lstrip("r/")
    time_filter = inp.get("time_filter", "week") or "week"
    if time_filter not in ("hour", "day", "week", "month", "year", "all"):
        time_filter = "week"

    if action == "get_hot":
        result = do_get_listing(subreddit, "hot", limit)
    elif action == "get_new":
        result = do_get_listing(subreddit, "new", limit)
    elif action == "get_top":
        result = do_get_listing(subreddit, "top", limit, time_filter)
    elif action == "search":
        query = (inp.get("query", "") or "").strip()
        result = do_search(query, subreddit, time_filter, limit)
    elif action == "get_comments":
        post_id = (inp.get("post_id", "") or "").strip()
        result = do_get_comments(subreddit, post_id, limit)
    else:
        result = {"error": f"Unknown action: {action}. Available: get_hot, get_new, get_top, search, get_comments"}

    print(json.dumps(result))

except httpx.HTTPStatusError as e:
    status = e.response.status_code
    detail = ""
    try:
        detail = e.response.json().get("message", "") or str(e.response.json())
    except Exception:
        detail = e.response.text[:200]
    print(json.dumps({"error": f"Reddit API error {status}: {detail}" if detail else f"Reddit API error {status}"}))
except Exception as e:
    print(json.dumps({"error": str(e)}))
