"""Reject transport successes that contain only an access challenge."""
from bs4 import BeautifulSoup


def require_content_page(html: str) -> None:
    soup = BeautifulSoup(html, 'html.parser')
    title = soup.title.get_text(' ', strip=True).casefold() if soup.title else ''
    if title in {
        'just a moment...', 'attention required! | cloudflare', 'access denied',
        'robot or human?', 'client challenge', 'crowdsec challenge', 'human verification',
    }:
        raise ValueError(f"Source returned an access challenge instead of content: {title}")
    text = soup.get_text(' ', strip=True).casefold()
    if (soup.select_one('script#anubis_challenge') is not None
            and ("making sure you're not a bot" in title or "anubis" in text)):
        raise ValueError("Source returned an Anubis access challenge instead of content")
    if (title.partition('|')[0].strip() in {'browser verification', 'verify your browser'}
            and ('running browser verification' in text or 'verification status javascript required' in text)):
        raise ValueError("Source returned a browser access challenge instead of content")
    if 'request unsuccessful' in text and 'incapsula incident id' in text:
        raise ValueError("Source returned an Incapsula access challenge instead of content")
