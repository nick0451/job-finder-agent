from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SourceConfig:
    name: str
    source_type: str
    priority: int
    enabled: bool = True
    approval_required: bool = False
    description: str = ""
    adapter: str = ""


@dataclass
class SourceRegistry:
    sources: list[SourceConfig] = field(default_factory=list)

    def register(self, config: SourceConfig) -> None:
        self.sources.append(config)

    def enabled_sources(self) -> list[SourceConfig]:
        return sorted(
            [source for source in self.sources if source.enabled],
            key=lambda item: item.priority,
        )


def build_default_registry() -> SourceRegistry:
    registry = SourceRegistry()
    registry.register(SourceConfig(
        name="greenhouse",
        source_type="ats",
        priority=1,
        enabled=True,
        approval_required=False,
        description="Greenhouse-hosted company job listings",
        adapter="GreenhouseAdapter",
    ))
    registry.register(SourceConfig(
        name="lever",
        source_type="ats",
        priority=2,
        enabled=True,
        approval_required=False,
        description="Lever-hosted company job listings",
        adapter="LeverAdapter",
    ))
    registry.register(SourceConfig(
        name="company_career_page",
        source_type="direct",
        priority=3,
        enabled=True,
        approval_required=False,
        description="Direct company career pages and public ATS pages",
        adapter="CareerPageAdapter",
    ))
    registry.register(SourceConfig(
        name="linkedin",
        source_type="board",
        priority=4,
        enabled=True,
        approval_required=True,
        description="LinkedIn Jobs via JSearch API and logged-out JobSpy; never uses the user's account",
        adapter="JSearchSource, JobSpySource",
    ))
    registry.register(SourceConfig(
        name="indeed",
        source_type="board",
        priority=5,
        enabled=True,
        approval_required=True,
        description="Indeed search listings via JSearch API and JobSpy, supplemental coverage",
        adapter="JSearchSource, JobSpySource",
    ))
    registry.register(SourceConfig(
        name="glassdoor",
        source_type="board",
        priority=5,
        enabled=True,
        approval_required=True,
        description="Glassdoor listings surfaced through JSearch",
        adapter="JSearchSource",
    ))
    registry.register(SourceConfig(
        name="ziprecruiter",
        source_type="board",
        priority=5,
        enabled=True,
        approval_required=True,
        description="ZipRecruiter listings surfaced through JSearch",
        adapter="JSearchSource",
    ))
    registry.register(SourceConfig(
        name="wellfound",
        source_type="niche",
        priority=6,
        enabled=True,
        approval_required=False,
        description="Startup and remote-friendly niche listing sources",
        adapter="WellfoundAdapter",
    ))
    return registry
