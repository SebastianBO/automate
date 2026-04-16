"""
UGC Routine Generator

Given a niche, skill level, and target platforms this module:
  1. Builds a weekly content calendar
  2. Generates captions + hooks for each slot
  3. Uses Fal.AI to generate images / videos
  4. Returns a fully-populated ContentRoutine ready for the automation pipeline
"""
from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional, Dict

from config.settings import settings
from .skill_levels import SkillLevel, SKILL_LEVELS, SkillProfile
from .content_templates import ContentTemplate, build_template, PLATFORM_SPECS
from .fal_client import FalClient, GeneratedAsset

logger = logging.getLogger(__name__)


# ── Data models ───────────────────────────────────────────────────────────────

@dataclass
class ContentSlot:
    """A single scheduled post."""
    slot_id: str
    scheduled_date: date
    scheduled_time: str                  # "HH:MM"
    platform: str
    content_type: str                    # "image" | "reel" | "carousel" | "video" | "story"
    niche: str
    skill_level: SkillLevel
    hook: str
    caption: str
    hashtags: List[str]
    assets: List[GeneratedAsset] = field(default_factory=list)
    status: str = "pending"              # pending | generated | posted | failed
    post_id: Optional[str] = None        # returned by platform after posting
    metadata: dict = field(default_factory=dict)

    @property
    def full_caption(self) -> str:
        """Caption + hashtags as a single string."""
        tag_str = " ".join(self.hashtags)
        return f"{self.caption}\n\n{tag_str}"

    @property
    def scheduled_at(self) -> datetime:
        h, m = self.scheduled_time.split(":")
        return datetime(
            self.scheduled_date.year,
            self.scheduled_date.month,
            self.scheduled_date.day,
            int(h), int(m),
        )


@dataclass
class ContentRoutine:
    """A full weekly content plan."""
    niche: str
    skill_level: SkillLevel
    platforms: List[str]
    week_start: date
    slots: List[ContentSlot] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)

    @property
    def by_platform(self) -> Dict[str, List[ContentSlot]]:
        result: Dict[str, List[ContentSlot]] = {}
        for slot in self.slots:
            result.setdefault(slot.platform, []).append(slot)
        return result

    @property
    def pending_slots(self) -> List[ContentSlot]:
        return [s for s in self.slots if s.status == "pending"]

    @property
    def generated_slots(self) -> List[ContentSlot]:
        return [s for s in self.slots if s.status == "generated"]

    def summary(self) -> str:
        lines = [
            f"Content Routine — {self.niche} ({self.skill_level.value.title()})",
            f"Week of {self.week_start}  |  Platforms: {', '.join(self.platforms)}",
            f"Total slots: {len(self.slots)}",
            "",
        ]
        for platform, slots in self.by_platform.items():
            lines.append(f"  {platform.upper()} ({len(slots)} posts)")
            for s in slots:
                lines.append(f"    {s.scheduled_date} {s.scheduled_time}  [{s.content_type}]  {s.hook[:60]}…")
        return "\n".join(lines)


# ── Optimal post times per platform ───────────────────────────────────────────

BEST_TIMES: Dict[str, Dict[str, List[str]]] = {
    "instagram": {
        "Mon": ["09:00", "18:00"],
        "Tue": ["08:00", "17:00"],
        "Wed": ["11:00", "19:00"],
        "Thu": ["09:00", "18:00"],
        "Fri": ["08:00", "16:00"],
        "Sat": ["10:00", "14:00"],
        "Sun": ["11:00", "15:00"],
    },
    "facebook": {
        "Mon": ["13:00"],
        "Tue": ["13:00", "15:00"],
        "Wed": ["13:00"],
        "Thu": ["14:00"],
        "Fri": ["13:00"],
        "Sat": ["12:00"],
        "Sun": ["13:00"],
    },
    "tiktok": {
        "Mon": ["06:00", "10:00", "22:00"],
        "Tue": ["02:00", "04:00", "09:00"],
        "Wed": ["07:00", "08:00", "11:00"],
        "Thu": ["09:00", "12:00", "19:00"],
        "Fri": ["05:00", "13:00", "15:00"],
        "Sat": ["11:00", "20:00"],
        "Sun": ["07:00", "08:00"],
    },
    "linkedin": {
        "Tue": ["08:00", "10:00", "12:00"],
        "Wed": ["09:00", "10:00"],
        "Thu": ["08:00", "10:00", "12:00"],
    },
}

CONTENT_TYPE_ROTATION: Dict[str, List[str]] = {
    "instagram": ["reel", "carousel", "image", "reel", "story", "carousel", "reel"],
    "facebook":  ["image", "video", "image", "video", "image"],
    "tiktok":    ["video", "video", "video", "video", "video"],
    "linkedin":  ["image", "carousel", "image"],
}


# ── Caption builder ───────────────────────────────────────────────────────────

def _build_caption(template: ContentTemplate, hook: str, platform: str) -> str:
    """
    Fill the caption frame with sensible placeholder content.
    In production you'd swap this with an LLM call.
    """
    frame = template.caption_frame
    niche = template.niche

    # Beginner
    if template.skill_level == SkillLevel.BEGINNER:
        cap = frame.format(
            hook=hook,
            personal_story_or_tip=f"When I first started with {niche}, I had no idea what I was doing. Here are 3 things that changed everything for me.",
            point_1=f"Consistency > perfection in {niche}",
            point_2=f"Find your community — other {niche} lovers will help you grow",
            point_3=f"Document the journey, don't wait until you're 'ready'",
            cta_question=f"What's one thing you wish you knew when you started {niche}? Drop it below! 👇",
        )
    # Intermediate
    elif template.skill_level == SkillLevel.INTERMEDIATE:
        cap = frame.format(
            hook=hook,
            context_sentence=f"Most people get stuck at the same 3 {niche} mistakes. Here's the exact process I use to break through plateaus.",
            step_1=f"Audit your current {niche} approach — be brutally honest",
            step_2=f"Identify your one bottleneck (not 10, just one)",
            step_3=f"Build a 30-day {niche} sprint around fixing that single thing",
            step_4=f"Measure weekly and iterate — speed beats perfection",
            cta_link_or_dm=f"Want the full {niche} framework? DM me 'FRAMEWORK' and I'll send it over.",
        )
    # Advanced
    elif template.skill_level == SkillLevel.ADVANCED:
        cap = frame.format(
            hook=hook,
            story_or_data_point=f"After 2 years in {niche} and studying 100+ top accounts, I found the pattern nobody talks about.",
            framework_1=f"Start with the outcome: what does your audience NEED from {niche} content?",
            framework_2=f"Build content pillars (3–5 topics max) that support that outcome",
            framework_3=f"Create a series — named, recurring, recognizable",
            framework_4=f"Cross-repurpose: one idea → 5 pieces of content",
            framework_5=f"Track what works, kill what doesn't — monthly audit",
            result_proof=f"This framework took me from 2k → 50k in {niche} in under 6 months.",
            niche=niche,
            cta_full=f"Follow for weekly {niche} breakdowns. Link in bio for the full course.",
        )
    # Expert
    else:
        cap = frame.format(
            hook=hook,
            thesis_statement=f"The {niche} landscape is shifting — and most creators are still playing the 2022 game.",
            in_depth_body_paragraph_1=f"I've spent the last 12 months studying where {niche} is headed. The data is clear: authenticity + consistency + niche authority = long-term compound growth. Broad, generic {niche} content is dying.",
            in_depth_body_paragraph_2=f"The creators winning right now in {niche} share three traits: (1) they own a specific sub-niche, (2) they have a signature content format, (3) they treat their audience like a community, not a number.",
            takeaway_1=f"Niche down further than feels comfortable in {niche}",
            takeaway_2=f"Your content format IS your brand — be consistent",
            takeaway_3=f"Community compounds: 1,000 true fans > 100,000 passive followers",
            data_or_quote=f'"The riches are in the niches." — still true in {niche}, now more than ever.',
            branded_hashtags=" ".join(template.hashtag_sets.get("branded", [])),
        )

    # Trim to platform character limit
    max_len = PLATFORM_SPECS.get(platform, {}).get("max_caption_chars", 2200)
    if len(cap) > max_len:
        cap = cap[: max_len - 3] + "..."

    return cap


def _build_hashtags(template: ContentTemplate, platform: str) -> List[str]:
    """Select and cap hashtags for the platform."""
    max_tags = PLATFORM_SPECS.get(platform, {}).get("max_hashtags", 30)
    profile = SKILL_LEVELS[template.skill_level]
    target_count = min(profile.hashtag_count, max_tags)

    niche_tags = template.hashtag_sets.get("niche", [])
    broad_tags = template.hashtag_sets.get("broad", [])
    branded_tags = template.hashtag_sets.get("branded", [])

    # LinkedIn: fewer, more professional
    if platform == "linkedin":
        return (branded_tags + niche_tags)[:target_count]

    pool = niche_tags + broad_tags + branded_tags
    random.shuffle(pool)
    return pool[:target_count]


# ── RoutineGenerator ──────────────────────────────────────────────────────────

class RoutineGenerator:
    """
    Builds and (optionally) generates a full weekly UGC content routine.

    Args:
        niche:        Topic/industry (e.g. "fitness", "personal finance")
        skill_level:  SkillLevel enum value
        platforms:    List of platform names to target
        week_start:   Monday of the target week (defaults to upcoming Monday)
        fal_client:   FalClient instance (created automatically if None)
    """

    def __init__(
        self,
        niche: str,
        skill_level: SkillLevel,
        platforms: Optional[List[str]] = None,
        week_start: Optional[date] = None,
        fal_client: Optional[FalClient] = None,
    ):
        self.niche = niche
        self.skill_level = skill_level
        self.profile: SkillProfile = SKILL_LEVELS[skill_level]
        self.platforms = platforms or settings.configured_platforms() or ["instagram"]
        self.week_start = week_start or _next_monday()
        self.template = build_template(niche, skill_level)
        self._fal: Optional[FalClient] = fal_client
        self._output_dir = settings.ensure_output_dir() / niche.lower().replace(" ", "_")
        self._slot_counter = 0

    @property
    def fal(self) -> FalClient:
        if self._fal is None:
            self._fal = FalClient()
        return self._fal

    # ── Calendar building ─────────────────────────────────────────────────────

    def build_calendar(self) -> ContentRoutine:
        """
        Build the weekly content calendar (no asset generation — fast).
        Returns a ContentRoutine with all slots in 'pending' status.
        """
        routine = ContentRoutine(
            niche=self.niche,
            skill_level=self.skill_level,
            platforms=self.platforms,
            week_start=self.week_start,
        )

        for platform in self.platforms:
            slots = self._plan_platform_week(platform)
            routine.slots.extend(slots)

        # Sort by scheduled datetime
        routine.slots.sort(key=lambda s: s.scheduled_at)
        logger.info("Calendar built: %d slots across %s", len(routine.slots), self.platforms)
        return routine

    def _plan_platform_week(self, platform: str) -> List[ContentSlot]:
        """Create posting slots for one platform for the week."""
        slots: List[ContentSlot] = []
        platform_times = BEST_TIMES.get(platform, {})
        content_rotation = CONTENT_TYPE_ROTATION.get(platform, ["image"])
        rotation_index = 0

        for day_offset in range(7):
            day = self.week_start + timedelta(days=day_offset)
            day_name = day.strftime("%a")  # e.g. "Mon"

            times_today = platform_times.get(day_name, [])
            if not times_today:
                continue

            for post_time in times_today:
                content_type = content_rotation[rotation_index % len(content_rotation)]
                rotation_index += 1

                hook = random.choice(self.template.hook_examples)
                caption = _build_caption(self.template, hook, platform)
                hashtags = _build_hashtags(self.template, platform)

                self._slot_counter += 1
                slot = ContentSlot(
                    slot_id=f"{platform}_{day.isoformat()}_{post_time.replace(':', '')}_{self._slot_counter:03d}",
                    scheduled_date=day,
                    scheduled_time=post_time,
                    platform=platform,
                    content_type=content_type,
                    niche=self.niche,
                    skill_level=self.skill_level,
                    hook=hook,
                    caption=caption,
                    hashtags=hashtags,
                )
                slots.append(slot)

        return slots

    # ── Asset generation ──────────────────────────────────────────────────────

    async def generate_assets(self, routine: ContentRoutine) -> ContentRoutine:
        """
        Generate Fal.AI assets for all pending slots in the routine.
        Runs image slots in parallel; video slots sequentially (rate limits).
        """
        image_tasks = []
        video_tasks = []

        for slot in routine.pending_slots:
            if slot.content_type in ("image", "story", "carousel"):
                image_tasks.append(slot)
            else:
                video_tasks.append(slot)

        # Images — parallel
        if image_tasks:
            await asyncio.gather(*[self._generate_for_slot(slot) for slot in image_tasks])

        # Videos — sequential to avoid hammering the API
        for slot in video_tasks:
            await self._generate_for_slot(slot)

        return routine

    async def _generate_for_slot(self, slot: ContentSlot) -> None:
        """Generate assets for a single content slot."""
        out_dir = self._output_dir / slot.platform / slot.scheduled_date.isoformat()
        spec = PLATFORM_SPECS.get(slot.platform, {})

        try:
            if slot.content_type == "carousel":
                # Generate one image per slide (3–5 slides)
                slide_count = random.randint(3, min(5, spec.get("carousel", {}).get("max_slides", 5)))
                prompts = [
                    f"{self.template.image_prompt} Slide {i + 1} of {slide_count}."
                    for i in range(slide_count)
                ]
                w = spec.get("carousel", spec.get("image", {})).get("width", 1080)
                h = spec.get("carousel", spec.get("image", {})).get("height", 1080)
                assets = await self.fal.generate_carousel_images(
                    prompts, width=w, height=h, output_dir=out_dir
                )
                slot.assets = assets

            elif slot.content_type in ("reel", "video"):
                w = spec.get("reel", spec.get("video", {})).get("width", 1080)
                h = spec.get("reel", spec.get("video", {})).get("height", 1920)
                asset = await self.fal.generate_video(
                    self.template.video_prompt,
                    width=w, height=h,
                    output_dir=out_dir,
                )
                slot.assets = [asset]

            else:
                # image / story
                img_spec = spec.get(slot.content_type, spec.get("image", {}))
                w = img_spec.get("width", 1080)
                h = img_spec.get("height", 1080)
                assets = await self.fal.generate_image(
                    self.template.image_prompt,
                    width=w, height=h,
                    output_dir=out_dir,
                )
                slot.assets = assets

            slot.status = "generated"
            logger.info("Generated assets for slot %s (%s)", slot.slot_id, slot.content_type)

        except Exception as exc:
            slot.status = "failed"
            slot.metadata["error"] = str(exc)
            logger.error("Failed to generate assets for slot %s: %s", slot.slot_id, exc)

    # ── Convenience: build + generate in one call ─────────────────────────────

    async def run(self) -> ContentRoutine:
        """Build calendar AND generate all assets."""
        routine = self.build_calendar()
        logger.info("Starting asset generation for %d slots …", len(routine.slots))
        routine = await self.generate_assets(routine)
        return routine

    def run_sync(self) -> ContentRoutine:
        return asyncio.run(self.run())


# ── Helpers ───────────────────────────────────────────────────────────────────

def _next_monday() -> date:
    today = date.today()
    days_ahead = (7 - today.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return today + timedelta(days=days_ahead)
