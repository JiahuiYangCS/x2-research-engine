"""Frozen US FPV dealer directory benchmark, measured per distinct lead."""
import json
import re
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool

from .overlap import merchant_key

VERSION = "US-FPV-2026-12-21-v1"
QUESTION = "美国 fpv 经销商 收集"
SOURCES = {
    "HDZero": "https://www.hd-zero.com/dealers",
    "Video Aerial Systems": "https://www.videoaerialsystems.com/pages/dealers",
    "FlyFish RC": "https://www.flyfish-rc.com/pages/where-to-buy",
    "DIYFPV US": "https://www.diyfpv.com/fpv-stores/united-states",
    "DIYFPV CA": "https://www.diyfpv.com/fpv-stores/canada",
    "iFlight": "https://www.iflight.com/page/retailers",
    "Graves RC": "https://gravesrc.com/contact-us/",
    "RC-N-Go": "https://www.rc-n-go.com/",
}
# Snapshot of named US listings; not a claim about current stock or authorization.
LISTS = {
    "HDZero": "Defiance RC|Five33|FPV Exchange|GetFPV|NewBeeDrone|Pyrodrone|RaceDayQuads|"
              "Black Market FPV|Ready Made RC|Tiny Whoop|DinDrones|weBLEEDfpv",
    "Video Aerial Systems": "GetFPV|RaceDayQuads|Ready Made RC|Defiance RC|StoneBlue Airlines|"
              "AMain Hobbies|HobbyTown|NewBeeDrone|Heli-Nation|Pyrodrone|Team Legit FPV|Hobby Wireless|"
              "Heli Direct|Drone Racing Parts|Quadrysteria|ProgressiveRC|Nankin Hobby|Excel RC",
    "FlyFish RC": "Pyrodrone|RaceDayQuads|Addictive RC|Defiance RC",
    "DIYFPV US": "Pyrodrone|MyFPVStore|FPV Cycle|Defiance RC|GetFPV|RaceDayQuads|NewBeeDrone|Wrekd|"
              "Fly High FPV|Emax US|ProgressiveRC|Lumenier|Five33|Rotor Riot|Ummagawd|Ready Made RC|"
              "HOBBYWING North America|Addictive RC|Drone Racing Parts|Shendrones|ZoneFPV|Gens ace & Tattu US|"
              "Adorama|B&H Photo|BK Hobbies|HeliDirect|Motion RC|New England RC|RotorLogic|US Drone Supply",
}
CATALOG = {merchant_key(name): name for names in LISTS.values() for name in names.split("|")}
CANADA = {merchant_key(n) for n in ("Rotor Village", "EpicFPV", "Launchpad FPV", "YYC Drones", "Rotorgeeks", "TrueRC")}
EXTRA = {merchant_key(n): n for n in ("Graves RC", "RC-N-Go")}


def scope(question):
    return re.sub(r"\s+", "", question).casefold() == re.sub(r"\s+", "", QUESTION)


class Trial(BaseModel):
    job: UUID
    version: str = Field(min_length=1, max_length=90)
    question: str
    collected_at: str
    names: list[str] = Field(max_length=500)
    budget: dict
    status: str
    is_mock: StrictBool
    gpt: list[str] | None = None
    fact_counts: tuple[int, int, int] | None = None

    def check(self):
        if self.is_mock or not scope(self.question):
            raise ValueError("wrong task")
        return self


def score(names):
    candidates = {merchant_key(n): n for n in names if merchant_key(n)}
    keys = set(candidates)
    hits = keys.intersection(CATALOG)
    foreign = (keys - hits) & CANADA
    extra = keys & EXTRA.keys()
    unresolved = keys - hits - foreign - extra
    sources = {k: [src for src, listings in LISTS.items() if k in {merchant_key(n) for n in listings.split("|")}]
               for k in sorted(hits)}
    n = len(keys)
    return {
        "候选数": n, "美国目录命中": len(hits),
        "有据可查": len(hits | extra),
        "有据占比": len(hits | extra)/n if n else None,
        "额外核实": {EXTRA[k]: ["iFlight", EXTRA[k]] for k in sorted(extra)},
        "命中占比": len(hits)/n if n else None,
        "固定名单覆盖率": len(hits)/len(CATALOG),
        "仅加拿大目录": len(foreign), "目录外待核": len(unresolved),
        "命中": {CATALOG[k]: sources[k] for k in sorted(hits)},
        "未命中": [CATALOG[k] for k in sorted(CATALOG.keys()-hits)],
        "地域待查": [candidates[k] for k in sorted(foreign)],
        "待核": [candidates[k] for k in sorted(unresolved)],
    }


def export(trial):
    trial.check()
    result = dict(standard=VERSION, sources=SOURCES, trial=trial.model_dump(mode="json"), x2=score(trial.names))
    if trial.gpt is not None:
        result["gpt"] = score(trial.gpt)
        x = {merchant_key(n) for n in trial.names}
        g = {merchant_key(n) for n in trial.gpt}
        result["名单重合率"] = len(x & g)/len(g) if g else None
        result["X2独有美国目录命中"] = [CATALOG[k] for k in sorted((x-g) & CATALOG.keys())]
        result["GPT独有美国目录命中"] = [CATALOG[k] for k in sorted((g-x) & CATALOG.keys())]
    return result


def facts(reviews):
    return tuple(sum(u["counted"] == label for u in reviews) for label in ("支持", "反驳", "待核"))


def read_trial(raw):
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get("standard") != VERSION:
        raise ValueError("incompatible standard")
    return Trial.model_validate(obj.get("trial")).check()


def store_trial(root: Path, trial: Trial):
    folder = root / "benchmarks" / VERSION
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError("invalid directory")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{trial.job}.json"
    payload = json.dumps(export(trial), ensure_ascii=False, indent=2)
    with path.open("x", encoding="utf8") as file:
        file.write(payload)
    return path


def trials(root):
    found = []
    for path in (root / "benchmarks" / VERSION).glob("*.json"):
        try:
            if path.resolve().is_relative_to(root.resolve()):
                item = read_trial(path.read_bytes())
                if str(item.job) == path.stem:
                    found.append(item)
        except (OSError, ValueError):
            continue
    return sorted(found, key=lambda t: t.collected_at)

