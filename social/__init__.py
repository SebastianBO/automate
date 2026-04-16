from .instagram import InstagramClient
from .facebook import FacebookClient
from .tiktok import TikTokClient
from .linkedin import LinkedInClient

__all__ = ["InstagramClient", "FacebookClient", "TikTokClient", "LinkedInClient"]


def get_client(platform: str):
    """Factory — return the right client for `platform`."""
    clients = {
        "instagram": InstagramClient,
        "facebook":  FacebookClient,
        "tiktok":    TikTokClient,
        "linkedin":  LinkedInClient,
    }
    cls = clients.get(platform.lower())
    if cls is None:
        raise ValueError(f"Unknown platform: {platform}")
    return cls()
