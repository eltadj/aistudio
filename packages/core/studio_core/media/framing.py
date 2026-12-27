"""A clip put in a frame that is not quite its own (ADR 0024).

Video models do not all make the same frame: a vertical clip is 720x1280 for one, 768x1344 for
another. Almost the same shape fills the frame, a hair of its edges cut; another shape is shown
whole, with bars. FFmpeg decides from the clip it reads, so nobody has to probe it first.
"""

from __future__ import annotations


def framed(width: int, height: int, gap: float, *, flags: str = "lanczos") -> str:
    """The FFmpeg filters. `gap`: how far from the shape of the frame a clip may be to fill it."""
    close = f"lt(abs(a*{height}/{width}-1),{gap:g})"
    zoom = f"if({close},max({width}/iw,{height}/ih),min({width}/iw,{height}/ih))"
    return (
        f"scale=w='2*ceil(iw*{zoom}/2-0.001)':h='2*ceil(ih*{zoom}/2-0.001)':flags={flags},"
        f"crop=w='min(iw,{width})':h='min(ih,{height})',"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    )
