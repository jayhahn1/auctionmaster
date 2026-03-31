"""
post_build.py
=============
鍮뚮뱶(PID) ?꾨즺 ?湲????숈뒿(train) ??異붿쿇 ?뚯뒪??recommend) ?먮룞 ?ㅽ뻾.

?ㅽ뻾:
    nohup python3 post_build.py <BUILD_PID> > /dev/null 2>&1 &
"""

import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ??? ?ㅼ젙 ?????????????????????????????????????????????????????????????????????
KST         = timezone(timedelta(hours=9))
REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_FILE    = REPO_ROOT / "post_build.log"

TRAIN_CMD = [
    sys.executable, str(REPO_ROOT / "main.py"), "train",
    "--filter-region",    "寃쎄린",
    "--filter-work-type", "議곌꼍?쒖꽕臾쇱꽕移섍났?ъ뾽",
]

RECOMMEND_CMD = [
    sys.executable, str(REPO_ROOT / "main.py"), "recommend",
    "--notice-json", str(REPO_ROOT / "sample_notice.json"),
]

STATS_CMD = [
    sys.executable, str(REPO_ROOT / "main.py"), "stats",
]

# ??? 濡쒓퉭 ?????????????????????????????????????????????????????????????????????
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("post_build")


def _now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")


def _pid_alive(pid: int) -> bool:
    """PID 媛 ?댁븘?덉쑝硫?True."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # 沅뚰븳 ?놁쑝硫??댁븘?덈떎????


def wait_for_pid(pid: int, poll_secs: int = 30):
    """PID 媛 醫낅즺???뚭퉴吏 poll_secs 珥?媛꾧꺽?쇰줈 ?湲?"""
    logger.info("鍮뚮뱶 PID %d ?꾨즺 ?湲?以??? (留?%d珥??대쭅)", pid, poll_secs)
    elapsed = 0
    while _pid_alive(pid):
        time.sleep(poll_secs)
        elapsed += poll_secs
        logger.info("  ??鍮뚮뱶 吏꾪뻾 以? (寃쎄낵: %d遺?", elapsed // 60)
    logger.info("?? PID %d 醫낅즺 ?뺤씤 (%s)", pid, _now_kst())


def run_cmd(cmd: list, label: str) -> int:
    """紐낅졊???ㅽ뻾?섍퀬 stdout/stderr 瑜?濡쒓렇???ㅽ듃由щ컢."""
    logger.info("=" * 60)
    logger.info("??%s ?쒖옉: %s", label, " ".join(cmd))
    logger.info("=" * 60)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        cwd=str(REPO_ROOT),
    )
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        # ?뚯씪 ?몃뱾?щ뒗 basicConfig ?먯꽌 ?깅줉?먯쑝誘濡?logger.info ??媛?ν븯吏留?
        # ?대? 媛쒗뻾 ?ы븿?대씪 strip ?댁꽌 INFO 濡쒓렇???ｌ쓬
        stripped = line.rstrip()
        if stripped:
            logger.info("%s", stripped)
    proc.wait()

    if proc.returncode == 0:
        logger.info("?? %s ?뺤긽 ?꾨즺 (returncode=0)", label)
    else:
        logger.error("?? %s 鍮꾩젙??醫낅즺 (returncode=%d)", label, proc.returncode)

    return proc.returncode


def check_db_summary():
    """?숈뒿 ??DB ?꾪솴??濡쒓렇???④퉩?덈떎."""
    try:
        import sqlite3
        db_path = REPO_ROOT / "g2b_data.db"
        conn = sqlite3.connect(str(db_path))
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM tenders")
        n_tenders = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM reserve_prices")
        n_rp = c.fetchone()[0]
        c.execute("SELECT MIN(open_datetime), MAX(open_datetime) FROM tenders")
        row = c.fetchone()
        conn.close()
        logger.info("??? DB ?꾪솴 ?????????????????????????????")
        logger.info("  tenders       : %d", n_tenders)
        logger.info("  reserve_prices: %d", n_rp)
        logger.info("  ?좎쭨踰붿쐞     : %s ~ %s", row[0], row[1])
        logger.info("?????????????????????????????????????????")
    except Exception as e:
        logger.warning("DB ?꾪솴 議고쉶 ?ㅽ뙣: %s", e)


def main():
    if len(sys.argv) < 2:
        logger.error("?ъ슜踰? python3 post_build.py <BUILD_PID>")
        sys.exit(1)

    try:
        build_pid = int(sys.argv[1])
    except ValueError:
        logger.error("PID ???뺤닔?ъ빞 ?⑸땲?? %s", sys.argv[1])
        sys.exit(1)

    logger.info("=" * 60)
    logger.info("Post-Build ?먮룞???쒖옉  (%s)", _now_kst())
    logger.info("  紐⑤땲?곕쭅 PID : %d", build_pid)
    logger.info("  ?꾨줈?앺듃 寃쎈줈: %s", REPO_ROOT)
    logger.info("=" * 60)

    # ?? STEP 1: 鍮뚮뱶 ?꾨즺 ?湲???????????????????????????????
    if _pid_alive(build_pid):
        wait_for_pid(build_pid, poll_secs=60)
    else:
        logger.info("PID %d ?대? 醫낅즺????利됱떆 ?ㅼ쓬 ?④퀎 吏꾪뻾", build_pid)

    # ?좎떆 ?湲?(DB flush 蹂댁옣)
    time.sleep(5)
    check_db_summary()

    # ?? STEP 2: ?숈뒿 ????????????????????????????????????????
    rc_train = run_cmd(TRAIN_CMD, "?숈뒿(train)")
    if rc_train != 0:
        logger.error("?숈뒿 ?ㅽ뙣. ?꾨줈?몄뒪 醫낅즺.")
        sys.exit(rc_train)

    # ?? STEP 3: ?듦퀎 ????????????????????????????????????????
    run_cmd(STATS_CMD, "?듦퀎(stats)")

    # ?? STEP 4: 異붿쿇 ?뚯뒪???????????????????????????????????
    rc_rec = run_cmd(RECOMMEND_CMD, "異붿쿇(recommend)")

    # ?? ?꾨즺 蹂닿퀬 ????????????????????????????????????????????
    logger.info("=" * 60)
    if rc_train == 0 and rc_rec == 0:
        logger.info("?럦  ?꾩껜 ?뚯씠?꾨씪???꾨즺!  (%s)", _now_kst())
        logger.info("    ?숈뒿 紐⑤뜽  : %s", REPO_ROOT / "g2b_model.pkl")
        logger.info("    濡쒓렇       : %s", LOG_FILE)
    else:
        logger.error("?좑툘   ?쇰? ?④퀎 ?ㅽ뙣. 濡쒓렇 ?뺤씤: %s", LOG_FILE)
    logger.info("=" * 60)


if __name__ == "__main__":
    main()

