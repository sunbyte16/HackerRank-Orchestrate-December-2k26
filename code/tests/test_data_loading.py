"""Tests for CSV loading, SQLite schemas, campaign briefs, and media path verification."""

from __future__ import annotations

import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from config import get_config
from tools.csv_tools import load_marketing_requests
from tools.database_tools import DatasetRepository


def test_scored_requests_and_briefs_load():
    cfg = get_config()
    reqs = load_marketing_requests(cfg.dataset_dir / "marketing_requests.csv")
    assert len(reqs) == 500
    assert len({r.case_id for r in reqs}) == 500

    repo = DatasetRepository(cfg.dataset_dir)
    cids = {r.campaign_id for r in reqs}
    assert len(cids) == 30
    for cid in cids:
        brief = repo.get_campaign_brief(cid)
        assert brief is not None, f"Missing brief for {cid}"
        assert brief.campaign_id == cid


def test_media_paths_exist():
    cfg = get_config()
    repo = DatasetRepository(cfg.dataset_dir)
    ads = repo.get_ad_catalog()
    assert len(ads) > 0
    for ad in ads:
        for rel in ad.media_files:
            assert (cfg.dataset_dir / rel).exists(), f"Missing media file {rel} for {ad.ad_id}"


def test_temporal_cutoffs_enforced():
    cfg = get_config()
    repo = DatasetRepository(cfg.dataset_dir)
    # case_164 has an operational report on 2026-01-29 and a post-cutoff signed report on 2026-01-30
    outs = repo.get_outcome_reports(["delivery_923"], as_of="2026-01-29")
    assert all(o.reported_on <= "2026-01-29" for o in outs)
    assert all(o.report_id != "outcome-report_1882" for o in outs)
