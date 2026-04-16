"""
Facebook automation via Meta Graph API v20.

Supports:
  - Photo posts, Videos, Link posts, Stories
  - Comment fetching + replies
  - Messenger DMs
  - Page post insights

Docs:
  https://developers.facebook.com/docs/graph-api
  https://developers.facebook.com/docs/video-api
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional, Dict

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from config.settings import settings
from .base import BasePlatformClient, PostResult, Comment, DirectMessage, PostInsights

logger = logging.getLogger(__name__)

GRAPH_API_BASE = "https://graph.facebook.com/v20.0"


class FacebookClient(BasePlatformClient):
    """
    Meta Graph API client for Facebook Pages.

    Required env vars:
      FACEBOOK_PAGE_ID            — Facebook Page ID
      FACEBOOK_PAGE_ACCESS_TOKEN  — Page Access Token with
                                    pages_manage_posts, pages_read_engagement,
                                    pages_messaging, pages_manage_metadata
    """

    platform_name = "facebook"

    def __init__(self):
        super().__init__()
        self.page_id = settings.facebook_page_id
        self.access_token = settings.facebook_page_access_token
        self._base = GRAPH_API_BASE

    def _params(self, extra: Optional[dict] = None) -> dict:
        p = {"access_token": self.access_token}
        if extra:
            p.update(extra)
        return p

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=16))
    async def _get(self, path: str, params: Optional[dict] = None) -> dict:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(f"{self._base}/{path}", params=self._params(params))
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

    async def post_image(
        self,
        image_path: Path,
        caption: str,
        *,
        tags: Optional[List[str]] = None,
        location: Optional[str] = None,
    ) -> PostResult:
        """Publish a photo to the Facebook Page."""
        image_url = str(image_path) if str(image_path).startswith("http") else image_path.as_posix()

        full_caption = caption
        if tags:
            full_caption += "\n\n" + " ".join(tags)

        payload: dict = {"url": image_url, "message": full_caption, "published": True}
        if location:
            payload["place"] = location

        resp = await self._post(f"{self.page_id}/photos", payload)
        post_id = resp.get("post_id") or resp.get("id", "")

        self.logger.info("Facebook photo posted: %s", post_id)
        return PostResult(
            platform="facebook",
            post_id=post_id,
            url=f"https://www.facebook.com/{post_id}",
        )

    async def post_link(self, url: str, message: str) -> PostResult:
        """Publish a link post."""
        resp = await self._post(f"{self.page_id}/feed", {"link": url, "message": message})
        post_id = resp.get("id", "")
        self.logger.info("Facebook link post: %s", post_id)
        return PostResult(platform="facebook", post_id=post_id)

    async def post_video(
        self,
        video_path: Path,
        caption: str,
        *,
        thumbnail_path: Optional[Path] = None,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """
        Publish a video to the Facebook Page.
        For large files (>100 MB) use the resumable upload API.
        """
        video_url = str(video_path) if str(video_path).startswith("http") else video_path.as_posix()

        full_caption = caption
        if tags:
            full_caption += "\n\n" + " ".join(tags)

        payload = {
            "file_url": video_url,
            "description": full_caption,
            "published": True,
        }
        if thumbnail_path:
            payload["thumb"] = str(thumbnail_path)

        resp = await self._post(f"{self.page_id}/videos", payload)
        post_id = resp.get("id", "")

        self.logger.info("Facebook video posted: %s", post_id)
        return PostResult(
            platform="facebook",
            post_id=post_id,
            url=f"https://www.facebook.com/video/{post_id}",
        )

    async def post_carousel(
        self,
        image_paths: List[Path],
        caption: str,
        *,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """
        Facebook carousel posts (multi-image) are created as a feed post
        with multiple attached photos.
        """
        full_caption = caption
        if tags:
            full_caption += "\n\n" + " ".join(tags)

        # Upload each image as an unpublished photo first
        media_fbids = []
        for img_path in image_paths[:10]:
            url = str(img_path) if str(img_path).startswith("http") else img_path.as_posix()
            resp = await self._post(f"{self.page_id}/photos", {"url": url, "published": False})
            media_fbids.append({"media_fbid": resp.get("id", "")})

        # Publish as a multi-photo post
        resp = await self._post(f"{self.page_id}/feed", {
            "message": full_caption,
            "attached_media": media_fbids,
        })
        post_id = resp.get("id", "")
        self.logger.info("Facebook carousel posted: %s", post_id)
        return PostResult(platform="facebook", post_id=post_id)

    # ── Story ──────────────────────────────────────────────────────────────────

    async def post_story(self, image_url: str) -> PostResult:
        """Publish a photo Story to the Facebook Page."""
        resp = await self._post(f"{self.page_id}/photo_stories", {"url": image_url})
        post_id = resp.get("post_id", resp.get("id", ""))
        self.logger.info("Facebook Story posted: %s", post_id)
        return PostResult(platform="facebook", post_id=post_id)

    # ── Comments ───────────────────────────────────────────────────────────────

    async def get_comments(
        self,
        post_id: str,
        *,
        limit: int = 50,
        since: Optional[object] = None,
    ) -> List[Comment]:
        params = {"fields": "id,message,from,created_time,parent", "limit": limit}
        data = await self._get(f"{post_id}/comments", params)
        comments = []
        for item in data.get("data", []):
            from_info = item.get("from", {})
            comments.append(Comment(
                comment_id=item["id"],
                post_id=post_id,
                author_id=from_info.get("id", ""),
                author_name=from_info.get("name", ""),
                text=item.get("message", ""),
                created_at=item.get("created_time", ""),
                is_reply="parent" in item,
                parent_comment_id=item.get("parent", {}).get("id"),
            ))
        return comments

    async def reply_to_comment(self, comment_id: str, reply_text: str) -> bool:
        try:
            await self._post(f"{comment_id}/comments", {"message": reply_text})
            return True
        except Exception as exc:
            self.logger.error("Failed to reply to FB comment %s: %s", comment_id, exc)
            return False

    # ── Messenger DMs ─────────────────────────────────────────────────────────

    async def get_dms(self, *, limit: int = 20, unread_only: bool = True) -> List[DirectMessage]:
        """Fetch Messenger conversations for the Page."""
        params = {
            "fields": "messages{id,message,from,created_time},unread_count",
            "limit": limit,
        }
        data = await self._get(f"{self.page_id}/conversations", params)
        dms = []
        for conv in data.get("data", []):
            if unread_only and conv.get("unread_count", 0) == 0:
                continue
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
        """Send a Messenger reply to a Page conversation."""
        try:
            await self._post("me/messages", {
                "recipient": {"id": user_id},
                "message": {"text": message},
                "messaging_type": "RESPONSE",
            })
            return True
        except Exception as exc:
            self.logger.error("Failed to send FB DM to %s: %s", user_id, exc)
            return False

    # ── Insights ───────────────────────────────────────────────────────────────

    async def get_post_insights(self, post_id: str) -> PostInsights:
        metrics = "post_impressions,post_reach,post_reactions_like_total,post_comments,post_shares"
        data = await self._get(
            f"{post_id}/insights",
            {"metric": metrics, "period": "lifetime"},
        )
        values: Dict[str, int] = {}
        for item in data.get("data", []):
            values[item["name"]] = item.get("values", [{}])[-1].get("value", 0)

        return PostInsights(
            post_id=post_id,
            platform="facebook",
            impressions=values.get("post_impressions", 0),
            reach=values.get("post_reach", 0),
            likes=values.get("post_reactions_like_total", 0),
            comments=values.get("post_comments", 0),
            shares=values.get("post_shares", 0),
        )
