"""Offline TV show grouping for the desktop library."""
from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
_EPISODE = re.compile(r"(?i)(?:^|[\s._-])s(\d{1,2})[\s._-]*e(\d{1,3})(?:[\s._-]*e(\d{1,3}))?")
_ALT = re.compile(r"(?i)(?:^|[\s._-])(\d{1,2})x(\d{1,3})(?:[\s._-]*x(\d{1,3}))?")
def parse_episode(name: str) -> Optional[Tuple[int, int]]:
    match = _EPISODE.search(Path(name or "").stem) or _ALT.search(Path(name or "").stem)
    return (int(match.group(1)), int(match.group(2))) if match else None
def _correction(item: Dict[str, Any]) -> Dict[str, Any]:
    try:
        value = json.loads(item.get("meta_json") or "{}").get("tvshow")
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError): return {}
def show_title(name: str, correction: Optional[Dict[str, Any]] = None) -> str:
    if correction and correction.get("title"): return str(correction["title"]).strip()
    stem = Path(name or "").stem
    match = _EPISODE.search(stem) or _ALT.search(stem)
    if match: stem = stem[:match.start()]
    stem = re.sub(r"[\._]+", " ", stem)
    stem = re.sub(r"\[[^\]]*\]|\([^)]*(?:1080p|720p|web|bluray|x26)[^)]*\)", " ", stem, flags=re.I)
    stem = re.sub(r"\b(?:1080p|720p|2160p|4k|web[- .]?dl|webrip|bluray|x26[45]|hdtv)\b", " ", stem, flags=re.I)
    return re.sub(r"\s+", " ", stem).strip(" -._") or Path(name or "").stem
def group(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    shows: Dict[str, Dict[str, Any]] = {}
    for item in items:
        if item.get("kind") != "video": continue
        correction = _correction(item); parsed = parse_episode(str(item.get("name") or ""))
        if not parsed and not correction.get("episode"): continue
        season = int(correction.get("season") if correction.get("season") is not None else (parsed[0] if parsed else 0))
        episode = int(correction.get("episode") or (parsed[1] if parsed else 1))
        title = show_title(str(item.get("name") or ""), correction)
        show = shows.setdefault(title.casefold(), {"title": title, "seasons": {}, "next_up": None})
        watched = bool(item.get("watched")) or (bool(item.get("played_at")) and not bool(item.get("play_pos")))
        show["seasons"].setdefault(season, []).append(dict(item, season=season, episode=episode, watched=watched))
    result=[]
    for show in shows.values():
        seasons=[{"season":n,"episodes":sorted(es,key=lambda e:(e["episode"],str(e.get("name") or "").casefold()))} for n,es in sorted(show["seasons"].items())]
        show["seasons"]=seasons
        in_progress=[e for s in seasons for e in s["episodes"] if not e["watched"] and float(e.get("play_pos") or 0)>0]
        unwatched=[e for s in seasons for e in s["episodes"] if not e["watched"]]
        show["next_up"]=min(in_progress or unwatched,key=lambda e:(e["season"],e["episode"])) if (in_progress or unwatched) else None
        result.append(show)
    return sorted(result,key=lambda row:row["title"].casefold())
