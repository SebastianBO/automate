"""
Content templates and Fal.AI prompt blueprints per skill level and content type.

Each template has:
  - image_prompt   : prompt string for Fal.AI image generation
  - video_prompt   : prompt string for Fal.AI video generation
  - caption_frame  : fill-in-the-blank caption structure
  - hook_examples  : first-line hooks that stop the scroll
  - hashtag_sets   : curated hashtag groups by strategy
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict
from .skill_levels import SkillLevel


@dataclass
class ContentTemplate:
    skill_level: SkillLevel
    niche: str
    image_prompt: str
    video_prompt: str
    caption_frame: str
    hook_examples: List[str]
    hashtag_sets: Dict[str, List[str]]   # {"niche": [...], "broad": [...], "branded": [...]}


def build_template(niche: str, skill_level: SkillLevel) -> ContentTemplate:
    """
    Generate a ContentTemplate for a given niche and skill level.
    The prompts use placeholders ({niche}, {skill_level}) that the
    RoutineGenerator fills in dynamically.
    """
    niche_lower = niche.lower()

    # ── Hook bank (shared across skill levels, filtered by complexity) ─────────
    all_hooks: Dict[SkillLevel, List[str]] = {
        SkillLevel.BEGINNER: [
            f"I wish someone told me this about {niche} sooner...",
            f"3 things I learned in my first month of {niche} 👇",
            f"Stop doing THIS if you're new to {niche}",
            f"This {niche} mistake cost me weeks — don't do it",
            f"My honest {niche} journey (no BS)",
        ],
        SkillLevel.INTERMEDIATE: [
            f"The {niche} strategy that 10x'd my results in 30 days",
            f"Why 90% of {niche} creators plateau (and how to avoid it)",
            f"Save this — complete {niche} roadmap for 2025",
            f"Nobody talks about this {niche} technique...",
            f"I tested 5 {niche} methods so you don't have to",
        ],
        SkillLevel.ADVANCED: [
            f"The data behind the best {niche} content (I analyzed 100 posts)",
            f"Advanced {niche} framework: how I went from 0 to 50k",
            f"Breaking down a viral {niche} post — swipe to learn the formula",
            f"This {niche} content series strategy is underrated",
            f"My full {niche} content system (behind the scenes)",
        ],
        SkillLevel.EXPERT: [
            f"The future of {niche} — my predictions for 2025–2026",
            f"I surveyed 500 {niche} professionals. Here's what they said.",
            f"Unpopular opinion: everything you know about {niche} is wrong",
            f"The {niche} playbook that generated $1M+ in results",
            f"Inside the {niche} strategy no one is sharing publicly",
        ],
    }

    # ── Caption frames ─────────────────────────────────────────────────────────
    caption_frames: Dict[SkillLevel, str] = {
        SkillLevel.BEGINNER: (
            "{hook}\n\n"
            "{personal_story_or_tip}\n\n"
            "Here's what I found:\n"
            "• {point_1}\n"
            "• {point_2}\n"
            "• {point_3}\n\n"
            "{cta_question}"
        ),
        SkillLevel.INTERMEDIATE: (
            "{hook}\n\n"
            "{context_sentence}\n\n"
            "Here's the breakdown:\n"
            "1️⃣ {step_1}\n"
            "2️⃣ {step_2}\n"
            "3️⃣ {step_3}\n"
            "4️⃣ {step_4}\n\n"
            "💾 Save this so you don't forget.\n\n"
            "{cta_link_or_dm}"
        ),
        SkillLevel.ADVANCED: (
            "{hook}\n\n"
            "{story_or_data_point}\n\n"
            "The framework:\n"
            "▸ {framework_1}\n"
            "▸ {framework_2}\n"
            "▸ {framework_3}\n"
            "▸ {framework_4}\n"
            "▸ {framework_5}\n\n"
            "{result_proof}\n\n"
            "Follow for more {niche} breakdowns.\n"
            "{cta_full}"
        ),
        SkillLevel.EXPERT: (
            "{hook}\n\n"
            "{thesis_statement}\n\n"
            "{in_depth_body_paragraph_1}\n\n"
            "{in_depth_body_paragraph_2}\n\n"
            "Key takeaways:\n"
            "→ {takeaway_1}\n"
            "→ {takeaway_2}\n"
            "→ {takeaway_3}\n\n"
            "{data_or_quote}\n\n"
            "Full breakdown in bio link. "
            "Subscribe to my newsletter for the deep-dive edition.\n\n"
            "{branded_hashtags}"
        ),
    }

    # ── Image prompts ──────────────────────────────────────────────────────────
    image_prompts: Dict[SkillLevel, str] = {
        SkillLevel.BEGINNER: (
            f"Bright, warm lifestyle photo. Person genuinely engaging with {niche_lower}. "
            "Casual home or outdoor setting. Natural light. Authentic, unpolished feel. "
            "Relatable and approachable. Social-media square crop. 4K."
        ),
        SkillLevel.INTERMEDIATE: (
            f"Clean, on-brand flat-lay or lifestyle shot showcasing {niche_lower}. "
            "Cohesive color palette. Clear subject. Space for text overlay. "
            "Professional but not corporate. Instagram-optimized composition. 4K."
        ),
        SkillLevel.ADVANCED: (
            f"High-production editorial photo for {niche_lower} content. "
            "Dramatic lighting, intentional depth of field, brand-consistent aesthetic. "
            "Could appear in a magazine or premium brand campaign. 4K."
        ),
        SkillLevel.EXPERT: (
            f"Cinematic, thought-leadership visual for {niche_lower}. "
            "Minimalist or conceptual composition. Premium feel — think Forbes, TED, Wired. "
            "Works as a statement piece on any platform. Ultra-sharp, 4K."
        ),
    }

    # ── Video / reel prompts ───────────────────────────────────────────────────
    video_prompts: Dict[SkillLevel, str] = {
        SkillLevel.BEGINNER: (
            f"Short-form vertical video, 15–30 seconds. Person casually talking to camera "
            f"about {niche_lower}. Natural background. Upbeat music. Jump cuts. "
            "Captions burned in. Authentic, energetic, TikTok / Reels style."
        ),
        SkillLevel.INTERMEDIATE: (
            f"30–60 second vertical reel. Hook in first 3 seconds. "
            f"Tutorial or list-style breakdown of {niche_lower}. "
            "Text overlays, B-roll transitions, trending audio. CTA at end."
        ),
        SkillLevel.ADVANCED: (
            f"60–90 second cinematic vertical video for {niche_lower}. "
            "Story arc: problem → insight → solution → result. "
            "Professional color grade. Custom audio or voiceover. "
            "Scroll-stopping thumbnail frame."
        ),
        SkillLevel.EXPERT: (
            f"Documentary-style 60–120 second video for {niche_lower}. "
            "Talking-head + supporting visuals. Data visualization inserts. "
            "Broadcast-quality production. Thought-leadership positioning."
        ),
    }

    # ── Hashtag sets ───────────────────────────────────────────────────────────
    hashtag_sets: Dict[str, List[str]] = {
        "niche": [f"#{niche_lower.replace(' ', '')}", f"#{niche_lower.replace(' ', '')}tips",
                  f"#{niche_lower.replace(' ', '')}community", f"#{niche_lower.replace(' ', '')}life",
                  f"#{niche_lower.replace(' ', '')}content"],
        "broad": ["#contentcreator", "#ugccreator", "#socialmedia", "#growthmindset",
                  "#digitalmarketing", "#onlinebusiness", "#entrepreneurship"],
        "branded": [f"#{niche_lower.replace(' ', '')}creator", "#ugcautomation",
                    "#contentautomation", "#creatoreconomy"],
    }

    return ContentTemplate(
        skill_level=skill_level,
        niche=niche,
        image_prompt=image_prompts[skill_level],
        video_prompt=video_prompts[skill_level],
        caption_frame=caption_frames[skill_level],
        hook_examples=all_hooks[skill_level],
        hashtag_sets=hashtag_sets,
    )


# ── Platform-specific format specs ────────────────────────────────────────────
PLATFORM_SPECS: Dict[str, Dict] = {
    "instagram": {
        "image":     {"width": 1080, "height": 1080, "format": "jpg"},
        "portrait":  {"width": 1080, "height": 1350, "format": "jpg"},
        "reel":      {"width": 1080, "height": 1920, "format": "mp4"},
        "story":     {"width": 1080, "height": 1920, "format": "jpg"},
        "carousel":  {"width": 1080, "height": 1080, "format": "jpg", "max_slides": 10},
        "max_caption_chars": 2200,
        "max_hashtags": 30,
    },
    "facebook": {
        "image":     {"width": 1200, "height": 630, "format": "jpg"},
        "reel":      {"width": 1080, "height": 1920, "format": "mp4"},
        "story":     {"width": 1080, "height": 1920, "format": "jpg"},
        "max_caption_chars": 63206,
        "max_hashtags": 30,
    },
    "tiktok": {
        "video":     {"width": 1080, "height": 1920, "format": "mp4"},
        "max_caption_chars": 2200,
        "max_hashtags": 30,
    },
    "linkedin": {
        "image":     {"width": 1200, "height": 627, "format": "jpg"},
        "video":     {"width": 1920, "height": 1080, "format": "mp4"},  # landscape preferred
        "document":  {"format": "pdf"},
        "max_caption_chars": 3000,
        "max_hashtags": 5,
    },
}
