"""
base_amount_watcher.py
======================
?낆같怨듦퀬 API 蹂듦뎄瑜?湲곕떎?몃떎媛 enrich_base_amount.py瑜??먮룞 ?ㅽ뻾?⑸땲??
?꾨즺 ??紐⑤뜽 ?먮룞 ?ы븰?듦퉴吏 吏꾪뻾?⑸땲??

?ㅽ뻾:
    nohup python3 base_amount_watcher.py &
"""

import sys, time, subprocess, logging
from pathlib import Path
from datetime import datetime

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

LOG_FILE = str(REPO_ROOT / "base_amount_watcher.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE),
    ],
)
logger = logging.getLogger(__name__)

CHECK_INTERVAL = 1800   # API ?곹깭 ?뺤씤 二쇨린(珥?: 30遺?
TEST_NOTICE_NO = "20230125097"  # 議댁옱?섎뒗 怨듦퀬踰덊샇濡?API ?뚯뒪??


def is_api_alive() -> bool:
    """?낆같怨듦퀬 API媛 ?뺤긽 ?묐떟?섎뒗吏 ?뺤씤."""
    try:
        from auctionmaster.api_client import fetch_bid_notice_by_no
        items = fetch_bid_notice_by_no(TEST_NOTICE_NO, max_retries=1)
        return bool(items)
    except Exception as e:
        logger.debug("API 泥댄겕 ?ㅻ쪟: %s", e)
        return False


def main():
    logger.info("=" * 60)
    logger.info("base_amount_watcher ?쒖옉")
    logger.info("Target backlog: records with est_price but missing base_amount")
    logger.info("API health check interval: %d minutes", CHECK_INTERVAL // 60)
    logger.info("=" * 60)

    while True:
        logger.info("API ?곹깭 ?뺤씤 以?..")
        if is_api_alive():
            logger.info("??API ?뺤긽 ?묐떟! enrich_base_amount.py ?쒖옉...")
            break
        else:
            next_check = datetime.now().strftime("%H:%M")
            logger.info("??API ?꾩쭅 留됲옒 ??%d遺????ы솗??(?꾩옱 %s)",
                        CHECK_INTERVAL // 60, next_check)
            time.sleep(CHECK_INTERVAL)

    # API 蹂듦뎄????enrich_base_amount ?ㅽ뻾
    logger.info("enrich_base_amount.py ?ㅽ뻾 ?쒖옉...")
    try:
        from scripts.enrich_base_amount import run
        result = run()
        logger.info("=" * 60)
        logger.info("?꾩껜 ?꾨즺!")
        logger.info("  湲곗큹湲덉븸 ?섏쭛: %d嫄??깃났 / %d嫄?鍮덉쓳??/ %d嫄??ㅽ뙣",
                    result["success"], result["empty"], result["fail"])
        logger.info("  retrain step also completed")
        logger.info("=" * 60)
    except Exception as e:
        logger.exception("enrich_base_amount ?ㅻ쪟: %s", e)


if __name__ == "__main__":
    main()



