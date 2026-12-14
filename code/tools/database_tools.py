"""Reusable SQLite and Campaign Brief data retrieval layer."""

from __future__ import annotations

import glob
import os
import re
import sqlite3
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from models.schemas import (
    ABTestRow,
    AdLimit,
    AdVariant,
    CampaignBrief,
    CaseScope,
    DeliveryRecord,
    OutcomeReport,
    SecondaryReport,
    VideoSegmentMetric,
)


class DatasetRepository:
    """Thread-safe repository over the challenge SQLite databases and campaign briefs."""

    DB_NAMES = [
        "ads",
        "ad_limits",
        "ab_tests",
        "case_scopes",
        "delivery_report",
        "outcome_reports",
        "secondary_reports",
        "video_segment_metrics",
    ]

    def __init__(self, dataset_dir: Path) -> None:
        self.dataset_dir = Path(dataset_dir)
        self._local = threading.local()
        self._briefs_cache: Optional[Dict[str, CampaignBrief]] = None
        self._ads_cache: Optional[Dict[str, AdVariant]] = None
        self._lock = threading.Lock()

    def _get_conn(self, db_name: str) -> sqlite3.Connection:
        conns: Dict[str, sqlite3.Connection] = getattr(self._local, "conns", None)
        if conns is None:
            conns = {}
            self._local.conns = conns
        if db_name not in conns:
            db_path = self.dataset_dir / f"{db_name}.sqlite"
            if not db_path.exists():
                raise FileNotFoundError(f"Missing SQLite database: {db_path}")
            # Read-only URI mode ensures dataset integrity
            uri = f"file:{db_path.as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conns[db_name] = conn
        return conns[db_name]

    def close_thread_connections(self) -> None:
        conns: Optional[Dict[str, sqlite3.Connection]] = getattr(self._local, "conns", None)
        if conns:
            for conn in conns.values():
                conn.close()
            self._local.conns = {}

    # ------------------------------------------------------------------
    # Campaign Briefs
    # ------------------------------------------------------------------

    def _load_all_briefs(self) -> Dict[str, CampaignBrief]:
        with self._lock:
            if self._briefs_cache is not None:
                return self._briefs_cache
            briefs: Dict[str, CampaignBrief] = {}
            brief_dir = self.dataset_dir / "campaign_briefs"
            for path_str in sorted(glob.glob(str(brief_dir / "*.md"))):
                path = Path(path_str)
                raw = path.read_text(encoding="utf-8")
                m_id = re.search(r"`(campaign_\d+)`", raw)
                if not m_id:
                    continue
                cid = m_id.group(1)
                title_m = re.search(r"^#\s+(.+)$", raw, re.MULTILINE)
                title = title_m.group(1).strip() if title_m else path.stem

                def _section(header: str) -> str:
                    pat = rf"##\s+{re.escape(header)}\s*\n(.*?)(?=\n##\s+|\Z)"
                    mm = re.search(pat, raw, re.DOTALL | re.IGNORECASE)
                    return mm.group(1).strip() if mm else ""

                about = _section("What the campaign is about")
                success_sec = _section("Success criteria")
                budget_sec = _section("Budget")

                pm_m = re.search(r"\*\*Primary metric\*\*\s*(.+)", success_sec)
                qo_m = re.search(r"\*\*Qualifying outcome\*\*\s*(.+)", success_sec)
                tb_m = re.search(r"\*\*Total budget\*\*\s*USD\s*([\d,.]+)", budget_sec)
                ta_m = re.search(r"\*\*Testing allowance\*\*\s*Up to USD\s*([\d,.]+)", budget_sec)
                dd_m = re.search(r"\*\*Decision deadline\*\*\s*(.+)", budget_sec)

                briefs[cid] = CampaignBrief(
                    campaign_id=cid,
                    title=title,
                    filename=path.name,
                    about=about,
                    primary_metric_desc=pm_m.group(1).strip() if pm_m else "",
                    qualifying_outcome_desc=qo_m.group(1).strip() if qo_m else "",
                    total_budget_usd=float(tb_m.group(1).replace(",", "")) if tb_m else None,
                    testing_allowance_usd=float(ta_m.group(1).replace(",", "")) if ta_m else None,
                    decision_deadline_note=dd_m.group(1).strip() if dd_m else "",
                    raw_markdown=raw,
                )
            self._briefs_cache = briefs
            return briefs

    def get_campaign_brief(self, campaign_id: str) -> Optional[CampaignBrief]:
        return self._load_all_briefs().get(campaign_id)

    # ------------------------------------------------------------------
    # Ads Catalog
    # ------------------------------------------------------------------

    def _load_all_ads(self) -> Dict[str, AdVariant]:
        with self._lock:
            if self._ads_cache is not None:
                return self._ads_cache
            conn = self._get_conn("ads")
            rows = conn.execute("SELECT * FROM ads").fetchall()
            out: Dict[str, AdVariant] = {}
            for r in rows:
                mp = r["media_path"] or ""
                files = [line.strip() for line in mp.splitlines() if line.strip()]
                out[r["ad_id"]] = AdVariant(
                    ad_id=r["ad_id"],
                    campaign_id=r["campaign_id"],
                    ad_copy=r["ad_copy"],
                    cta=r["cta"],
                    media_path=mp,
                    media_files=files,
                    ad_source=r["ad_source"],
                    brand=r["brand"],
                )
            self._ads_cache = out
            return out

    def get_ad_catalog(self, campaign_id: Optional[str] = None, ad_id: Optional[str] = None) -> List[AdVariant]:
        ads = self._load_all_ads()
        if ad_id is not None:
            item = ads.get(ad_id)
            if item is None:
                return []
            if campaign_id is not None and item.campaign_id != campaign_id:
                return []
            return [item]
        if campaign_id is not None:
            return [a for a in ads.values() if a.campaign_id == campaign_id]
        return list(ads.values())

    def get_ad(self, ad_id: str) -> Optional[AdVariant]:
        return self._load_all_ads().get(ad_id)

    # ------------------------------------------------------------------
    # Case Scopes
    # ------------------------------------------------------------------

    def get_case_scopes(self, case_id: str) -> List[CaseScope]:
        conn = self._get_conn("case_scopes")
        rows = conn.execute("SELECT * FROM case_scopes WHERE case_id = ?", (case_id,)).fetchall()
        return [CaseScope(**dict(r)) for r in rows]

    def get_scope_by_id(self, scope_id: str) -> Optional[CaseScope]:
        conn = self._get_conn("case_scopes")
        row = conn.execute("SELECT * FROM case_scopes WHERE scope_id = ?", (scope_id,)).fetchone()
        return CaseScope(**dict(row)) if row else None

    # ------------------------------------------------------------------
    # Delivery Performance
    # ------------------------------------------------------------------

    def get_delivery_performance(
        self,
        scope_ids: List[str],
        as_of: Optional[str] = None,
    ) -> List[DeliveryRecord]:
        if not scope_ids:
            return []
        conn = self._get_conn("delivery_report")
        ph = ",".join("?" * len(scope_ids))
        sql = f"SELECT * FROM delivery_report WHERE scope_id IN ({ph})"
        params: List[str] = list(scope_ids)
        if as_of is not None:
            sql += " AND delivery_date <= ?"
            params.append(as_of)
        sql += " ORDER BY delivery_date ASC, delivery_id ASC"
        rows = conn.execute(sql, params).fetchall()
        return [DeliveryRecord(**dict(r)) for r in rows]

    def get_delivery_by_id(self, delivery_id: str) -> Optional[DeliveryRecord]:
        conn = self._get_conn("delivery_report")
        row = conn.execute("SELECT * FROM delivery_report WHERE delivery_id = ?", (delivery_id,)).fetchone()
        return DeliveryRecord(**dict(row)) if row else None

    # ------------------------------------------------------------------
    # Outcome Reports & Secondary Metrics
    # ------------------------------------------------------------------

    def get_outcome_reports(
        self,
        delivery_ids: List[str],
        as_of: Optional[str] = None,
    ) -> List[OutcomeReport]:
        if not delivery_ids:
            return []
        conn = self._get_conn("outcome_reports")
        ph = ",".join("?" * len(delivery_ids))
        sql = f"SELECT * FROM outcome_reports WHERE delivery_id IN ({ph})"
        params: List[str] = list(delivery_ids)
        if as_of is not None:
            sql += " AND reported_on <= ?"
            params.append(as_of)
        sql += " ORDER BY reported_on ASC, report_id ASC"
        rows = conn.execute(sql, params).fetchall()
        return [OutcomeReport(**dict(r)) for r in rows]

    def get_secondary_metrics(
        self,
        delivery_ids: List[str],
        as_of: Optional[str] = None,
    ) -> List[SecondaryReport]:
        if not delivery_ids:
            return []
        conn = self._get_conn("secondary_reports")
        ph = ",".join("?" * len(delivery_ids))
        sql = f"SELECT * FROM secondary_reports WHERE delivery_id IN ({ph})"
        params: List[str] = list(delivery_ids)
        if as_of is not None:
            sql += " AND reported_on <= ?"
            params.append(as_of)
        sql += " ORDER BY reported_on ASC, report_id ASC"
        rows = conn.execute(sql, params).fetchall()
        return [SecondaryReport(**dict(r)) for r in rows]

    # ------------------------------------------------------------------
    # Ad Limits (with temporal cutoff & reason parsing)
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_ad_limit_reason(limit: AdLimit) -> AdLimit:
        reason = limit.reason or ""
        low = reason.lower()
        if "indivisible booking" in low or "no partial placement" in low or "full block price" in low:
            limit.is_indivisible_block = True
            m = re.search(r"\$([\d,.]+)\s*total", reason, re.IGNORECASE)
            if m:
                limit.indivisible_block_price = float(m.group(1).replace(",", ""))
            elif limit.max_spend_usd is not None:
                limit.indivisible_block_price = float(limit.max_spend_usd)
        m_contrib = re.search(r"Contribution is \$([\d,.]+)\s*per qualifying", reason, re.IGNORECASE)
        if m_contrib:
            limit.signed_contribution_per_outcome = float(m_contrib.group(1).replace(",", ""))
        return limit

    def get_ad_limits(
        self,
        scope_ids: List[str],
        as_of: Optional[str] = None,
        latest_only: bool = True,
    ) -> List[AdLimit]:
        if not scope_ids:
            return []
        conn = self._get_conn("ad_limits")
        ph = ",".join("?" * len(scope_ids))
        sql = f"SELECT * FROM ad_limits WHERE scope_id IN ({ph})"
        params: List[str] = list(scope_ids)
        if as_of is not None:
            sql += " AND effective_on <= ? AND reported_on <= ?"
            params.extend([as_of, as_of])
        sql += " ORDER BY effective_on ASC, reported_on ASC, limit_id ASC"
        rows = conn.execute(sql, params).fetchall()
        parsed = [self._parse_ad_limit_reason(AdLimit(**dict(r))) for r in rows]
        if not latest_only:
            return parsed
        latest: Dict[Tuple[str, str], AdLimit] = {}
        for lim in parsed:
            latest[(lim.scope_id, lim.ad_id)] = lim
        return list(latest.values())

    # ------------------------------------------------------------------
    # Completed A/B Tests & Video Segment Metrics
    # ------------------------------------------------------------------

    def get_completed_ab_tests(
        self,
        delivery_ids: List[str],
        as_of: Optional[str] = None,
    ) -> Dict[str, List[ABTestRow]]:
        """Retrieve all completed A/B comparisons touching any of delivery_ids by as_of."""
        if not delivery_ids:
            return {}
        conn = self._get_conn("ab_tests")
        ph = ",".join("?" * len(delivery_ids))
        sql = f"SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id IN ({ph})"
        params: List[str] = list(delivery_ids)
        if as_of is not None:
            sql += " AND reported_on <= ?"
            params.append(as_of)
        comp_ids = [r[0] for r in conn.execute(sql, params).fetchall()]
        if not comp_ids:
            return {}
        ph2 = ",".join("?" * len(comp_ids))
        sql2 = f"SELECT * FROM ab_tests WHERE comparison_id IN ({ph2})"
        params2: List[str] = list(comp_ids)
        if as_of is not None:
            sql2 += " AND reported_on <= ?"
            params2.append(as_of)
        sql2 += " ORDER BY comparison_id ASC, arm_id ASC, delivery_id ASC"
        rows = conn.execute(sql2, params2).fetchall()
        grouped: Dict[str, List[ABTestRow]] = {}
        for r in rows:
            row_obj = ABTestRow(**dict(r))
            grouped.setdefault(row_obj.comparison_id, []).append(row_obj)
        return grouped

    def get_video_segment_metrics(
        self,
        delivery_ids: List[str],
        as_of: Optional[str] = None,
    ) -> List[VideoSegmentMetric]:
        if not delivery_ids:
            return []
        conn = self._get_conn("video_segment_metrics")
        ph = ",".join("?" * len(delivery_ids))
        sql = f"SELECT * FROM video_segment_metrics WHERE delivery_id IN ({ph})"
        params: List[str] = list(delivery_ids)
        if as_of is not None:
            sql += " AND reported_on <= ?"
            params.append(as_of)
        sql += " ORDER BY delivery_id ASC, segment_start_ms ASC"
        rows = conn.execute(sql, params).fetchall()
        return [VideoSegmentMetric(**dict(r)) for r in rows]


# Functional tool wrappers matching the recommended tool interface
def get_campaign_brief(repo: DatasetRepository, campaign_id: str) -> Optional[CampaignBrief]:
    return repo.get_campaign_brief(campaign_id)


def get_case_scopes(repo: DatasetRepository, case_id: str) -> List[CaseScope]:
    return repo.get_case_scopes(case_id)


def get_ad_catalog(
    repo: DatasetRepository, campaign_id: Optional[str] = None, ad_id: Optional[str] = None
) -> List[AdVariant]:
    return repo.get_ad_catalog(campaign_id=campaign_id, ad_id=ad_id)


def get_delivery_performance(
    repo: DatasetRepository, scope_ids: List[str], as_of: Optional[str] = None
) -> List[DeliveryRecord]:
    return repo.get_delivery_performance(scope_ids, as_of=as_of)


def get_outcome_reports(
    repo: DatasetRepository, delivery_ids: List[str], as_of: Optional[str] = None
) -> List[OutcomeReport]:
    return repo.get_outcome_reports(delivery_ids, as_of=as_of)


def get_secondary_metrics(
    repo: DatasetRepository, delivery_ids: List[str], as_of: Optional[str] = None
) -> List[SecondaryReport]:
    return repo.get_secondary_metrics(delivery_ids, as_of=as_of)


def get_ad_limits(
    repo: DatasetRepository, scope_ids: List[str], as_of: Optional[str] = None
) -> List[AdLimit]:
    return repo.get_ad_limits(scope_ids, as_of=as_of)


def get_completed_ab_tests(
    repo: DatasetRepository, delivery_ids: List[str], as_of: Optional[str] = None
) -> Dict[str, List[ABTestRow]]:
    return repo.get_completed_ab_tests(delivery_ids, as_of=as_of)


def get_video_segment_metrics(
    repo: DatasetRepository, delivery_ids: List[str], as_of: Optional[str] = None
) -> List[VideoSegmentMetric]:
    return repo.get_video_segment_metrics(delivery_ids, as_of=as_of)
