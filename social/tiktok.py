"""
TikTok automation via TikTok Content Posting API (v2).

Supports:
  - Video posts (direct upload)
  - Comment fetching + replies
  - Direct Messages (via TikTok DM API — requires approved access)
  - Video insights

Official docs:
  https://developers.tiktok.com/doc/content-posting-api-get-started
  https://developers.tiktok.com/doc/video-kit-web-upload

NOTE: TikTok's official API requires app review for most capabilities.
The client below uses the Content Posting API v2 (file_init → chunk upload → publish).
"""
from __future__ import annotations

import asyncio
import logging
import math
from pathlib import Path
from typing import List, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from config.settings import settings
from .base import BasePlatformClient, PostResult, Comment, DirectMessage, PostInsights

logger = logging.getLogger(__name__)

TIKTOK_API_BASE = "https://open.tiktokapis.com/v2"
CHUNK_SIZE = 10 * 1024 * 1024  # 10 MB


class TikTokClient(BasePlatformClient):
    """
    TikTok Content Posting API v2 client.

    Required env vars:
      TIKTOK_ACCESS_TOKEN  — OAuth2 access token
      TIKTOK_OPEN_ID       — Authenticated user's open_id
      TIKTOK_CLIENT_KEY    — App client key (for token refresh)
      TIKTOK_CLIENT_SECRET — App client secret
    """

    platform_name = "tiktok"

    def __init__(self):
        super().__init__()
        self.access_token = settings.tiktok_access_token
        self.open_id = settings.tiktok_open_id
        self._base = TIKTOK_API_BASE

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        }

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=16))
    async def _get(self, path: str, params: Optional[dict] = None) -> dict:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(f"{self._base}/{path}", headers=self._headers(), params=params or {})
            resp.raise_for_status()
            return resp.json()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=16))
    async def _post(self, path: str, payload: dict) -> dict:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(f"{self._base}/{path}", headers=self._headers(), json=payload)
            resp.raise_for_status()
            return resp.json()

    # ── Video upload (chunked) ────────────────────────────────────────────────

    async def _init_upload(self, file_size: int, caption: str, tags: List[str]) -> tuple[str, str, int]:
        """
        Initialize a chunked video upload.
        Returns (publish_id, upload_url, chunk_size).
        """
        hashtags = [{"name": t.lstrip("#")} for t in tags[:30]]
        payload = {
            "post_info": {
                "title": caption[:2200],
                "privacy_level": "PUBLIC_TO_EVERYONE",
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
                "video_cover_timestamp_ms": 1000,
                "hashtag_list": hashtags,
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": file_size,
                "chunk_size": CHUNK_SIZE,
                "total_chunk_count": math.ceil(file_size / CHUNK_SIZE),
            },
        }
        resp = await self._post("post/video/init/", payload)
        data = resp.get("data", {})
        return (
            data.get("publish_id", ""),
            data.get("upload_url", ""),
            data.get("suggest_chunk_size", CHUNK_SIZE),
        )

    async def _upload_chunks(self, upload_url: str, video_path: Path, chunk_size: int) -> None:
        """Upload a local video file in chunks via PUT."""
        file_size = video_path.stat().st_size
        total_chunks = math.ceil(file_size / chunk_size)

        async with httpx.AsyncClient(timeout=120) as client:
            with open(video_path, "rb") as f:
                for idx in range(total_chunks):
                    start = idx * chunk_size
                    chunk = f.read(chunk_size)
                    end = start + len(chunk) - 1
                    headers = {
                        "Content-Range": f"bytes {start}-{end}/{file_size}",
                        "Content-Type": "video/mp4",
                    }
                    resp = await client.put(upload_url, content=chunk, headers=headers)
                    resp.raise_for_status()
                    self.logger.debug("Uploaded chunk %d/%d", idx + 1, total_chunks)

    async def _upload_from_url(self, caption: str, video_url: str, tags: List[str]) -> str:
        """Upload a video from a public URL (no chunking needed)."""
        hashtags = [{"name": t.lstrip("#")} for t in tags[:30]]
        payload = {
            "post_info": {
                "title": caption[:2200],
                "privacy_level": "PUBLIC_TO_EVERYONE",
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
                "hashtag_list": hashtags,
            },
            "source_info": {
                "source": "PULL_FROM_URL",
                "video_url": video_url,
            },
        }
        resp = await self._post("post/video/init/", payload)
        return resp.get("data", {}).get("publish_id", "")

    async def _wait_for_publish(self, publish_id: str, max_wait: int = 180) -> str:
        """Poll until the video is published. Returns the video_id."""
        deadline = asyncio.get_event_loop().time() + max_wait
        while asyncio.get_event_loop().time() < deadline:
            resp = await self._post("post/publish/status/fetch/", {"publish_id": publish_id})
            status = resp.get("data", {}).get("status", "")
            video_id = resp.get("data", {}).get("publicaly_available_post_id", [""])[0]

            if status == "PUBLISH_COMPLETE":
                return video_id
            if status in ("FAILED", "SPAM_RISK_TOO_MANY_POSTS"):
                raise RuntimeError(f"TikTok publish failed: {status}")

            await asyncio.sleep(5)
        raise TimeoutError(f"TikTok publish timed out for {publish_id}")

    # ── Publishing ─────────────────────────────────────────────────────────────

    async def post_image(
        self,
        image_path: Path,
        caption: str,
        *,
        tags: Optional[List[str]] = None,
        location: Optional[str] = None,
    ) -> PostResult:
        """
        TikTok Photo Mode (carousel of images).
        Requires Photo Mode API access.
        """
        image_url = str(image_path) if str(image_path).startswith("http") else image_path.as_posix()
        hashtags = tags or []

        payload = {
            "post_info": {
                "title": caption[:2200],
                "privacy_level": "PUBLIC_TO_EVERYONE",
                "disable_comment": False,
                "hashtag_list": [{"name": t.lstrip("#")} for t in hashtags[:30]],
            },
            "source_info": {
                "source": "PULL_FROM_URL",
                "photo_cover_index": 0,
                "photo_images": [image_url],
            },
            "post_mode": "DIRECT_POST",
            "media_type": "PHOTO",
        }
        resp = await self._post("post/publish/content/init/", payload)
        publish_id = resp.get("data", {}).get("publish_id", "")
        video_id = await self._wait_for_publish(publish_id)

        self.logger.info("TikTok photo post published: %s", video_id)
        return PostResult(
            platform="tiktok",
            post_id=video_id,
            url=f"https://www.tiktok.com/@me/video/{video_id}",
        )

    async def post_video(
        self,
        video_path: Path,
        caption: str,
        *,
        thumbnail_path: Optional[Path] = None,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """Upload and publish a TikTok video."""
        hashtags = tags or []
        full_caption = caption
        # Append hashtags inside the title (TikTok uses title as caption)
        tag_str = " ".join(hashtags[:5])  # keep title concise
        if tag_str:
            full_caption = f"{caption[:2100]} {tag_str}"

        if str(video_path).startswith("http"):
            # URL-based upload
            publish_id = await self._upload_from_url(full_caption, str(video_path), hashtags)
        else:
            # File upload
            file_size = video_path.stat().st_size
            publish_id, upload_url, chunk_size = await self._init_upload(file_size, full_caption, hashtags)
            await self._upload_chunks(upload_url, video_path, chunk_size)

        video_id = await self._wait_for_publish(publish_id)
        self.logger.info("TikTok video published: %s", video_id)
        return PostResult(
            platform="tiktok",
            post_id=video_id,
            url=f"https://www.tiktok.com/@me/video/{video_id}",
        )

    # ── Comments ───────────────────────────────────────────────────────────────

    async def get_comments(
        self,
        post_id: str,
        *,
        limit: int = 50,
        since: Optional[object] = None,
    ) -> List[Comment]:
        data = await self._get(
            "research/video/comment/list/",
            {"video_id": post_id, "max_count": min(limit, 100)},
        )
        comments = []
        for item in data.get("data", {}).get("comments", []):
            comments.append(Comment(
                comment_id=item.get("id", ""),
                post_id=post_id,
                author_id=item.get("username", ""),
                author_name=item.get("display_name", ""),
                text=item.get("text", ""),
                created_at=item.get("create_time", ""),
                is_reply=bool(item.get("parent_comment_id")),
                parent_comment_id=item.get("parent_comment_id"),
            ))
        return comments

    async def reply_to_comment(self, comment_id: str, reply_text: str) -> bool:
        """
        Replying to TikTok comments via the official API requires
        Video Comment API access — approved separately by TikTok.
        """
        self.logger.warning(
            "TikTok comment reply API requires additional approval. comment_id=%s", comment_id
        )
        return False

    # ── DMs ───────────────────────────────────────────────────────────────────

    async def get_dms(self, *, limit: int = 20, unread_only: bool = True) -> List[DirectMessage]:
        """
        TikTok Direct Messages API is currently restricted to approved partners.
        Returns empty list with a warning.
        """
        self.logger.warning("TikTok DM API requires partner approval. Returning empty list.")
        return []

    async def send_dm(self, user_id: str, message: str) -> bool:
        self.logger.warning("TikTok DM sending requires partner approval.")
        return False

    # ── Insights ───────────────────────────────────────────────────────────────

    async def get_post_insights(self, post_id: str) -> PostInsights:
        data = await self._get(
            "research/video/query/",
            {
                "video_ids": post_id,
                "fields": "like_count,comment_count,share_count,view_count,play_count",
            },
        )
        video = (data.get("data", {}).get("videos", [{}]) or [{}])[0]

        return PostInsights(
            post_id=post_id,
            platform="tiktok",
            impressions=video.get("play_count", 0),
            likes=video.get("like_count", 0),
            comments=video.get("comment_count", 0),
            shares=video.get("share_count", 0),
            video_views=video.get("view_count", 0),
        )
