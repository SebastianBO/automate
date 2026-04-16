"""
LinkedIn automation via LinkedIn Marketing API (v2).

Supports:
  - Image posts, Video posts, Document (PDF) posts
  - Carousel (article-style multi-image)
  - Comment fetching + replies
  - Messaging (LinkedIn Messages API — requires special access)
  - Post analytics (shares API)

Official docs:
  https://learn.microsoft.com/en-us/linkedin/marketing/integrations/community-management/shares
  https://learn.microsoft.com/en-us/linkedin/marketing/integrations/community-management/ugc-posts
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from config.settings import settings
from .base import BasePlatformClient, PostResult, Comment, DirectMessage, PostInsights

logger = logging.getLogger(__name__)

LI_API_BASE = "https://api.linkedin.com/v2"
LI_API_REST = "https://api.linkedin.com/rest"


class LinkedInClient(BasePlatformClient):
    """
    LinkedIn Marketing API client.

    Required env vars:
      LINKEDIN_ACCESS_TOKEN  — OAuth2 access token
      LINKEDIN_PERSON_URN    — urn:li:person:<id>
      LINKEDIN_ORG_URN       — urn:li:organization:<id>  (optional — for company pages)

    Required OAuth scopes:
      w_member_social, r_member_social,
      w_organization_social, r_organization_social (for org pages),
      rw_organization_admin
    """

    platform_name = "linkedin"

    def __init__(self):
        super().__init__()
        self.access_token = settings.linkedin_access_token
        self.person_urn = settings.linkedin_person_urn
        self.org_urn = settings.linkedin_org_urn
        # Post as org if configured, otherwise as person
        self.author_urn = self.org_urn or self.person_urn

    def _headers(self, extra: Optional[dict] = None) -> dict:
        h = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "X-Restli-Protocol-Version": "2.0.0",
            "LinkedIn-Version": "202404",
        }
        if extra:
            h.update(extra)
        return h

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=16))
    async def _get(self, url: str, params: Optional[dict] = None) -> dict:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers(), params=params or {})
            resp.raise_for_status()
            return resp.json()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=16))
    async def _post(self, url: str, payload: dict) -> dict:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, headers=self._headers(), json=payload)
            resp.raise_for_status()
            try:
                return resp.json()
            except Exception:
                return {"id": resp.headers.get("x-restli-id", "")}

    # ── Image upload (register → upload → reference) ──────────────────────────

    async def _register_image(self) -> tuple[str, str]:
        """Register an image upload. Returns (asset_urn, upload_url)."""
        payload = {
            "registerUploadRequest": {
                "recipes": ["urn:li:digitalmediaRecipe:feedshare-image"],
                "owner": self.author_urn,
                "serviceRelationships": [{
                    "relationshipType": "OWNER",
                    "identifier": "urn:li:userGeneratedContent",
                }],
            }
        }
        resp = await self._post(f"{LI_API_BASE}/assets?action=registerUpload", payload)
        value = resp.get("value", {})
        asset = value.get("asset", "")
        upload_url = (
            value.get("uploadMechanism", {})
            .get("com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest", {})
            .get("uploadUrl", "")
        )
        return asset, upload_url

    async def _upload_binary(self, upload_url: str, file_path: Path, content_type: str = "image/jpeg") -> None:
        """PUT binary data to the LinkedIn upload URL."""
        async with httpx.AsyncClient(timeout=120) as client:
            data = file_path.read_bytes()
            resp = await client.put(
                upload_url,
                content=data,
                headers={"Authorization": f"Bearer {self.access_token}", "Content-Type": content_type},
            )
            resp.raise_for_status()

    async def _register_video(self, file_size: int) -> tuple[str, str]:
        """Register a video upload. Returns (asset_urn, upload_url)."""
        payload = {
            "registerUploadRequest": {
                "recipes": ["urn:li:digitalmediaRecipe:feedshare-video"],
                "owner": self.author_urn,
                "serviceRelationships": [{
                    "relationshipType": "OWNER",
                    "identifier": "urn:li:userGeneratedContent",
                }],
                "supportedUploadMechanism": ["SYNCHRONOUS_UPLOAD"],
                "fileSize": file_size,
            }
        }
        resp = await self._post(f"{LI_API_BASE}/assets?action=registerUpload", payload)
        value = resp.get("value", {})
        asset = value.get("asset", "")
        upload_url = (
            value.get("uploadMechanism", {})
            .get("com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest", {})
            .get("uploadUrl", "")
        )
        return asset, upload_url

    # ── UGC Post builder ───────────────────────────────────────────────────────

    def _build_ugc_post(self, commentary: str, media_elements: Optional[list] = None) -> dict:
        """Build a UGC (User Generated Content) post payload."""
        post: dict = {
            "author": self.author_urn,
            "lifecycleState": "PUBLISHED",
            "specificContent": {
                "com.linkedin.ugc.ShareContent": {
                    "shareCommentary": {"text": commentary},
                    "shareMediaCategory": "NONE" if not media_elements else "IMAGE",
                }
            },
            "visibility": {
                "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"
            },
        }
        if media_elements:
            post["specificContent"]["com.linkedin.ugc.ShareContent"]["media"] = media_elements

        return post

    # ── Publishing ─────────────────────────────────────────────────────────────

    async def post_image(
        self,
        image_path: Path,
        caption: str,
        *,
        tags: Optional[List[str]] = None,
        location: Optional[str] = None,
    ) -> PostResult:
        """Publish an image post to LinkedIn."""
        full_caption = caption
        if tags:
            # LinkedIn prefers fewer, specific hashtags inline
            full_caption += "\n\n" + " ".join(tags[:5])

        if str(image_path).startswith("http"):
            # URL-based: use the URL directly in media
            media = [{
                "status": "READY",
                "description": {"text": ""},
                "originalUrl": str(image_path),
                "title": {"text": ""},
            }]
            post = self._build_ugc_post(full_caption, media)
        else:
            asset_urn, upload_url = await self._register_image()
            await self._upload_binary(upload_url, image_path)
            media = [{
                "status": "READY",
                "description": {"text": ""},
                "media": asset_urn,
                "title": {"text": ""},
            }]
            post = self._build_ugc_post(full_caption, media)

        resp = await self._post(f"{LI_API_BASE}/ugcPosts", post)
        post_id = resp.get("id", "")
        self.logger.info("LinkedIn image post: %s", post_id)
        return PostResult(
            platform="linkedin",
            post_id=post_id,
            url=f"https://www.linkedin.com/feed/update/{post_id}/",
        )

    async def post_video(
        self,
        video_path: Path,
        caption: str,
        *,
        thumbnail_path: Optional[Path] = None,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """Publish a video post to LinkedIn."""
        full_caption = caption
        if tags:
            full_caption += "\n\n" + " ".join(tags[:5])

        if str(video_path).startswith("http"):
            media = [{
                "status": "READY",
                "description": {"text": ""},
                "originalUrl": str(video_path),
                "title": {"text": ""},
            }]
        else:
            file_size = video_path.stat().st_size
            asset_urn, upload_url = await self._register_video(file_size)
            await self._upload_binary(upload_url, video_path, content_type="video/mp4")
            media = [{
                "status": "READY",
                "description": {"text": ""},
                "media": asset_urn,
                "title": {"text": ""},
            }]

        post_body = self._build_ugc_post(full_caption, media)
        post_body["specificContent"]["com.linkedin.ugc.ShareContent"]["shareMediaCategory"] = "VIDEO"

        resp = await self._post(f"{LI_API_BASE}/ugcPosts", post_body)
        post_id = resp.get("id", "")
        self.logger.info("LinkedIn video post: %s", post_id)
        return PostResult(
            platform="linkedin",
            post_id=post_id,
            url=f"https://www.linkedin.com/feed/update/{post_id}/",
        )

    async def post_text(self, text: str) -> PostResult:
        """Publish a text-only post (no media)."""
        post = self._build_ugc_post(text)
        resp = await self._post(f"{LI_API_BASE}/ugcPosts", post)
        post_id = resp.get("id", "")
        self.logger.info("LinkedIn text post: %s", post_id)
        return PostResult(
            platform="linkedin",
            post_id=post_id,
            url=f"https://www.linkedin.com/feed/update/{post_id}/",
        )

    async def post_carousel(
        self,
        image_paths: List[Path],
        caption: str,
        *,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """
        LinkedIn carousel = multi-image UGC post.
        All images are attached to a single post.
        """
        full_caption = caption
        if tags:
            full_caption += "\n\n" + " ".join(tags[:5])

        media = []
        for img_path in image_paths[:20]:
            if str(img_path).startswith("http"):
                media.append({
                    "status": "READY",
                    "description": {"text": ""},
                    "originalUrl": str(img_path),
                    "title": {"text": ""},
                })
            else:
                asset_urn, upload_url = await self._register_image()
                await self._upload_binary(upload_url, img_path)
                media.append({
                    "status": "READY",
                    "description": {"text": ""},
                    "media": asset_urn,
                    "title": {"text": ""},
                })

        post = self._build_ugc_post(full_caption, media)
        resp = await self._post(f"{LI_API_BASE}/ugcPosts", post)
        post_id = resp.get("id", "")
        self.logger.info("LinkedIn carousel post: %s", post_id)
        return PostResult(
            platform="linkedin",
            post_id=post_id,
            url=f"https://www.linkedin.com/feed/update/{post_id}/",
        )

    # ── Comments ───────────────────────────────────────────────────────────────

    async def get_comments(
        self,
        post_id: str,
        *,
        limit: int = 50,
        since: Optional[object] = None,
    ) -> List[Comment]:
        encoded_id = post_id.replace(":", "%3A")
        data = await self._get(
            f"{LI_API_BASE}/socialActions/{encoded_id}/comments",
            {"count": min(limit, 100)},
        )
        comments = []
        for item in data.get("elements", []):
            actor = item.get("actor", "")
            comments.append(Comment(
                comment_id=item.get("$URN", ""),
                post_id=post_id,
                author_id=actor,
                author_name=actor,
                text=item.get("message", {}).get("text", ""),
                created_at=item.get("created", {}).get("time", ""),
                is_reply=bool(item.get("parentComment")),
                parent_comment_id=item.get("parentComment"),
            ))
        return comments

    async def reply_to_comment(self, comment_id: str, reply_text: str) -> bool:
        try:
            encoded_post = comment_id.split(",")[0].replace(":", "%3A")
            await self._post(
                f"{LI_API_BASE}/socialActions/{encoded_post}/comments",
                {
                    "actor": self.author_urn,
                    "message": {"text": reply_text},
                    "parentComment": comment_id,
                },
            )
            return True
        except Exception as exc:
            self.logger.error("Failed to reply to LI comment %s: %s", comment_id, exc)
            return False

    # ── Messaging ─────────────────────────────────────────────────────────────

    async def get_dms(self, *, limit: int = 20, unread_only: bool = True) -> List[DirectMessage]:
        """
        LinkedIn Messaging API (requires 'w_messages' scope — invitation-only).
        Returns empty list with a warning if not available.
        """
        try:
            data = await self._get(
                f"{LI_API_BASE}/messages",
                {"count": limit, "q": "memberAndEntity" if unread_only else "member"},
            )
            dms = []
            for item in data.get("elements", []):
                sender = item.get("from", {}).get("com.linkedin.voyager.messaging.MessagingMember", {})
                dms.append(DirectMessage(
                    message_id=item.get("entityUrn", ""),
                    sender_id=sender.get("entityUrn", ""),
                    sender_name=sender.get("name", ""),
                    text=item.get("body", {}).get("text", ""),
                    created_at=item.get("createdAt", ""),
                ))
            return dms
        except Exception as exc:
            self.logger.warning("LinkedIn Messages API unavailable: %s", exc)
            return []

    async def send_dm(self, user_id: str, message: str) -> bool:
        """
        Send a LinkedIn message.
        Requires 'w_messages' scope.
        """
        try:
            await self._post(f"{LI_API_BASE}/messages", {
                "recipients": [{"com.linkedin.voyager.messaging.MessagingMember": {"entityUrn": user_id}}],
                "body": message,
            })
            return True
        except Exception as exc:
            self.logger.error("Failed to send LI DM to %s: %s", user_id, exc)
            return False

    # ── Insights ───────────────────────────────────────────────────────────────

    async def get_post_insights(self, post_id: str) -> PostInsights:
        encoded_id = post_id.replace(":", "%3A")
        data = await self._get(
            f"{LI_API_BASE}/organizationalEntityShareStatistics",
            {
                "q": "organizationalEntity",
                "organizationalEntity": self.author_urn,
                "shares[0]": post_id,
            },
        )
        stats = (data.get("elements", [{}]) or [{}])[0].get("totalShareStatistics", {})

        return PostInsights(
            post_id=post_id,
            platform="linkedin",
            impressions=stats.get("impressionCount", 0),
            likes=stats.get("likeCount", 0),
            comments=stats.get("commentCount", 0),
            shares=stats.get("shareCount", 0),
            click_through=stats.get("clickCount", 0),
        )
