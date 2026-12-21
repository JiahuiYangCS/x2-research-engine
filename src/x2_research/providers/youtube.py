import re
from datetime import timezone

from ..core.clean import normalize_url, parse_date, stable_id, unique
from ..schemas import Content

BASE = "https://www.googleapis.com/youtube/v3"
VIDEO_ID = re.compile(r"^[a-zA-Z0-9_-]{11}$")
DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def video_url(code):
    return f"https://www.youtube.com/watch?v={code}"


def duration_seconds(value):
    match = DURATION.fullmatch(value or "")
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def count(value):
    try:
        return max(0, int(value)) if value is not None else None
    except (ValueError, TypeError):
        return None


class YouTube:
    def __init__(self, http, key, stats):
        self.http = http
        self.key = key
        self.stats = stats

    def _get(self, endpoint, **params):
        self.stats[f"youtube_{endpoint}_calls"] = self.stats.get(f"youtube_{endpoint}_calls", 0) + 1
        return self.http.json("youtube", "GET", f"{BASE}/{endpoint}", params={**params, "key": self.key})

    def search(self, topic, cutoff, page_size, *, order="viewCount", pages=2):
        params = {
            "part": "snippet", "type": "video", "q": topic,
            "publishedAfter": cutoff.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "order": order, "maxResults": min(50, max(1, page_size)),
        }
        records = []
        for _ in range(pages):
            data = self._get("search", **params)
            for row in data.get("items") or []:
                code = (row.get("id") or {}).get("videoId", "")
                if isinstance(code, str) and VIDEO_ID.fullmatch(code):
                    records.append(code)
            if not data.get("nextPageToken"):
                break
            params["pageToken"] = data["nextPageToken"]
            yield unique(records)
            records = []
        if records:
            yield unique(records)

    def videos(self, ids, topic, collected_at):
        if not ids:
            return []
        data = self._get("videos", part="snippet,statistics,contentDetails", id=",".join(ids[:50]))
        result = []
        for row in data.get("items") or []:
            code = row.get("id") or ""
            if code not in ids:
                continue
            snippet = row.get("snippet") or {}
            metrics = row.get("statistics") or {}
            title = str(snippet.get("title") or "").strip()
            if not title:
                continue
            url = video_url(code)
            duration = duration_seconds((row.get("contentDetails") or {}).get("duration"))
            kind = "video"
            if duration is not None and duration > 0:
                kind = "short_video_candidate" if duration <= 180 else "long_video"
            thumbnails = snippet.get("thumbnails") or {}
            thumb = next((thumbnail for name in ("maxres", "standard", "high", "medium", "default")
                          if (thumbnail := normalize_url((thumbnails.get(name) or {}).get("url")))), None)
            result.append(Content(
                content_id=stable_id(url), platform="youtube", content_type=kind, title=title, url=url,
                creator=snippet.get("channelTitle") or None, description=snippet.get("description") or None,
                published_at=parse_date(snippet.get("publishedAt")), views=count(metrics.get("viewCount")),
                likes=count(metrics.get("likeCount")), comments=count(metrics.get("commentCount")),
                duration_seconds=duration, channel_id=snippet.get("channelId") or None, thumbnail_url=thumb,
                topic=topic, source_urls=[url], collected_at=collected_at,
            ))
        return result
