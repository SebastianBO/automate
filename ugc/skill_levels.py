"""
UGC skill-level definitions.

Each level controls:
  - content complexity & tone
  - preferred content formats (image / reel / carousel / video)
  - posting frequency targets
  - hashtag strategy
  - CTA (call-to-action) style
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import List


class SkillLevel(str, Enum):
    BEGINNER     = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED     = "advanced"
    EXPERT       = "expert"


@dataclass
class SkillProfile:
    level: SkillLevel
    label: str
    description: str
    tone: str
    content_formats: List[str]          # e.g. ["image", "reel", "carousel"]
    posts_per_week: int
    hashtag_count: int
    hashtag_strategy: str               # e.g. "niche-only", "mixed", "broad"
    cta_style: str                      # e.g. "question", "link-in-bio", "save-this"
    caption_length: str                 # "short" | "medium" | "long"
    story_frequency: str                # "daily" | "every-other-day" | "weekly"
    engagement_tactics: List[str]


SKILL_LEVELS: dict[SkillLevel, SkillProfile] = {
    SkillLevel.BEGINNER: SkillProfile(
        level=SkillLevel.BEGINNER,
        label="Beginner",
        description=(
            "Just starting out. Content is simple, relatable, and personal. "
            "Focus on building a consistent presence and authentic connection."
        ),
        tone="casual, friendly, relatable",
        content_formats=["image", "story", "reel (15–30 s)"],
        posts_per_week=3,
        hashtag_count=10,
        hashtag_strategy="mixed (50 % niche, 50 % broad)",
        cta_style="question (e.g. 'What do you think? Comment below!')",
        caption_length="short (50–100 words)",
        story_frequency="every-other-day",
        engagement_tactics=[
            "Reply to every comment within 1 hour of posting",
            "Like & comment on 10 accounts in your niche daily",
            "Use polls and question stickers in Stories",
        ],
    ),
    SkillLevel.INTERMEDIATE: SkillProfile(
        level=SkillLevel.INTERMEDIATE,
        label="Intermediate",
        description=(
            "Growing creator. Mix of educational and entertaining content. "
            "Consistent branding, hooks, and engagement loops."
        ),
        tone="informative, upbeat, conversational",
        content_formats=["reel (30–60 s)", "carousel (5–8 slides)", "image", "story"],
        posts_per_week=5,
        hashtag_count=20,
        hashtag_strategy="niche-dominant (70 % niche, 30 % broad)",
        cta_style="save-this (e.g. 'Save this for later!')",
        caption_length="medium (100–200 words)",
        story_frequency="daily",
        engagement_tactics=[
            "Open loops in captions ('Read the full breakdown below')",
            "Cross-promote between platforms",
            "Collaborate with accounts at the same level",
            "Test 2 hook variants per reel",
        ],
    ),
    SkillLevel.ADVANCED: SkillProfile(
        level=SkillLevel.ADVANCED,
        label="Advanced",
        description=(
            "Established creator or brand. Data-driven content calendar, "
            "series-based content, and community building."
        ),
        tone="authoritative, educational, brand-consistent",
        content_formats=["reel (60–90 s)", "carousel (8–12 slides)", "long-form video", "live"],
        posts_per_week=7,
        hashtag_count=25,
        hashtag_strategy="strategic clusters (niche, sub-niche, branded)",
        cta_style="link-in-bio + email capture",
        caption_length="long (200–350 words with storytelling)",
        story_frequency="daily (multiple)",
        engagement_tactics=[
            "Weekly series (e.g. 'Monday Motivation', 'Friday Tips')",
            "Repurpose top posts across all platforms",
            "DM new followers with a welcome sequence",
            "A/B test posting times with analytics",
            "Partner with micro-influencers in niche",
        ],
    ),
    SkillLevel.EXPERT: SkillProfile(
        level=SkillLevel.EXPERT,
        label="Expert",
        description=(
            "Industry thought leader. Full-funnel content strategy, brand deals, "
            "original research, and multi-platform domination."
        ),
        tone="thought-leadership, data-backed, visionary",
        content_formats=["documentary-style video", "carousel (12+ slides)", "live Q&A", "podcast clip"],
        posts_per_week=10,
        hashtag_count=30,
        hashtag_strategy="branded + authority (own hashtags + industry terms)",
        cta_style="full-funnel (newsletter → product → community)",
        caption_length="long-form essay (350+ words)",
        story_frequency="daily (5–10 stories)",
        engagement_tactics=[
            "Original data / survey as content",
            "Thought-leader collab series",
            "Community-driven content (feature followers)",
            "Exclusive content for super-fans (Broadcast Channel, Close Friends)",
            "Quarterly platform audits and pivot",
        ],
    ),
}
