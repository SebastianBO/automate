"""
Content Scheduler — APScheduler-based scheduler that watches the queue
and fires posts at their scheduled time.

Usage:
    scheduler = ContentScheduler(pipeline)
    scheduler.start()   # non-blocking
    scheduler.block()   # blocks until Ctrl+C
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .pipeline import AutomationPipeline
from .content_queue import ContentQueue

logger = logging.getLogger(__name__)


class ContentScheduler:
    """
    Wraps APScheduler to drive the automation pipeline on a schedule.

    Jobs:
      - post_due       : every 5 minutes — posts any slots whose time has passed
      - engagement     : every 30 minutes — replies to new comments/DMs
      - weekly_routine : Monday 00:01 — generates next week's routine
      - cleanup        : Sunday 23:00 — purges old DB rows
    """

    def __init__(
        self,
        pipeline: AutomationPipeline,
        timezone: str = "America/New_York",
    ):
        self.pipeline = pipeline
        self.queue = ContentQueue()
        self.scheduler = AsyncIOScheduler(timezone=timezone)
        self._setup_jobs()

    def _setup_jobs(self) -> None:
        # ── Post due slots every 5 minutes ────────────────────────────────────
        self.scheduler.add_job(
            self._job_post_due,
            trigger=IntervalTrigger(minutes=5),
            id="post_due",
            name="Post due content slots",
            replace_existing=True,
        )

        # ── Engagement loop every 30 minutes ──────────────────────────────────
        self.scheduler.add_job(
            self._job_engagement,
            trigger=IntervalTrigger(minutes=30),
            id="engagement",
            name="Auto-reply to comments & DMs",
            replace_existing=True,
        )

        # ── Generate next week's routine every Monday at 00:01 ────────────────
        self.scheduler.add_job(
            self._job_weekly_routine,
            trigger=CronTrigger(day_of_week="mon", hour=0, minute=1),
            id="weekly_routine",
            name="Generate weekly content routine",
            replace_existing=True,
        )

        # ── Weekly analytics report every Sunday at 18:00 ─────────────────────
        self.scheduler.add_job(
            self._job_analytics_report,
            trigger=CronTrigger(day_of_week="sun", hour=18, minute=0),
            id="analytics_report",
            name="Weekly analytics report",
            replace_existing=True,
        )

        # ── DB cleanup every Sunday at 23:00 ──────────────────────────────────
        self.scheduler.add_job(
            self._job_cleanup,
            trigger=CronTrigger(day_of_week="sun", hour=23, minute=0),
            id="cleanup",
            name="Clean up old queue entries",
            replace_existing=True,
        )

        logger.info("Scheduler jobs registered: %s", [j.name for j in self.scheduler.get_jobs()])

    # ── Job implementations ───────────────────────────────────────────────────

    async def _job_post_due(self) -> None:
        """Check queue and post any due slots."""
        try:
            results = await self.pipeline.post_due_slots()
            if results:
                logger.info("[Scheduler] Posted %d slots", len(results))
        except Exception as exc:
            logger.error("[Scheduler] post_due error: %s", exc)

    async def _job_engagement(self) -> None:
        """
        Auto-reply to new comments and DMs across all platforms.
        Iterates over recently posted slots.
        """
        try:
            posted = self.queue.get_all(status="posted", limit=50)
            for row in posted:
                # Only engage on posts from the last 48 hours
                updated_at = row.get("updated_at", "")
                try:
                    updated_dt = datetime.fromisoformat(updated_at)
                    if datetime.now() - updated_dt > timedelta(hours=48):
                        continue
                except ValueError:
                    continue

                post_id = row.get("post_id")
                platform = row.get("platform")
                if not post_id or not platform:
                    continue

                await self.pipeline.run_engagement(post_id, platform)
                await asyncio.sleep(1)  # gentle rate limiting
        except Exception as exc:
            logger.error("[Scheduler] engagement error: %s", exc)

    async def _job_weekly_routine(self) -> None:
        """Generate next week's content routine and enqueue assets."""
        try:
            logger.info("[Scheduler] Generating next week's content routine …")
            await self.pipeline.generate_routine(generate_assets=True)
        except Exception as exc:
            logger.error("[Scheduler] weekly_routine error: %s", exc)

    async def _job_analytics_report(self) -> None:
        """Pull insights for all posts from the past week and log them."""
        try:
            posted = self.queue.get_all(status="posted", limit=200)
            logger.info("[Analytics] Fetching insights for %d posts …", len(posted))
            for row in posted:
                post_id = row.get("post_id")
                platform = row.get("platform")
                if post_id and platform:
                    try:
                        await self.pipeline.fetch_insights(post_id, platform)
                    except Exception as e:
                        logger.warning("[Analytics] Could not fetch %s/%s: %s", platform, post_id, e)
                    await asyncio.sleep(0.5)
        except Exception as exc:
            logger.error("[Scheduler] analytics_report error: %s", exc)

    async def _job_cleanup(self) -> None:
        try:
            removed = self.queue.clear_old(days=30)
            logger.info("[Scheduler] Cleaned up %d old queue entries", removed)
        except Exception as exc:
            logger.error("[Scheduler] cleanup error: %s", exc)

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the scheduler (non-blocking)."""
        self.scheduler.start()
        logger.info("ContentScheduler started")

    def stop(self) -> None:
        self.scheduler.shutdown(wait=False)
        logger.info("ContentScheduler stopped")

    async def block(self) -> None:
        """Run the event loop forever (until Ctrl+C)."""
        self.start()
        try:
            while True:
                await asyncio.sleep(60)
        except (KeyboardInterrupt, SystemExit):
            self.stop()

    def list_jobs(self) -> None:
        for job in self.scheduler.get_jobs():
            next_run = job.next_run_time
            print(f"  {job.name:<45} next: {next_run}")

    # ── Manual triggers ───────────────────────────────────────────────────────

    async def trigger_post_now(self) -> None:
        """Manually trigger the post-due job."""
        await self._job_post_due()

    async def trigger_engagement_now(self) -> None:
        """Manually trigger the engagement loop."""
        await self._job_engagement()

    async def trigger_new_routine(self) -> None:
        """Manually generate a fresh weekly routine."""
        await self._job_weekly_routine()
