"""
main.py
=======
나라장터 입찰가 추천 엔진 CLI 진입점.

사용법:
    python main.py build     --start 20250101 --end 20250131 [--enrich] [--db g2b.db]
                             [--filter-region 경기]
    python main.py train     [--db g2b.db] [--model g2b_model.pkl]
                             [--filter-region 경기] [--filter-work-type 조경시설물설치공사업]
    python main.py recommend --notice-json notice.json [--lower-rate 89.745] [--tick 1]
    python main.py recommend --data '{"base_amount": 100000000, "org_name": "경기도 화성시"}'
    python main.py stats     [--db g2b.db]

환경변수:
    G2B_API_KEY             공공데이터포털 서비스키 (디코딩 원문)
    G2B_DB_PATH             SQLite 파일 경로 (기본: g2b_data.db)
    G2B_MODEL_PATH          모델 파일 경로 (기본: g2b_model.pkl)
    G2B_LOWER_RATE          낙찰하한율 소수 (기본: 0.89745)
    G2B_TICK_UNIT           최소 입찰 단위 원화 (기본: 1)
    G2B_TARGET_INVALID_PROB 허용 무효확률 (기본: 0.01)
    G2B_MC_SAMPLES          Monte Carlo 샘플 수 (기본: 10000)
"""

import argparse
import json
import logging
import sys
from datetime import date, datetime
from pathlib import Path


# ─── 로깅 설정 ────────────────────────────────────────────────────────────────

def _setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


logger = logging.getLogger("g2b")


# ─── 날짜 파싱 헬퍼 ───────────────────────────────────────────────────────────

def _parse_date(s: str) -> date:
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(
        f"날짜 형식 오류: '{s}' (YYYYMMDD 또는 YYYY-MM-DD)"
    )


# ─── 커맨드 핸들러 ────────────────────────────────────────────────────────────

def cmd_build(args: argparse.Namespace) -> int:
    """
    지정 날짜 구간의 공사 입찰 데이터를 수집하여 SQLite에 저장합니다.
    """
    from config import DB_PATH
    from ingest import run_build

    db_path   = args.db or DB_PATH
    start_dt  = _parse_date(args.start)
    end_dt    = _parse_date(args.end)

    if start_dt > end_dt:
        logger.error("시작일이 종료일보다 늦습니다.")
        return 1

    filter_regions = getattr(args, "filter_region", None) or []

    logger.info(
        "build 시작: %s → %s  DB=%s  enrich=%s  filter_regions=%s",
        start_dt, end_dt, db_path, args.enrich,
        filter_regions or "전체",
    )
    run_build(
        start=start_dt,
        end=end_dt,
        enrich_notices=args.enrich,
        chunk_days=getattr(args, "chunk", 7),
        db_path=db_path,
        filter_regions=filter_regions,
    )
    return 0


def cmd_train(args: argparse.Namespace) -> int:
    """
    DB에서 학습 데이터를 불러와 분위수 회귀 모델을 학습합니다.
    """
    from config import DB_PATH, MODEL_PATH
    from train import run_train

    db_path    = args.db    or DB_PATH
    model_path = args.model or MODEL_PATH

    filter_regions    = getattr(args, "filter_region",    None) or []
    filter_work_types = getattr(args, "filter_work_type", None) or []

    logger.info(
        "train 시작: DB=%s  model=%s  filter_regions=%s  filter_work_types=%s",
        db_path, model_path,
        filter_regions    or "전체",
        filter_work_types or "전체",
    )
    result = run_train(
        db_path=db_path,
        model_path=model_path,
        filter_regions=filter_regions,
        filter_work_types=filter_work_types,
    )
    if result is None:
        return 1
    stats = result.get("train_stats", {})
    print("\n" + "─" * 50)
    print(f"  학습 완료: {model_path}")
    if filter_regions:
        print(f"  지역 필터: {', '.join(filter_regions)}")
    if filter_work_types:
        print(f"  공종 필터: {', '.join(filter_work_types)}")
    print(f"  Train={stats.get('n_train',0)}  Test={stats.get('n_test',0)}")
    if "test_mae" in stats:
        print(f"  MAE={stats['test_mae']:.5f}  RMSE={stats['test_rmse']:.5f}")
    if "sim_valid_rate" in stats:
        print(f"  모의 유효율={stats['sim_valid_rate']*100:.1f}%  "
              f"하한미달={stats['sim_inv_below']*100:.2f}%  "
              f"예가초과={stats['sim_inv_above']*100:.2f}%")
    print("─" * 50 + "\n")
    return 0


def cmd_recommend(args: argparse.Namespace) -> int:
    """
    공고 JSON → 추천 입찰가 출력.
    """
    from config import DEFAULT_LOWER_RATE, DEFAULT_TICK_UNIT, MODEL_PATH
    from recommend import recommend_bid

    model_path = args.model or MODEL_PATH

    # 낙찰하한율 처리 (% 또는 소수 모두 허용)
    if args.lower_rate is not None:
        raw_lr = float(args.lower_rate)
        lower_rate = raw_lr / 100.0 if raw_lr > 1.0 else raw_lr
    else:
        lower_rate = DEFAULT_LOWER_RATE

    tick = int(args.tick) if args.tick is not None else DEFAULT_TICK_UNIT

    # 공고 JSON 로드
    if hasattr(args, "notice_json") and args.notice_json:
        p = Path(args.notice_json)
        if not p.exists():
            logger.error("파일을 찾을 수 없습니다: %s", args.notice_json)
            return 1
        with p.open(encoding="utf-8") as f:
            notice = json.load(f)
    elif hasattr(args, "data") and args.data:
        try:
            notice = json.loads(args.data)
        except json.JSONDecodeError as exc:
            logger.error("JSON 파싱 오류: %s", exc)
            return 1
    else:
        logger.error("--notice-json 또는 --data 중 하나를 지정하세요.")
        return 1

    if "base_amount" not in notice:
        logger.error("공고 JSON에 'base_amount' 필드가 필요합니다.")
        return 1

    logger.info(
        "recommend: base_amount=%.0f  org_name=%s  lower_rate=%.5f  tick=%d",
        float(notice.get("base_amount", 0)),
        notice.get("org_name", "?"),
        lower_rate, tick,
    )

    result = recommend_bid(
        notice=notice,
        lower_rate=lower_rate,
        tick=tick,
        model_path=model_path,
    )

    # ── 출력 ──────────────────────────────────────────────────────────────────
    _print_recommendation(result, notice)

    if args.output:
        out_path = Path(args.output)
        # numpy float 직렬화 처리
        serializable = {
            k: (float(v) if hasattr(v, "__float__") else v)
            for k, v in result.items()
            if k != "p_ratio_stats"
        }
        serializable["p_ratio_stats"] = result.get("p_ratio_stats", {})
        with out_path.open("w", encoding="utf-8") as f:
            json.dump(serializable, f, ensure_ascii=False, indent=2)
        logger.info("결과 저장: %s", args.output)

    return 0


def _print_recommendation(result: dict, notice: dict) -> None:
    """추천 결과를 콘솔에 보기 좋게 출력합니다."""
    W = 62
    print()
    print("=" * W)
    print("  나라장터 공사 입찰가 추천 결과")
    print("=" * W)
    print(f"  공고명:          {notice.get('notice_name', '(미입력)')[:35]}")
    print(f"  기관명:          {notice.get('org_name', '(미입력)')[:35]}")
    print(f"  낙찰하한율:      {result['lower_rate'] * 100:.3f} %")
    print("─" * W)
    print(f"  기초금액     :  {result['base_amount']:>20,.0f} 원")
    print(f"  예정가격 추정:  {result['est_price_hat']:>20,.0f} 원")
    print(f"  하한금액 추정:  {result['lower_limit_hat']:>20,.0f} 원")
    print("─" * W)
    print(f"  ★ 추천 투찰가:  {result['bid_recommended']:>20,.0f} 원")
    br = result.get("bid_rate_est")
    print(f"  추천 투찰률  :  {br:>19.4f} %" if br else "  추천 투찰률  :              N/A")
    print("─" * W)
    print(f"  P_ratio 예측 (Q0.2/Q0.5/Q0.8): "
          f"{result['q20']:.5f} / {result['q50']:.5f} / {result['q80']:.5f}")
    print(f"  안전마진 적용값:   {result['safety_margin']:+.6f}")
    stats = result.get("p_ratio_stats", {})
    if stats:
        print(f"  MC 분포 요약 (Q10/Q50/Q90): "
              f"{stats.get('q10',0):.5f} / {stats.get('q50',0):.5f} / "
              f"{stats.get('q90',0):.5f}")
    print("─" * W)
    print(f"  [Monte Carlo 리스크]")
    print(f"  유효 투찰 확률:    {result['mc_p_valid'] * 100:>6.2f} %")
    print(f"  하한 미달 확률:    {result['mc_p_inv_below'] * 100:>6.2f} %  ← 무효(하한미달)")
    print(f"  예가 초과 확률:    {result['mc_p_inv_above'] * 100:>6.2f} %  ← 무효(예가초과)")
    print(f"  최적 델타(ε):     {result['mc_best_delta']:>10,.0f} 원")
    print("=" * W)
    print()


def cmd_stats(args: argparse.Namespace) -> int:
    """DB 수집 현황을 출력합니다."""
    from config import DB_PATH
    from db import db_session, get_db_stats

    db_path = args.db or DB_PATH
    if not Path(db_path).exists():
        logger.error("DB 파일이 없습니다: %s", db_path)
        return 1

    with db_session(db_path) as conn:
        stats = get_db_stats(conn)

    print()
    print("─" * 50)
    print(f"  DB 파일: {db_path}")
    print(f"  총 공고 수:           {stats['total_tenders']:>10,}")
    print(f"  예정가격 보유:        {stats['tenders_with_est_price']:>10,}")
    print(f"  낙찰금액 보유:        {stats['tenders_with_win_bid']:>10,}")
    print(f"  예비가격 레코드:      {stats['total_reserve_prices']:>10,}")
    print(f"  개찰일시 범위: {stats['open_dt_min']} ~ {stats['open_dt_max']}")
    print("─" * 50)
    print()
    return 0


# ─── 인자 파서 ────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="g2b",
        description="나라장터 공사 입찰가 추천 엔진",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
예시:
  # 2025년 데이터 수집 – 경기도만 저장 (API 호출은 전국 범위, 저장만 필터링)
  python main.py build --start 20250101 --end 20251231 --enrich --filter-region 경기

  # 경기도 + 업종코드 4993(조경시설물설치공사업) 집중 학습
  python main.py train --filter-region 경기 --filter-work-type 조경시설물설치공사업

  # 지역/공종 필터 없이 전체 학습
  python main.py train

  # 추천 (JSON 파일)
  python main.py recommend --notice-json sample_notice.json

  # 추천 (인라인 JSON)
  python main.py recommend --data '{"base_amount":350000000,"org_name":"경기도 광주시","work_type":"조경시설물설치공사업"}'

  # DB 현황 확인
  python main.py stats
        """,
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="DEBUG 수준 로그 출력",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # ── build ──────────────────────────────────────────────────────────────────
    p_build = sub.add_parser(
        "build",
        help="공고/개찰 데이터 수집 및 SQLite 저장",
        description="나라장터 OpenAPI로 공사 입찰 데이터를 수집합니다.",
    )
    p_build.add_argument(
        "--start", required=True, metavar="YYYYMMDD",
        help="수집 시작일 (예: 20250101)",
    )
    p_build.add_argument(
        "--end", required=True, metavar="YYYYMMDD",
        help="수집 종료일 (예: 20250131, 포함)",
    )
    p_build.add_argument(
        "--db", default=None, metavar="PATH",
        help="SQLite 파일 경로 (기본: g2b_data.db)",
    )
    p_build.add_argument(
        "--enrich", action="store_true",
        help="입찰공고 API 추가 호출로 지역·공종·하한율 보완 (API 호출 수 증가)",
    )
    p_build.add_argument(
        "--chunk", type=int, default=7, metavar="DAYS",
        help="날짜 청크 크기 (기본: 7일)",
    )
    p_build.add_argument(
        "--filter-region", dest="filter_region", action="append",
        metavar="KW", default=[],
        help="저장할 지역 키워드 (반복 지정 가능). "
             "예: --filter-region 경기  (경기도 전체) "
             "또는 --filter-region 경기 --filter-region 강원. "
             "미지정 시 전체 지역 저장.",
    )
    p_build.set_defaults(func=cmd_build)

    # ── train ──────────────────────────────────────────────────────────────────
    p_train = sub.add_parser(
        "train",
        help="분위수 회귀 모델 학습 및 저장",
    )
    p_train.add_argument("--db",    default=None, help="SQLite 파일 경로")
    p_train.add_argument("--model", default=None, help="모델 저장 경로 (.pkl)")
    p_train.add_argument(
        "--filter-region", dest="filter_region", action="append",
        metavar="KW", default=[],
        help="학습에 사용할 지역 키워드 (반복 지정 가능). "
             "예: --filter-region 경기. "
             "미지정 시 DB 전체 레코드 학습.",
    )
    p_train.add_argument(
        "--filter-work-type", dest="filter_work_type", action="append",
        metavar="KW", default=[],
        help="학습에 사용할 공종명 키워드 (반복 지정 가능). "
             "예: --filter-work-type 조경시설물설치공사업. "
             "업종코드 4993 = 조경시설물설치공사업 (또는 조경식재공사업). "
             "미지정 시 전체 공종 학습. "
             "※ --enrich 옵션으로 수집한 경우에만 work_type 값 존재.",
    )
    p_train.set_defaults(func=cmd_train)

    # ── recommend ──────────────────────────────────────────────────────────────
    p_rec = sub.add_parser(
        "recommend",
        help="공고 JSON → 추천 투찰가 출력",
    )
    group = p_rec.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--notice-json", dest="notice_json", metavar="PATH",
        help="공고 정보 JSON 파일 경로 (예: sample_notice.json)",
    )
    group.add_argument(
        "--data", metavar="JSON",
        help="인라인 공고 정보 JSON 문자열",
    )
    p_rec.add_argument("--model",      default=None, help="모델 파일 경로 (.pkl)")
    p_rec.add_argument(
        "--lower-rate", dest="lower_rate", default=None,
        help="낙찰하한율 (소수 또는 %%, 기본 0.89745 / 89.745)",
    )
    p_rec.add_argument(
        "--tick", default=None, type=int,
        help="최소 입찰 단위 원화 (기본: 1)",
    )
    p_rec.add_argument(
        "--output", default=None, metavar="PATH",
        help="추천 결과를 JSON 파일로 저장",
    )
    p_rec.set_defaults(func=cmd_recommend)

    # ── stats ──────────────────────────────────────────────────────────────────
    p_stats = sub.add_parser(
        "stats",
        help="DB 수집 현황 요약 출력",
    )
    p_stats.add_argument("--db", default=None, help="SQLite 파일 경로")
    p_stats.set_defaults(func=cmd_stats)

    return parser


# ─── 진입점 ───────────────────────────────────────────────────────────────────

def main() -> None:
    parser = build_parser()
    args   = parser.parse_args()

    log_level = logging.DEBUG if getattr(args, "verbose", False) else logging.INFO
    _setup_logging(log_level)

    try:
        exit_code = args.func(args)
        sys.exit(exit_code or 0)
    except KeyboardInterrupt:
        logger.info("사용자에 의해 중단되었습니다.")
        sys.exit(130)
    except Exception as exc:
        logger.exception("예기치 않은 오류: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
