"""
Abstract base class for all social media platform clients.

Every platform client must implement:
  - post_image()
  - post_video()
  - post_carousel()     (optional — defaults to posting first image)
  - reply_to_comment()
  - send_dm()
  - get_comments()
  - get_dms()
  - get_post_insights()
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Dict, Any

logger = logging.getLogger(__name__)


@dataclass
class PostResult:
    platform: str
    post_id: str
    url: Optional[str] = None
    status: str = "published"
    published_at: datetime = field(default_factory=datetime.now)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Comment:
    comment_id: str
    post_id: str
    author_id: str
    author_name: str
    text: str
    created_at: datetime
    is_reply: bool = False
    parent_comment_id: Optional[str] = None


@dataclass
class DirectMessage:
    message_id: str
    sender_id: str
    sender_name: str
    text: str
    created_at: datetime
    thread_id: Optional[str] = None


@dataclass
class PostInsights:
    post_id: str
    platform: str
    impressions: int = 0
    reach: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    saves: int = 0
    video_views: int = 0
    click_through: int = 0
    fetched_at: datetime = field(default_factory=datetime.now)


class BasePlatformClient(ABC):
    """Abstract social media platform client."""

    platform_name: str = "unknown"

    def __init__(self):
        self.logger = logging.getLogger(f"social.{self.platform_name}")

    # ── Publishing ─────────────────────────────────────────────────────────────

    @abstractmethod
    async def post_image(
        self,
        image_path: Path,
        caption: str,
        *,
        tags: Optional[List[str]] = None,
        location: Optional[str] = None,
    ) -> PostResult:
        """Upload and publish a single image."""
        ...

    @abstractmethod
    async def post_video(
        self,
        video_path: Path,
        caption: str,
        *,
        thumbnail_path: Optional[Path] = None,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """Upload and publish a video / reel."""
        ...

    async def post_carousel(
        self,
        image_paths: List[Path],
        caption: str,
        *,
        tags: Optional[List[str]] = None,
    ) -> PostResult:
        """Publish a carousel / multi-image post. Default: post first image."""
        self.logger.warning(
            "%s does not support native carousel — posting first image only",
            self.platform_name,
        )
        return await self.post_image(image_paths[0], caption, tags=tags)

    # ── Engagement ────────────────────────────────────────────────────────────

    @abstractmethod
    async def reply_to_comment(self, comment_id: str, reply_text: str) -> bool:
        """Reply to a comment on a post."""
        ...

    @abstractmethod
    async def send_dm(self, user_id: str, message: str) -> bool:
        """Send a direct message to a user."""
        ...

    @abstractmethod
    async def get_comments(
        self,
        post_id: str,
        *,
        limit: int = 50,
        since: Optional[datetime] = None,
    ) -> List[Comment]:
        """Fetch comments on a post."""
        ...

    @abstractmethod
    async def get_dms(
        self,
        *,
        limit: int = 20,
        unread_only: bool = True,
    ) -> List[DirectMessage]:
        """Fetch incoming direct messages."""
        ...

    # ── Analytics ─────────────────────────────────────────────────────────────

    @abstractmethod
    async def get_post_insights(self, post_id: str) -> PostInsights:
        """Fetch engagement/reach metrics for a published post."""
        ...

    # ── Auto-engagement helpers ───────────────────────────────────────────────

    async def auto_reply_comments(
        self,
        post_id: str,
        reply_template: str = "Thanks for your comment! 🙌",
        *,
        since: Optional[datetime] = None,
        skip_authors: Optional[List[str]] = None,
        max_replies: int = 50,
    ) -> int:
        """
        Fetch new comments on `post_id` and auto-reply to each.
        Returns the number of replies sent.
        """
        skip_authors = skip_authors or []
        comments = await self.get_comments(post_id, since=since)
        replied = 0

        for comment in comments[:max_replies]:
            if comment.author_id in skip_authors:
                continue
            if comment.is_reply:
                continue  # Don't reply to replies (avoid loops)

            success = await self.reply_to_comment(comment.comment_id, reply_template)
            if success:
                replied += 1
                self.logger.info(
                    "Replied to comment %s by %s on %s",
                    comment.comment_id, comment.author_name, self.platform_name,
                )

        return replied

    async def auto_reply_dms(
        self,
        reply_map: Dict[str, str],
        *,
        fallback_reply: str = "Thanks for reaching out! I'll get back to you soon. 🙏",
        max_replies: int = 20,
    ) -> int:
        """
        Fetch unread DMs and auto-reply using keyword-based reply_map.
        reply_map = {"keyword": "response", ...}
        Returns the number of replies sent.
        """
        dms = await self.get_dms(unread_only=True, limit=max_replies)
        replied = 0

        for dm in dms:
            text_lower = dm.text.lower()
            response = fallback_reply

            for keyword, reply_text in reply_map.items():
                if keyword.lower() in text_lower:
                    response = reply_text
                    break

            success = await self.send_dm(dm.sender_id, response)
            if success:
                replied += 1
                self.logger.info(
                    "Auto-replied to DM from %s on %s",
                    dm.sender_name, self.platform_name,
                )

        return replied
