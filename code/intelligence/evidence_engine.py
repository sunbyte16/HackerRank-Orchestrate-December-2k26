"""Evidence tracking, citation deduplication, and cutoff verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from models.schemas import EvidenceRef


@dataclass
class TrackedCitation:
    source_id: str
    source_type: str
    detail: str
    reported_on: Optional[str] = None
    ad_id: Optional[str] = None
    scope_id: Optional[str] = None


class EvidenceLedger:
    """Maintains verified, cutoff-checked evidence citations for a single request."""

    def __init__(self, case_id: str, as_of: str) -> None:
        self.case_id = case_id
        self.as_of = as_of
        self._items: Dict[str, TrackedCitation] = {}
        self.known_source_ids: Set[str] = {case_id}

    def register_known_id(self, source_id: str) -> None:
        if source_id:
            self.known_source_ids.add(source_id)

    def add(
        self,
        source_id: str,
        source_type: str,
        detail: str,
        reported_on: Optional[str] = None,
        ad_id: Optional[str] = None,
        scope_id: Optional[str] = None,
    ) -> None:
        if not source_id:
            return
        if reported_on and reported_on > self.as_of:
            raise ValueError(
                f"Attempted to cite post-cutoff evidence {source_id} (reported_on={reported_on} > as_of={self.as_of})"
            )
        self.known_source_ids.add(source_id)
        if source_id not in self._items:
            self._items[source_id] = TrackedCitation(
                source_id=source_id,
                source_type=source_type,
                detail=" ".join(detail.split()),
                reported_on=reported_on,
                ad_id=ad_id,
                scope_id=scope_id,
            )

    def to_evidence_refs(self) -> List[EvidenceRef]:
        return [
            EvidenceRef(source_id=item.source_id, detail=item.detail)
            for item in self._items.values()
        ]
