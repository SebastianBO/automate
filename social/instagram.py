"""
Instagram automation via Meta Graph API v20.

Supports:
  - Photo posts, Reels, Carousels, Stories
  - Comment fetching + replies
  - DM inbox (via Messenger Platform for IG)
  - Post insights

Docs:
  https://developers.facebook.com/docs/instagram-api
  https://developers.facebook.com/docs/instagram-api/guides/content-publishing
"""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import List, Optional, Dict

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from config.settings import settings
from .base import BasePlatformClient, PostResult, Comment, DirectMessage, PostInsights

logger = logging.getLogger(__name__)

GRAPH_API_BASE = "https://graph.facebook.com/v20.0"


class InstagramClient(BasePlatformClient):
    """
    Meta Graph API client for Instagram Business / Creator accounts.

    Required env vars:
      INSTAGRAM_ACCOUNT_ID   — IG Business Account ID
      META_ACCESS_TOKEN      — Long-lived User Access Token with
                               instagram_basic, instagram_content_publish,
                               instagram_manage_comments, instagram_manage_messages,
                               pages_read_engagement
    """

    platform_name = "instagram"

    def __init__(self):
        super().__init__()
        self.account_id = settings.instagram_account_id
        self.access_token = settings.meta_access_token
        self._base = GRAPH_API_BASE

    def _params(self, extra: Optional[dict] = None) -> dict:
        p = {"access_token": self.access_token}
        if extra:
            p.update(extra)
        return p

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=16))
    async def _get(self, path: str, params: Optional[dict] = None) -> dict:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{self._base}/{path}",
                params=self._params(params),
            )
            resp.raise_for_status()
            return resp.json()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=16))
    async def _post(self, path: str, data: dict) -> dict:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                f"{self._base}/{path}",
                params={"access_token": self.access_token},
                json=data,
            )
            resp.raise_for_status()
            return resp.json()

    # ── Publishing ─────────────────────────────────────────────────────────────

    async def _upload_media(self, media_type: str, url: str, caption: str = "", **extra) -> str:
        """Step 1: Create a media container. Returns container ID."""
        payload = {
            "media_type": media_type,
            "caption": caption,
            **extra,
        }
        if media_type == "IMAGE":
            payload["image_url"] = url
        elif media_type in ("VIDEO", "REELS"):
            payload["video_url"] = url

        resp = await self._post(f"{self.account_id}/media", payload)
        return resp["id"]

    async def _wait_for_media(self, container_id: str, max_wait: int = 120) -> bool:
        """Poll until the media container finishes processing."""
        deadline = time.time() + max_wait
        while time.time() < deadline:
            data = await self._get(container_id, {"fields": "status_code,status"})
            status = data.get("status_code", "")
            if status == "FINISHED":
                return True
            if status == "ERROR":
                self.logger.error("Media container %s failed: %s", container_id, data)
                return False
            await asyncio.sleep(5)
        return False

    async def _publish_container(self, container_id: str) -> str:
        """Step 2: Publish the container. Returns the IG media ID."""
        resp = await self._post(
            f"{self.account_id}/media_publish",
            {"creation_id": container_id},
        )
        return resp["id"]

    async def post_image(
        self,
        image_path: Path,
        caption: str,
        *,
        tags: Optional[List[str]] = None,
        location: Optional[str] = None,
    ) -> PostResult:
        """
        Publish a photo.
        NOTE: The image must be reachable via a public URL.
        Pass the Fal.AI CDN URL in image_path.as_posix() or upload first.
        """
        # For local files you'd upload to a CDN first; here we accept URL-as-string too.
        image_url = str(image_path) if str(image_path).startswith("http") else image_path.as_posix()

        full_caption = caption
        if tags:
            full_caption += "\n\n" + " ".join(tags)

        container_id = await self._upload_media("IMAGE", image_url, caption=full_caption)
        await self._wait_for_media(container_id)
        media_id = await self._publish_container(container_id)

        self.logger.info("Instagram image posted: %s", media_id)
        return PostResult(
            platform="instagram",
            post_id=media_id,
            url=f"https://www.instagram.com/p/{media_id}/",
        )

    async def post_video(
        self,
        video_path: Path,
        caption: str,
        *,
        thumbnail_path: Optional[Path] = None,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """Publish a Reel."""
        video_url = str(video_path) if str(video_path).startswith("http") else video_path.as_posix()
        full_caption = caption
        if tags:
            full_caption += "\n\n" + " ".join(tags)

        extra = {"share_to_feed": True}
        if thumbnail_path:
            extra["thumb_offset"] = 0

        container_id = await self._upload_media("REELS", video_url, caption=full_caption, **extra)
        await self._wait_for_media(container_id, max_wait=300)
        media_id = await self._publish_container(container_id)

        self.logger.info("Instagram Reel posted: %s", media_id)
        return PostResult(
            platform="instagram",
            post_id=media_id,
            url=f"https://www.instagram.com/reel/{media_id}/",
        )

    async def post_carousel(
        self,
        image_paths: List[Path],
        caption: str,
        *,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """Publish a carousel (up to 10 images)."""
        # Step 1: upload each image as a child container
        child_ids = []
        for img_path in image_paths[:10]:
            url = str(img_path) if str(img_path).startswith("http") else img_path.as_posix()
            cid = await self._upload_media("IMAGE", url, is_carousel_item=True)
            child_ids.append(cid)

        # Step 2: create the carousel container
        full_caption = caption
        if tags:
            full_caption += "\n\n" + " ".join(tags)

        container_id = await self._upload_media(
            "CAROUSEL",
            "",
            caption=full_caption,
            children=",".join(child_ids),
        )
        await self._wait_for_media(container_id)
        media_id = await self._publish_container(container_id)

        self.logger.info("Instagram Carousel posted: %s", media_id)
        return PostResult(
            platform="instagram",
            post_id=media_id,
            url=f"https://www.instagram.com/p/{media_id}/",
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
            f"{post_id}/comments",
            {"fields": "id,text,username,timestamp,replies{id,text,username,timestamp}", "limit": limit},
        )
        comments = []
        for item in data.get("data", []):
            comments.append(Comment(
                comment_id=item["id"],
                post_id=post_id,
                author_id=item.get("username", ""),
                author_name=item.get("username", ""),
                text=item.get("text", ""),
                created_at=item.get("timestamp", ""),
            ))
        return comments

    async def reply_to_comment(self, comment_id: str, reply_text: str) -> bool:
        try:
            await self._post(f"{comment_id}/replies", {"message": reply_text})
            return True
        except Exception as exc:
            self.logger.error("Failed to reply to comment %s: %s", comment_id, exc)
            return False

    # ── DMs (Messenger Platform for IG) ──────────────────────────────────────

    async def get_dms(self, *, limit: int = 20, unread_only: bool = True) -> List[DirectMessage]:
        """
        Fetch Instagram DMs via the Messenger Platform.
        Requires 'instagram_manage_messages' permission.
        """
        params = {
            "fields": "messages{id,message,from,created_time}",
            "limit": limit,
        }
        data = await self._get(f"{self.account_id}/conversations", params)
        dms = []
        for conv in data.get("data", []):
            for msg in conv.get("messages", {}).get("data", []):
                sender = msg.get("from", {})
                dms.append(DirectMessage(
                    message_id=msg["id"],
                    sender_id=sender.get("id", ""),
                    sender_name=sender.get("name", ""),
                    text=msg.get("message", ""),
                    created_at=msg.get("created_time", ""),
                    thread_id=conv.get("id"),
                ))
        return dms

    async def send_dm(self, user_id: str, message: str) -> bool:
        """Send an IG DM via the Messenger Send API."""
        try:
            await self._post("me/messages", {
                "recipient": {"id": user_id},
                "message": {"text": message},
                "messaging_type": "RESPONSE",
            })
            return True
        except Exception as exc:
            self.logger.error("Failed to send IG DM to %s: %s", user_id, exc)
            return False

    # ── Insights ───────────────────────────────────────────────────────────────

    async def get_post_insights(self, post_id: str) -> PostInsights:
        metrics = "impressions,reach,likes,comments,shares,saved,video_views"
        data = await self._get(
            f"{post_id}/insights",
            {"metric": metrics, "period": "lifetime"},
        )
        values: Dict[str, int] = {}
        for item in data.get("data", []):
            values[item["name"]] = item.get("values", [{}])[-1].get("value", 0)

        return PostInsights(
            post_id=post_id,
            platform="instagram",
            impressions=values.get("impressions", 0),
            reach=values.get("reach", 0),
            likes=values.get("likes", 0),
            comments=values.get("comments", 0),
            shares=values.get("shares", 0),
            saves=values.get("saved", 0),
            video_views=values.get("video_views", 0),
        )
