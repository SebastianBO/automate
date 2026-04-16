#!/usr/bin/env python3
"""
UGC Routine Generator + Social Media Automation — CLI

Commands:
  generate    Build a weekly content routine and generate Fal.AI assets
  post        Post all due content to social platforms
  schedule    Start the background scheduler (runs continuously)
  engage      Trigger a one-off engagement loop (reply to comments & DMs)
  queue       Show queue status
  platforms   List configured platforms
  skills      List available skill levels

Examples:
  python main.py generate --niche "fitness" --skill intermediate --platforms instagram tiktok
  python main.py generate --niche "finance" --skill expert --no-assets
  python main.py post
  python main.py schedule --niche "fitness" --skill intermediate
  python main.py engage --platform instagram --post-id 12345678
  python main.py queue --status pending
  python main.py platforms
  python main.py skills
"""
from __future__ import annotations

import asyncio
import logging
import sys
from typing import List, Optional

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import print as rprint

from config.settings import settings
from ugc.skill_levels import SkillLevel, SKILL_LEVELS
from automation.pipeline import AutomationPipeline
from automation.scheduler import ContentScheduler

console = Console()


def _setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )


def _make_pipeline(
    niche: str,
    skill: str,
    platforms: Optional[tuple],
    dry_run: bool = False,
) -> AutomationPipeline:
    try:
        skill_level = SkillLevel(skill.lower())
    except ValueError:
        console.print(f"[red]Unknown skill level: {skill}. Use: beginner, intermediate, advanced, expert[/red]")
        sys.exit(1)

    plat_list = list(platforms) if platforms else None

    return AutomationPipeline(
        niche=niche,
        skill_level=skill_level,
        platforms=plat_list,
        dry_run=dry_run,
    )


# ── CLI group ─────────────────────────────────────────────────────────────────

@click.group()
@click.option("--log-level", default="INFO", help="Logging level (DEBUG/INFO/WARNING/ERROR)")
def cli(log_level: str) -> None:
    """UGC Routine Generator + Social Media Automation"""
    _setup_logging(log_level)


# ── generate ──────────────────────────────────────────────────────────────────

@cli.command()
@click.option("--niche",     required=True, help="Content niche (e.g. 'fitness', 'personal finance')")
@click.option("--skill",     default="intermediate", show_default=True,
              type=click.Choice(["beginner", "intermediate", "advanced", "expert"], case_sensitive=False),
              help="Skill level")
@click.option("--platforms", multiple=True, default=None,
              type=click.Choice(["instagram", "facebook", "tiktok", "linkedin"], case_sensitive=False),
              help="Target platforms (defaults to all configured)")
@click.option("--no-assets", is_flag=True, default=False,
              help="Skip Fal.AI asset generation (build calendar only)")
@click.option("--dry-run",   is_flag=True, default=False, help="Simulate without API calls")
def generate(niche: str, skill: str, platforms: tuple, no_assets: bool, dry_run: bool) -> None:
    """Generate a weekly UGC content routine using Fal.AI."""
    pipeline = _make_pipeline(niche, skill, platforms, dry_run=dry_run)

    console.print(Panel(
        f"[bold cyan]Generating routine[/bold cyan]\n"
        f"Niche: [green]{niche}[/green]  |  Skill: [green]{skill}[/green]  |  "
        f"Platforms: [green]{', '.join(pipeline.platforms) or 'none configured'}[/green]\n"
        f"Asset generation: [green]{'OFF (calendar only)' if no_assets else 'ON (Fal.AI)'}[/green]",
        title="UGC Routine Generator",
    ))

    if not pipeline.platforms:
        console.print("[yellow]No platforms configured. Add credentials to your .env file.[/yellow]")
        console.print("Run [bold]python main.py platforms[/bold] to see what's needed.")
        sys.exit(0)

    routine = asyncio.run(pipeline.run_full_week(generate_assets=not no_assets, auto_post=False))

    stats = pipeline.queue_stats()
    console.print(f"\n[bold green]Done![/bold green] Queue stats: {stats}")


# ── post ──────────────────────────────────────────────────────────────────────

@cli.command()
@click.option("--niche",    required=True, help="Content niche")
@click.option("--skill",    default="intermediate", show_default=True,
              type=click.Choice(["beginner", "intermediate", "advanced", "expert"], case_sensitive=False))
@click.option("--platforms", multiple=True, default=None,
              type=click.Choice(["instagram", "facebook", "tiktok", "linkedin"], case_sensitive=False))
@click.option("--dry-run",  is_flag=True, default=False)
def post(niche: str, skill: str, platforms: tuple, dry_run: bool) -> None:
    """Post all due content slots to social platforms."""
    pipeline = _make_pipeline(niche, skill, platforms, dry_run=dry_run)

    console.print("[bold]Posting due content slots …[/bold]")
    results = asyncio.run(pipeline.post_due_slots())

    if results:
        table = Table(title="Posted Content", show_header=True)
        table.add_column("Platform", style="cyan")
        table.add_column("Post ID", style="green")
        table.add_column("URL")
        for r in results:
            table.add_row(r.platform, r.post_id, r.url or "—")
        console.print(table)
    else:
        console.print("[yellow]No due slots found — check your queue and schedule.[/yellow]")


# ── schedule ──────────────────────────────────────────────────────────────────

@cli.command()
@click.option("--niche",    required=True, help="Content niche")
@click.option("--skill",    default="intermediate", show_default=True,
              type=click.Choice(["beginner", "intermediate", "advanced", "expert"], case_sensitive=False))
@click.option("--platforms", multiple=True, default=None,
              type=click.Choice(["instagram", "facebook", "tiktok", "linkedin"], case_sensitive=False))
@click.option("--timezone", default="America/New_York", show_default=True)
@click.option("--dry-run",  is_flag=True, default=False)
def schedule(niche: str, skill: str, platforms: tuple, timezone: str, dry_run: bool) -> None:
    """Start the background scheduler (runs continuously, Ctrl+C to stop)."""
    pipeline = _make_pipeline(niche, skill, platforms, dry_run=dry_run)
    sched = ContentScheduler(pipeline, timezone=timezone)

    console.print(Panel(
        f"[bold cyan]Scheduler starting[/bold cyan]\n"
        f"Niche: [green]{niche}[/green]  |  Skill: [green]{skill}[/green]  |  "
        f"Timezone: [green]{timezone}[/green]\n"
        f"Press [bold]Ctrl+C[/bold] to stop.",
        title="Content Scheduler",
    ))
    console.print("\nScheduled jobs:")
    sched.list_jobs()
    console.print("")

    asyncio.run(sched.block())


# ── engage ────────────────────────────────────────────────────────────────────

@cli.command()
@click.option("--niche",     required=True)
@click.option("--skill",     default="intermediate",
              type=click.Choice(["beginner", "intermediate", "advanced", "expert"], case_sensitive=False))
@click.option("--platform",  required=True,
              type=click.Choice(["instagram", "facebook", "tiktok", "linkedin"], case_sensitive=False))
@click.option("--post-id",   required=True, help="Post/media ID to engage on")
@click.option("--comment-reply", default="Thanks so much! 🙏 Glad this helped!", show_default=True)
@click.option("--dry-run",   is_flag=True, default=False)
def engage(niche: str, skill: str, platform: str, post_id: str, comment_reply: str, dry_run: bool) -> None:
    """Auto-reply to comments and DMs for a specific post."""
    pipeline = _make_pipeline(niche, skill, (platform,), dry_run=dry_run)

    console.print(f"[bold]Running engagement on {platform} post {post_id} …[/bold]")
    counts = asyncio.run(pipeline.run_engagement(
        post_id, platform, comment_reply=comment_reply
    ))
    console.print(f"[green]Done![/green] Replied to {counts['comments']} comments, {counts['dms']} DMs")


# ── queue ─────────────────────────────────────────────────────────────────────

@cli.command(name="queue")
@click.option("--status", default=None,
              type=click.Choice(["pending", "generated", "posted", "failed"]))
@click.option("--platform", default=None,
              type=click.Choice(["instagram", "facebook", "tiktok", "linkedin"]))
def queue_cmd(status: Optional[str], platform: Optional[str]) -> None:
    """Show content queue status."""
    from automation.content_queue import ContentQueue
    q = ContentQueue()

    # Stats
    stats = q.stats()
    stats_table = Table(title="Queue Stats", show_header=True)
    stats_table.add_column("Status", style="cyan")
    stats_table.add_column("Count", style="green", justify="right")
    for s, c in sorted(stats.items()):
        stats_table.add_row(s, str(c))
    console.print(stats_table)

    # Slot list
    rows = q.get_all(status=status, platform=platform, limit=50)
    if rows:
        table = Table(title=f"Slots (status={status or 'all'}, platform={platform or 'all'})", show_header=True)
        table.add_column("Slot ID", no_wrap=True, max_width=30)
        table.add_column("Platform", style="cyan")
        table.add_column("Type")
        table.add_column("Scheduled")
        table.add_column("Status")
        for r in rows:
            color = {"pending": "yellow", "generated": "blue", "posted": "green", "failed": "red"}.get(r["status"], "white")
            table.add_row(
                r["slot_id"][-28:],
                r["platform"],
                r["content_type"],
                r["scheduled_at"][:16],
                f"[{color}]{r['status']}[/{color}]",
            )
        console.print(table)


# ── platforms ─────────────────────────────────────────────────────────────────

@cli.command()
def platforms() -> None:
    """Show which platforms are configured (have valid credentials)."""
    table = Table(title="Platform Configuration", show_header=True)
    table.add_column("Platform", style="cyan")
    table.add_column("Status")
    table.add_column("Required .env variables")

    required = {
        "instagram": "META_ACCESS_TOKEN, INSTAGRAM_ACCOUNT_ID",
        "facebook":  "FACEBOOK_PAGE_ACCESS_TOKEN, FACEBOOK_PAGE_ID",
        "tiktok":    "TIKTOK_ACCESS_TOKEN, TIKTOK_OPEN_ID",
        "linkedin":  "LINKEDIN_ACCESS_TOKEN, LINKEDIN_PERSON_URN",
    }
    for platform, vars_ in required.items():
        ok = settings.validate_platform(platform)
        status = "[green]✓ Configured[/green]" if ok else "[red]✗ Missing credentials[/red]"
        table.add_row(platform.title(), status, vars_)
    console.print(table)
    console.print("\nAlso required: [bold]FAL_KEY[/bold] for Fal.AI content generation")


# ── skills ────────────────────────────────────────────────────────────────────

@cli.command()
def skills() -> None:
    """Show all UGC skill levels and their content strategies."""
    for level, profile in SKILL_LEVELS.items():
        panel = Panel(
            f"[italic]{profile.description}[/italic]\n\n"
            f"[bold]Tone:[/bold] {profile.tone}\n"
            f"[bold]Formats:[/bold] {', '.join(profile.content_formats)}\n"
            f"[bold]Posts/week:[/bold] {profile.posts_per_week}\n"
            f"[bold]Hashtags:[/bold] {profile.hashtag_count} ({profile.hashtag_strategy})\n"
            f"[bold]Caption:[/bold] {profile.caption_length}\n"
            f"[bold]CTA style:[/bold] {profile.cta_style}\n"
            f"[bold]Stories:[/bold] {profile.story_frequency}\n"
            f"[bold]Tactics:[/bold]\n" + "\n".join(f"  • {t}" for t in profile.engagement_tactics),
            title=f"[bold cyan]{profile.label}[/bold cyan] ({level.value})",
        )
        console.print(panel)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    cli()
