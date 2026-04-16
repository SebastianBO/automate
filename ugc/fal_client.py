"""
Fal.AI API client wrapper.

Supports:
  - Image generation  (flux, stable-diffusion, etc.)
  - Video generation  (kling, minimax-video, etc.)
  - Async & sync execution

Models are chosen based on the content type requested.
"""
from __future__ import annotations

import asyncio
import os
import time
import logging
from pathlib import Path
from typing import Optional, Union
from dataclasses import dataclass, field

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config.settings import settings

logger = logging.getLogger(__name__)

# ── Fal.AI model IDs ──────────────────────────────────────────────────────────
FAL_MODELS = {
    # Image generation
    "image_standard":  "fal-ai/flux/schnell",          # Fast, great for drafts
    "image_quality":   "fal-ai/flux/dev",              # Higher quality
    "image_pro":       "fal-ai/flux-pro",              # Production quality

    # Video generation
    "video_short":     "fal-ai/kling-video/v1/standard/text-to-video",
    "video_cinematic": "fal-ai/minimax-video/image-to-video",
    "video_fast":      "fal-ai/fast-animatediff/text-to-video",

    # Image upscaling
    "upscale":         "fal-ai/esrgan",

    # Background removal
    "remove_bg":       "fal-ai/birefnet",
}

FAL_API_BASE = "https://queue.fal.run"
FAL_RESULT_BASE = "https://queue.fal.run"


@dataclass
class GeneratedAsset:
    url: str
    local_path: Optional[Path] = None
    content_type: str = "image/jpeg"
    width: Optional[int] = None
    height: Optional[int] = None
    duration_seconds: Optional[float] = None
    model_used: str = ""
    seed: Optional[int] = None
    metadata: dict = field(default_factory=dict)


class FalClientError(Exception):
    pass


class FalClient:
    """
    Thin async wrapper around the Fal.AI queue API.

    Usage:
        client = FalClient()
        asset = await client.generate_image("a golden retriever surfing", quality="standard")
        asset = await client.generate_video("timelapse of a city at night")
    """

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or settings.fal_key
        if not self.api_key:
            raise FalClientError(
                "FAL_KEY is not set. Add it to your .env file."
            )
        self._headers = {
            "Authorization": f"Key {self.api_key}",
            "Content-Type": "application/json",
        }

    # ── Low-level queue helpers ────────────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.TransportError)),
    )
    async def _submit(self, model_id: str, payload: dict) -> str:
        """Submit a job to the Fal queue and return the request_id."""
        url = f"{FAL_API_BASE}/{model_id}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=payload, headers=self._headers)
            resp.raise_for_status()
            data = resp.json()
            request_id = data.get("request_id")
            if not request_id:
                raise FalClientError(f"No request_id in response: {data}")
            logger.debug("Submitted job %s to %s", request_id, model_id)
            return request_id

    async def _poll(self, model_id: str, request_id: str, poll_interval: float = 3.0) -> dict:
        """Poll until the job is complete, then return the result payload."""
        status_url = f"{FAL_RESULT_BASE}/{model_id}/requests/{request_id}/status"
        result_url = f"{FAL_RESULT_BASE}/{model_id}/requests/{request_id}"

        async with httpx.AsyncClient(timeout=60) as client:
            while True:
                resp = await client.get(status_url, headers=self._headers)
                resp.raise_for_status()
                status_data = resp.json()
                status = status_data.get("status", "")

                if status == "COMPLETED":
                    result_resp = await client.get(result_url, headers=self._headers)
                    result_resp.raise_for_status()
                    return result_resp.json()
                elif status in ("FAILED", "CANCELLED"):
                    error = status_data.get("error", "Unknown error")
                    raise FalClientError(f"Job {request_id} failed: {error}")

                logger.debug("Job %s status: %s — waiting %.1fs", request_id, status, poll_interval)
                await asyncio.sleep(poll_interval)

    # ── Public API ────────────────────────────────────────────────────────────

    async def generate_image(
        self,
        prompt: str,
        *,
        quality: str = "standard",       # "standard" | "quality" | "pro"
        negative_prompt: str = "blurry, low quality, watermark, text overlay, ugly",
        width: int = 1080,
        height: int = 1080,
        num_images: int = 1,
        seed: Optional[int] = None,
        output_dir: Optional[Path] = None,
    ) -> list[GeneratedAsset]:
        """Generate one or more images from a text prompt."""
        model_key = f"image_{quality}"
        model_id = FAL_MODELS.get(model_key, FAL_MODELS["image_standard"])

        payload: dict = {
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "image_size": {"width": width, "height": height},
            "num_images": num_images,
            "enable_safety_checker": True,
            "output_format": "jpeg",
        }
        if seed is not None:
            payload["seed"] = seed

        logger.info("Generating %d image(s) with model %s …", num_images, model_id)
        request_id = await self._submit(model_id, payload)
        result = await self._poll(model_id, request_id)

        assets = []
        images = result.get("images", [])
        for img in images:
            asset = GeneratedAsset(
                url=img.get("url", ""),
                content_type="image/jpeg",
                width=img.get("width", width),
                height=img.get("height", height),
                model_used=model_id,
                seed=result.get("seed"),
                metadata={"prompt": prompt},
            )
            if output_dir:
                asset.local_path = await self._download(asset.url, output_dir, ".jpg")
            assets.append(asset)

        return assets

    async def generate_video(
        self,
        prompt: str,
        *,
        duration: int = 5,              # seconds
        width: int = 1080,
        height: int = 1920,             # vertical by default
        fps: int = 24,
        quality: str = "fast",          # "fast" | "short" | "cinematic"
        output_dir: Optional[Path] = None,
    ) -> GeneratedAsset:
        """Generate a short video from a text prompt."""
        model_key = f"video_{quality}"
        model_id = FAL_MODELS.get(model_key, FAL_MODELS["video_fast"])

        payload = {
            "prompt": prompt,
            "duration": duration,
            "aspect_ratio": f"{width}:{height}",
            "cfg_scale": 7.0,
        }

        logger.info("Generating video with model %s …", model_id)
        request_id = await self._submit(model_id, payload)
        result = await self._poll(model_id, request_id, poll_interval=5.0)

        video_data = result.get("video", {})
        asset = GeneratedAsset(
            url=video_data.get("url", ""),
            content_type="video/mp4",
            width=width,
            height=height,
            duration_seconds=duration,
            model_used=model_id,
            metadata={"prompt": prompt},
        )
        if output_dir:
            asset.local_path = await self._download(asset.url, output_dir, ".mp4")

        return asset

    async def generate_carousel_images(
        self,
        prompts: list[str],
        *,
        quality: str = "standard",
        width: int = 1080,
        height: int = 1080,
        output_dir: Optional[Path] = None,
    ) -> list[GeneratedAsset]:
        """Generate multiple images for a carousel post in parallel."""
        tasks = [
            self.generate_image(p, quality=quality, width=width, height=height, output_dir=output_dir)
            for p in prompts
        ]
        results = await asyncio.gather(*tasks)
        # Each call returns a list; flatten (one image per prompt)
        return [batch[0] for batch in results if batch]

    async def upscale_image(
        self,
        image_url: str,
        *,
        scale: int = 2,
        output_dir: Optional[Path] = None,
    ) -> GeneratedAsset:
        """Upscale an existing image URL."""
        model_id = FAL_MODELS["upscale"]
        payload = {"image_url": image_url, "scale": scale}

        request_id = await self._submit(model_id, payload)
        result = await self._poll(model_id, request_id)

        img = result.get("image", {})
        asset = GeneratedAsset(
            url=img.get("url", ""),
            content_type="image/jpeg",
            model_used=model_id,
        )
        if output_dir:
            asset.local_path = await self._download(asset.url, output_dir, ".jpg")

        return asset

    async def remove_background(
        self,
        image_url: str,
        *,
        output_dir: Optional[Path] = None,
    ) -> GeneratedAsset:
        """Remove image background and return PNG with transparency."""
        model_id = FAL_MODELS["remove_bg"]
        payload = {"image_url": image_url}

        request_id = await self._submit(model_id, payload)
        result = await self._poll(model_id, request_id)

        img = result.get("image", {})
        asset = GeneratedAsset(
            url=img.get("url", ""),
            content_type="image/png",
            model_used=model_id,
        )
        if output_dir:
            asset.local_path = await self._download(asset.url, output_dir, ".png")

        return asset

    # ── Download helper ───────────────────────────────────────────────────────

    async def _download(self, url: str, output_dir: Path, ext: str) -> Path:
        """Download a remote asset to local disk."""
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"fal_{int(time.time() * 1000)}{ext}"
        dest = output_dir / filename

        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            dest.write_bytes(resp.content)

        logger.info("Downloaded asset → %s", dest)
        return dest

    # ── Sync convenience wrappers ─────────────────────────────────────────────

    def generate_image_sync(self, prompt: str, **kwargs) -> list[GeneratedAsset]:
        return asyncio.run(self.generate_image(prompt, **kwargs))

    def generate_video_sync(self, prompt: str, **kwargs) -> GeneratedAsset:
        return asyncio.run(self.generate_video(prompt, **kwargs))
