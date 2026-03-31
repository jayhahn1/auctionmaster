"""
supplement_watcher.py
=====================
?낆같怨듦퀬 API 蹂듦뎄 媛먯? ??supplement_enrich.py ?먮룞 ?ㅽ뻾.

?숈옉:
  1. 1?쒓컙留덈떎 ?낆같怨듦퀬 API ?ъ뒪泥댄겕
  2. 蹂듦뎄 ?뺤씤 ??supplement_enrich.py ?ㅽ뻾 (work_type 蹂댁셿 + ?ы븰??
  3. ?꾨즺 ??醫낅즺

?ㅽ뻾:
    nohup python3 supplement_watcher.py > /dev/null 2>&1 &
"""

import logging
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT    = Path(__file__).resolve().parents[1]
LOG_FILE       = REPO_ROOT / "supplement_watcher.log"
KST            = timezone(timedelta(hours=9))
CHECK_INTERVAL = 3600    # 1?쒓컙
API_TIMEOUT    = 15

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("supp_watcher")


def _api_alive() -> bool:
    """?낆같怨듦퀬 API (inqryDiv=1) ?ъ뒪泥댄겕."""
    sys.path.insert(0, str(REPO_ROOT))
    try:
        from auctionmaster.config import BID_NOTICE_BASE_URL, OP_BID_CNSTWK, require_api_key
        import requests
        url    = f"{BID_NOTICE_BASE_URL}/{OP_BID_CNSTWK}"
        params = {
            "ServiceKey":  require_api_key(),
            "type":        "json",
            "inqryDiv":    "1",
            "inqryBgnDt":  "202301010000",
            "inqryEndDt":  "202301072359",
            "numOfRows":   "1",
            "pageNo":      "1",
        }
        resp  = requests.get(url, params=params, timeout=API_TIMEOUT)
        resp.raise_for_status()
        body  = resp.json().get("response", {}).get("body", {})
        total = int(body.get("totalCount", 0) or 0)
        logger.info("?ъ뒪泥댄겕 totalCount=%d", total)
        return total > 0
    except Exception as e:
        logger.warning("?ъ뒪泥댄겕 ?ㅽ뙣: %s", e)
        return False


def main():
    logger.info("=" * 60)
    logger.info("supplement_watcher ?쒖옉  (%s)",
                datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("?낆같怨듦퀬 API 蹂듦뎄 ?湲?以??? (留?%d遺꾨쭏???뺤씤)", CHECK_INTERVAL // 60)
    logger.info("=" * 60)

    attempt = 0
    while True:
        attempt += 1
        logger.info("?? [?쒕룄 %d] %s ??",
                    attempt, datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))

        if _api_alive():
            logger.info("Bid notice API is back; starting supplement_enrich")
            result = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts" / "supplement_enrich.py")],
                cwd=str(REPO_ROOT),
            )
            if result.returncode == 0:
                logger.info("??supplement_enrich ?꾨즺. watcher 醫낅즺.")
            else:
                logger.error("??supplement_enrich ?ㅽ뙣 (rc=%d).", result.returncode)
            break
        else:
            next_t = (datetime.now(KST) + timedelta(seconds=CHECK_INTERVAL)
                     ).strftime("%H:%M KST")
            logger.info("??API ?꾩쭅 蹂듦뎄 ???? ?ㅼ쓬 ?쒕룄: %s", next_t)
            time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()



