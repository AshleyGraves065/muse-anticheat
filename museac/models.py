from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

DIFF_NAMES = {0: "Easy", 1: "Hard", 2: "Master", 3: "Hidden", 4: "Extra"}


@dataclass(slots=True, frozen=True)
class Chart:
    uid: str
    name: str
    author: str
    album: str
    levels: tuple[str, ...]

    def available_diffs(self) -> tuple[int, ...]:
        return tuple(i for i, lv in enumerate(self.levels) if lv != "0")

    def level(self, diff: int) -> str:
        return self.levels[diff] if 0 <= diff < len(self.levels) else "?"

    def label(self, diff: int) -> str:
        return f"{DIFF_NAMES.get(diff, diff)} (Lv {self.level(diff)})"


@dataclass(slots=True)
class Play:
    user_id: str
    nickname: str
    uid: str
    difficulty: int
    platform: str
    score: int
    acc: float
    miss: int
    judge: str
    combo: int
    character_uid: int
    elfin_uid: int
    hp: int
    music_uid: str
    bms_version: str
    object_id: str
    created_at: str
    updated_at: str
    # character skill variant used for this run (character_skill_uid);
    # score bands on one chart often separate by skill before anything else
    skill: str = ""

    @property
    def modern(self) -> bool:
        # legacy records (bms_version empty) predate the current scoring
        # schema; music_uid == uid is NOT a reliable separator (88k legacy
        # rows also match it)
        return bool(self.bms_version)

    @property
    def perfect(self) -> bool:
        return self.acc >= 100.0


def parse_play(raw: dict[str, Any], uid: str, difficulty: int, platform: str) -> Play | None:
    p = raw.get("play") or {}
    u = raw.get("user") or {}
    score = p.get("score")
    user_id = u.get("user_id") or p.get("user_id")
    if score is None or user_id is None:
        return None
    return Play(
        user_id=str(user_id),
        nickname=str(u.get("nickname") or ""),
        uid=uid,
        difficulty=difficulty,
        platform=platform,
        score=int(score),
        acc=float(p.get("acc") or 0.0),
        miss=int(p.get("miss") or 0),
        judge=str(p.get("judge") or ""),
        combo=int(p.get("combo") or 0),
        character_uid=int(p.get("character_uid") or 0),
        elfin_uid=int(p.get("elfin_uid") or 0),
        hp=int(p.get("hp") or 0),
        music_uid=str(p.get("music_uid") or ""),
        bms_version=str(p.get("bms_version") or ""),
        object_id=str(p.get("object_id") or ""),
        created_at=str(p.get("created_at") or ""),
        updated_at=str(p.get("updated_at") or ""),
        skill=str(p.get("character_skill_uid") or ""),
    )


SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


@dataclass(slots=True)
class Flag:
    rule: str
    severity: str
    user_id: str
    nickname: str
    uid: str
    difficulty: int
    platform: str
    score: int
    acc: float
    miss: int
    judge: str
    combo: int
    character_uid: int
    elfin_uid: int
    hp: int
    evidence: dict[str, Any] = field(default_factory=dict)

    @property
    def flag_id(self) -> str:
        key = f"{self.uid}|{self.difficulty}|{self.platform}|{self.user_id}|{self.rule}"
        return hashlib.sha1(key.encode()).hexdigest()[:10]

    @property
    def chart_key(self) -> str:
        return f"{self.uid}/{self.difficulty}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "flag_id": self.flag_id,
            "rule": self.rule,
            "severity": self.severity,
            "user_id": self.user_id,
            "nickname": self.nickname,
            "uid": self.uid,
            "difficulty": self.difficulty,
            "platform": self.platform,
            "score": self.score,
            "acc": self.acc,
            "miss": self.miss,
            "judge": self.judge,
            "combo": self.combo,
            "character_uid": self.character_uid,
            "elfin_uid": self.elfin_uid,
            "hp": self.hp,
            "evidence": self.evidence,
        }

    @classmethod
    def from_play(
        cls,
        rule: str,
        severity: str,
        play: Play,
        evidence: dict[str, Any] | None = None,
    ) -> Flag:
        return cls(
            rule=rule,
            severity=severity,
            user_id=play.user_id,
            nickname=play.nickname,
            uid=play.uid,
            difficulty=play.difficulty,
            platform=play.platform,
            score=play.score,
            acc=play.acc,
            miss=play.miss,
            judge=play.judge,
            combo=play.combo,
            character_uid=play.character_uid,
            elfin_uid=play.elfin_uid,
            hp=play.hp,
            evidence=evidence or {},
        )


@dataclass(slots=True)
class Names:
    characters: list[str]
    elfins: list[str]

    @classmethod
    def from_ce(cls, ce: dict[str, Any], lang: str = "English") -> Names:
        c = (ce.get("c") or {}).get(lang) or (ce.get("c") or {}).get("ChineseS") or []
        e = (ce.get("e") or {}).get(lang) or (ce.get("e") or {}).get("ChineseS") or []
        return cls(characters=list(c), elfins=list(e))

    def char(self, uid: int) -> str:
        if 1 <= uid <= len(self.characters):
            return self.characters[uid - 1]
        if 0 <= uid < len(self.characters):
            return self.characters[uid]
        return f"char#{uid}"

    def elfin(self, uid: int) -> str:
        if 1 <= uid <= len(self.elfins):
            return self.elfins[uid - 1]
        if 0 <= uid < len(self.elfins):
            return self.elfins[uid]
        return f"elfin#{uid}"

    def find_char_uid(self, *needles: str) -> int | None:
        """1-based uid of the first character whose name contains any needle."""
        for i, name in enumerate(self.characters):
            low = name.lower()
            if any(n.lower() in low for n in needles):
                return i + 1
        return None
