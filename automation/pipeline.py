"""
Automation Pipeline

Orchestrates the full end-to-end flow:

  1. RoutineGenerator → build calendar + generate Fal.AI assets
  2. ContentQueue    → persist slots to DB
  3. Platform clients → post each slot at scheduled time
  4. Engagement loop → auto-reply to comments and DMs
  5. Analytics       → pull and log post insights

Usage:
    pipeline = AutomationPipeline(niche="fitness", skill_level=SkillLevel.INTERMEDIATE)
    await pipeline.run_full_week()
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Dict

from config.settings import settings
from ugc.skill_levels import SkillLevel
from ugc.routine_generator import RoutineGenerator, ContentRoutine, ContentSlot
from social import get_client
from social.base import BasePlatformClient, PostResult
from .content_queue import ContentQueue

logger = logging.getLogger(__name__)

# ── Default DM reply map (keyword → response) ─────────────────────────────────
DEFAULT_DM_REPLIES: Dict[str, str] = {
    "price":     "Hey! Thanks for reaching out 🙌 Drop your email and I'll send you our pricing breakdown!",
    "collab":    "Love the energy! Send me more details about what you have in mind and we'll chat 🤝",
    "how":       "Great question! Check out my latest post for the step-by-step breakdown 👇",
    "help":      "Happy to help! What specifically are you working on? 🎯",
    "course":    "Yes! My course is live — link in bio to grab your spot 🔥",
    "discount":  "I've got something special for you — DM me 'VIP' and I'll hook you up 😊",
    "free":      "I share tons of free value right here! Make sure you're following for daily tips 💡",
    "framework": "Here's the link to the full framework: check the link in my bio! 🚀",
}


class AutomationPipeline:
    """
    Full-stack social media automation pipeline.

    Args:
        niche:        Content niche (e.g. "fitness", "finance")
        skill_level:  SkillLevel enum value
        platforms:    List of platforms to post on (defaults to all configured)
        db_path:      Path to SQLite database
        dry_run:      If True, skip actual API calls (useful for testing)
    """

    def __init__(
        self,
        niche: str,
        skill_level: SkillLevel,
        platforms: Optional[List[str]] = None,
        db_path: str = "./automate.db",
        dry_run: bool = False,
    ):
        self.niche = niche
        self.skill_level = skill_level
        self.platforms = platforms or settings.configured_platforms()
        self.queue = ContentQueue(db_path=db_path)
        self.dry_run = dry_run
        self._clients: Dict[str, BasePlatformClient] = {}

    def _client(self, platform: str) -> BasePlatformClient:
        if platform not in self._clients:
            self._clients[platform] = get_client(platform)
        return self._clients[platform]

    # ── Phase 1: Generate content routine ─────────────────────────────────────

    async def generate_routine(self, generate_assets: bool = True) -> ContentRoutine:
        """Build the weekly calendar and (optionally) generate Fal.AI assets."""
        generator = RoutineGenerator(
            niche=self.niche,
            skill_level=self.skill_level,
            platforms=self.platforms,
        )

        if generate_assets:
            logger.info("Starting full routine (calendar + Fal.AI asset generation) …")
            routine = await generator.run()
        else:
            logger.info("Building calendar only (no asset generation) …")
            routine = generator.build_calendar()

        # Persist to queue
        count = self.queue.enqueue_routine(routine.slots)
        logger.info("Routine ready: %d slots enqueued", count)
        print(routine.summary())
        return routine

    # ── Phase 2: Post a single slot ───────────────────────────────────────────

    async def post_slot(self, slot: ContentSlot) -> Optional[PostResult]:
        """Post a single ContentSlot to its platform."""
        if self.dry_run:
            logger.info("[DRY RUN] Would post slot %s to %s", slot.slot_id, slot.platform)
            self.queue.update_status(slot.slot_id, "posted", post_id="dry_run_id")
            return PostResult(platform=slot.platform, post_id="dry_run_id")

        client = self._client(slot.platform)
        asset_paths = [a.local_path or Path(a.url) for a in slot.assets if a.url or a.local_path]
        caption = slot.full_caption

        try:
            result: Optional[PostResult] = None

            if slot.content_type in ("reel", "video"):
                video_path = next((p for p in asset_paths if str(p).endswith(".mp4")), None)
                if not video_path:
                    logger.warning("No video asset for reel slot %s — skipping", slot.slot_id)
                    return None
                result = await client.post_video(video_path, caption, tags=slot.hashtags)

            elif slot.content_type == "carousel" and len(asset_paths) > 1:
                result = await client.post_carousel(asset_paths, caption, tags=slot.hashtags)

            else:
                # image / story / fallback
                img_path = asset_paths[0] if asset_paths else None
                if not img_path:
                    logger.warning("No image asset for slot %s — skipping", slot.slot_id)
                    return None
                result = await client.post_image(img_path, caption, tags=slot.hashtags)

            if result:
                self.queue.update_status(slot.slot_id, "posted", post_id=result.post_id)
                logger.info(
                    "Posted slot %s → %s (post_id=%s)",
                    slot.slot_id, slot.platform, result.post_id,
                )

            return result

        except Exception as exc:
            self.queue.update_status(slot.slot_id, "failed", error_msg=str(exc))
            logger.error("Failed to post slot %s: %s", slot.slot_id, exc)
            return None

    # ── Phase 3: Batch-post all due slots ─────────────────────────────────────

    async def post_due_slots(self) -> List[PostResult]:
        """Post all generated slots whose scheduled time has passed."""
        due = self.queue.get_due()
        if not due:
            logger.info("No due slots to post")
            return []

        logger.info("Posting %d due slots …", len(due))
        results = []

        for row in due:
            # Reconstruct a minimal ContentSlot from the DB row
            slot = _row_to_slot(row)
            result = await self.post_slot(slot)
            if result:
                results.append(result)
            # Small delay between posts to respect rate limits
            await asyncio.sleep(2)

        return results

    # ── Phase 4: Engagement loop ──────────────────────────────────────────────

    async def run_engagement(
        self,
        post_id: str,
        platform: str,
        *,
        comment_reply: str = "Thanks so much! 🙏 Glad this helped!",
        dm_replies: Optional[Dict[str, str]] = None,
        max_comment_replies: int = 50,
        max_dm_replies: int = 20,
    ) -> Dict[str, int]:
        """
        Auto-reply to comments and DMs for a specific post.
        Returns counts: {"comments": n, "dms": n}
        """
        client = self._client(platform)
        dm_map = dm_replies or DEFAULT_DM_REPLIES

        comment_count = await client.auto_reply_comments(
            post_id,
            reply_template=comment_reply,
            max_replies=max_comment_replies,
        )
        dm_count = await client.auto_reply_dms(dm_map, max_replies=max_dm_replies)

        logger.info(
            "Engagement run on %s/%s: %d comment replies, %d DM replies",
            platform, post_id, comment_count, dm_count,
        )
        return {"comments": comment_count, "dms": dm_count}

    async def run_engagement_all_platforms(
        self,
        post_ids: Dict[str, str],  # {platform: post_id}
        **kwargs,
    ) -> Dict[str, Dict[str, int]]:
        """Run engagement loop across multiple platforms."""
        results = {}
        for platform, post_id in post_ids.items():
            if platform in self.platforms:
                results[platform] = await self.run_engagement(post_id, platform, **kwargs)
        return results

    # ── Phase 5: Analytics ────────────────────────────────────────────────────

    async def fetch_insights(self, post_id: str, platform: str) -> dict:
        """Fetch and log post insights."""
        client = self._client(platform)
        insights = await client.get_post_insights(post_id)
        data = {
            "post_id": insights.post_id,
            "platform": insights.platform,
            "impressions": insights.impressions,
            "reach": insights.reach,
            "likes": insights.likes,
            "comments": insights.comments,
            "shares": insights.shares,
            "saves": insights.saves,
            "video_views": insights.video_views,
            "fetched_at": insights.fetched_at.isoformat(),
        }
        logger.info("Insights for %s/%s: %s", platform, post_id, data)
        return data

    # ── Full-week orchestration ────────────────────────────────────────────────

    async def run_full_week(
        self,
        generate_assets: bool = True,
        auto_post: bool = False,
    ) -> ContentRoutine:
        """
        Complete pipeline:
          1. Generate routine + Fal.AI assets
          2. Persist to queue
          3. (optional) immediately post all due slots
        """
        routine = await self.generate_routine(generate_assets=generate_assets)

        if auto_post:
            logger.info("Auto-posting all generated slots …")
            await self.post_due_slots()

        return routine

    # ── Queue status ──────────────────────────────────────────────────────────

    def queue_stats(self) -> dict:
        return self.queue.stats()

    def print_queue(self, status: Optional[str] = None) -> None:
        rows = self.queue.get_all(status=status, limit=200)
        if not rows:
            print(f"No slots found (status={status})")
            return
        print(f"\n{'SlotID':<45} {'Platform':<12} {'Status':<12} {'Scheduled':<22} {'Type':<12}")
        print("-" * 110)
        for r in rows:
            print(f"{r['slot_id']:<45} {r['platform']:<12} {r['status']:<12} {r['scheduled_at']:<22} {r['content_type']:<12}")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _row_to_slot(row: dict) -> ContentSlot:
    """Reconstruct a minimal ContentSlot from a DB row dict."""
    from ugc.routine_generator import ContentSlot
    from ugc.fal_client import GeneratedAsset

    asset_urls = json.loads(row.get("asset_urls") or "[]")
    hashtags = json.loads(row.get("hashtags") or "[]")

    assets = [GeneratedAsset(url=u) for u in asset_urls if u]

    # scheduled_at is stored as ISO string; parse just the date/time parts
    scheduled_at_str = row.get("scheduled_at", "")
    try:
        scheduled_dt = datetime.fromisoformat(scheduled_at_str)
        scheduled_date = scheduled_dt.date()
        scheduled_time = scheduled_dt.strftime("%H:%M")
    except ValueError:
        from datetime import date as date_cls
        scheduled_date = date_cls.today()
        scheduled_time = "12:00"

    return ContentSlot(
        slot_id=row["slot_id"],
        scheduled_date=scheduled_date,
        scheduled_time=scheduled_time,
        platform=row["platform"],
        content_type=row["content_type"],
        niche=row["niche"],
        skill_level=SkillLevel(row["skill_level"]),
        hook=row.get("hook", ""),
        caption=row.get("caption", ""),
        hashtags=hashtags,
        assets=assets,
        status=row.get("status", "pending"),
        post_id=row.get("post_id"),
    )
