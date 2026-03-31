"""Command-line entrypoint for AuctionMaster."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def _setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


logger = logging.getLogger("g2b")


def _parse_date(value: str) -> date:
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(
        f"Invalid date format: {value!r} (expected YYYYMMDD or YYYY-MM-DD)"
    )


def cmd_build(args: argparse.Namespace) -> int:
    from auctionmaster.config import DB_PATH
    from auctionmaster.ingest import run_build

    db_path = args.db or DB_PATH
    start_dt = _parse_date(args.start)
    end_dt = _parse_date(args.end)

    if start_dt > end_dt:
        logger.error("Start date must be earlier than or equal to end date.")
        return 1

    filter_regions = getattr(args, "filter_region", None) or []
    logger.info(
        "build start: %s -> %s | db=%s | enrich=%s | region_filters=%s",
        start_dt,
        end_dt,
        db_path,
        args.enrich,
        filter_regions or "ALL",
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
    from auctionmaster.config import DB_PATH, MODEL_PATH
    from auctionmaster.train import run_train

    db_path = args.db or DB_PATH
    model_path = args.model or MODEL_PATH
    filter_regions = getattr(args, "filter_region", None) or []
    filter_work_types = getattr(args, "filter_work_type", None) or []

    logger.info(
        "train start: db=%s | model=%s | region_filters=%s | work_type_filters=%s",
        db_path,
        model_path,
        filter_regions or "ALL",
        filter_work_types or "ALL",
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
    print("\n" + "=" * 50)
    print(f"  Training complete: {model_path}")
    if filter_regions:
        print(f"  Region filter: {', '.join(filter_regions)}")
    if filter_work_types:
        print(f"  Work-type filter: {', '.join(filter_work_types)}")
    print(f"  Train={stats.get('n_train', 0)}  Test={stats.get('n_test', 0)}")
    if "test_mae" in stats:
        print(f"  MAE={stats['test_mae']:.5f}  RMSE={stats['test_rmse']:.5f}")
    if "sim_valid_rate" in stats:
        print(
            f"  Sim valid={stats['sim_valid_rate'] * 100:.1f}%  "
            f"below lower={stats['sim_inv_below'] * 100:.2f}%  "
            f"above est={stats['sim_inv_above'] * 100:.2f}%"
        )
    print("=" * 50 + "\n")
    return 0


def cmd_recommend(args: argparse.Namespace) -> int:
    from auctionmaster.config import DEFAULT_LOWER_RATE, DEFAULT_TICK_UNIT, MODEL_PATH
    from auctionmaster.recommend import recommend_bid

    model_path = args.model or MODEL_PATH

    if args.lower_rate is not None:
        raw_lr = float(args.lower_rate)
        lower_rate = raw_lr / 100.0 if raw_lr > 1.0 else raw_lr
    else:
        lower_rate = DEFAULT_LOWER_RATE

    tick = int(args.tick) if args.tick is not None else DEFAULT_TICK_UNIT

    if args.notice_json:
        path = Path(args.notice_json)
        if not path.exists():
            logger.error("Notice JSON file not found: %s", args.notice_json)
            return 1
        with path.open(encoding="utf-8") as fh:
            notice = json.load(fh)
    elif args.data:
        try:
            notice = json.loads(args.data)
        except json.JSONDecodeError as exc:
            logger.error("Invalid JSON payload: %s", exc)
            return 1
    else:
        logger.error("One of --notice-json or --data is required.")
        return 1

    if "base_amount" not in notice:
        logger.error("The notice payload must include 'base_amount'.")
        return 1

    logger.info(
        "recommend: base_amount=%.0f | org_name=%s | lower_rate=%.5f | tick=%d",
        float(notice.get("base_amount", 0)),
        notice.get("org_name", "?"),
        lower_rate,
        tick,
    )

    result = recommend_bid(
        notice=notice,
        lower_rate=lower_rate,
        tick=tick,
        model_path=model_path,
    )
    _print_recommendation(result, notice)

    if args.output:
        out_path = Path(args.output)
        serializable = {
            key: (float(value) if hasattr(value, "__float__") else value)
            for key, value in result.items()
            if key != "p_ratio_stats"
        }
        serializable["p_ratio_stats"] = result.get("p_ratio_stats", {})
        with out_path.open("w", encoding="utf-8") as fh:
            json.dump(serializable, fh, ensure_ascii=False, indent=2)
        logger.info("Wrote output: %s", args.output)

    return 0


def _print_recommendation(result: dict, notice: dict) -> None:
    width = 64
    print()
    print("=" * width)
    print("  AuctionMaster Recommendation")
    print("=" * width)
    print(f"  Notice name      {notice.get('notice_name', '(missing)')[:36]}")
    print(f"  Organization     {notice.get('org_name', '(missing)')[:36]}")
    print(f"  Lower rate       {result['lower_rate'] * 100:.3f} %")
    print("-" * width)
    print(f"  Base amount      :  {result['base_amount']:>20,.0f}")
    print(f"  Est price hat    :  {result['est_price_hat']:>20,.0f}")
    print(f"  Lower limit hat  :  {result['lower_limit_hat']:>20,.0f}")
    print("-" * width)
    print(f"  Recommended bid  :  {result['bid_recommended']:>20,.0f}")
    bid_rate = result.get("bid_rate_est")
    if bid_rate is None:
        print("  Bid rate est     :                N/A")
    else:
        print(f"  Bid rate est     :  {bid_rate:>19.4f} %")
    print("-" * width)
    print(
        "  P_ratio (Q0.2/Q0.5/Q0.8): "
        f"{result['q20']:.5f} / {result['q50']:.5f} / {result['q80']:.5f}"
    )
    print(f"  Safety margin         {result['safety_margin']:+.6f}")
    stats = result.get("p_ratio_stats", {})
    if stats:
        print(
            "  MC summary (Q10/Q50/Q90): "
            f"{stats.get('q10', 0):.5f} / {stats.get('q50', 0):.5f} / "
            f"{stats.get('q90', 0):.5f}"
        )
    print("-" * width)
    print("  [Monte Carlo risk]")
    print(f"  Valid probability :    {result['mc_p_valid'] * 100:>6.2f} %")
    print(f"  Below lower prob  :    {result['mc_p_inv_below'] * 100:>6.2f} %")
    print(f"  Above est prob    :    {result['mc_p_inv_above'] * 100:>6.2f} %")
    print(f"  Best delta        :    {result['mc_best_delta']:>11,.0f}")
    print("=" * width)
    print()


def cmd_stats(args: argparse.Namespace) -> int:
    from auctionmaster.config import DB_PATH
    from auctionmaster.db import db_session, get_db_stats

    db_path = args.db or DB_PATH
    if not Path(db_path).exists():
        logger.error("DB file not found: %s", db_path)
        return 1

    with db_session(db_path) as conn:
        stats = get_db_stats(conn)

    print()
    print("=" * 50)
    print(f"  DB file:              {db_path}")
    print(f"  Total tenders:        {stats['total_tenders']:>10,}")
    print(f"  With est_price:       {stats['tenders_with_est_price']:>10,}")
    print(f"  With win_bid:         {stats['tenders_with_win_bid']:>10,}")
    print(f"  Reserve price rows:   {stats['total_reserve_prices']:>10,}")
    print(f"  Open datetime range:  {stats['open_dt_min']} ~ {stats['open_dt_max']}")
    print("=" * 50)
    print()
    return 0


def _package_status(package_name: str) -> str:
    try:
        return version(package_name)
    except PackageNotFoundError:
        return "missing"


def cmd_doctor(args: argparse.Namespace) -> int:
    from auctionmaster.config import API_KEY, DB_PATH, ENV_PATH, MODEL_PATH

    env_path = Path(ENV_PATH) if ENV_PATH else None
    db_path = Path(args.db or DB_PATH)
    model_path = Path(args.model or MODEL_PATH)

    package_statuses = {
        "requests": _package_status("requests"),
        "pandas": _package_status("pandas"),
        "numpy": _package_status("numpy"),
        "scikit-learn": _package_status("scikit-learn"),
        "streamlit": _package_status("streamlit"),
    }

    checks = [
        ("Python", sys.version.split()[0], True),
        (".env file", str(env_path) if env_path else "(not found)", env_path is not None),
        ("G2B_API_KEY", "configured" if API_KEY else "missing", bool(API_KEY)),
        ("DB file", str(db_path), db_path.exists()),
        ("Model file", str(model_path), model_path.exists()),
    ]
    checks.extend(
        (name, status, status != "missing")
        for name, status in package_statuses.items()
    )

    label_width = max(len(name) for name, _, _ in checks) + 2
    print()
    print("=" * 72)
    print("  AuctionMaster Doctor")
    print("=" * 72)
    for name, value, ok in checks:
        marker = "OK" if ok else "WARN"
        print(f"  {name:<{label_width}} {marker:<5} {value}")
    print("=" * 72)
    print()

    if API_KEY and not env_path and not os.getenv("G2B_API_KEY"):
        print("Hint: create a local .env file so the API key is not tied to your shell session.")
        print()

    return 0 if all(ok for _, _, ok in checks[1:]) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="g2b",
        description="AuctionMaster CLI for collection, training, recommendation, and environment checks.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py doctor
  python main.py build --start 20250101 --end 20250131 --enrich
  python main.py train --filter-region Gyeonggi
  python main.py recommend --notice-json sample_notice.json
  python main.py stats
        """,
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable debug logging",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser(
        "build",
        help="Collect tender data into SQLite",
        description="Collect construction tender data from the G2B OpenAPI.",
    )
    p_build.add_argument("--start", required=True, metavar="YYYYMMDD", help="Collection start date")
    p_build.add_argument("--end", required=True, metavar="YYYYMMDD", help="Collection end date")
    p_build.add_argument("--db", default=None, metavar="PATH", help="SQLite database path")
    p_build.add_argument("--enrich", action="store_true", help="Fetch extra notice fields for enrichment")
    p_build.add_argument("--chunk", type=int, default=7, metavar="DAYS", help="Chunk size in days")
    p_build.add_argument(
        "--filter-region",
        dest="filter_region",
        action="append",
        metavar="KW",
        default=[],
        help="Region keyword filter; repeatable",
    )
    p_build.set_defaults(func=cmd_build)

    p_train = sub.add_parser("train", help="Train and save the model bundle")
    p_train.add_argument("--db", default=None, help="SQLite database path")
    p_train.add_argument("--model", default=None, help="Output model path (.pkl)")
    p_train.add_argument(
        "--filter-region",
        dest="filter_region",
        action="append",
        metavar="KW",
        default=[],
        help="Training region filter; repeatable",
    )
    p_train.add_argument(
        "--filter-work-type",
        dest="filter_work_type",
        action="append",
        metavar="KW",
        default=[],
        help="Training work-type filter; repeatable",
    )
    p_train.set_defaults(func=cmd_train)

    p_rec = sub.add_parser("recommend", help="Recommend a bid for one notice payload")
    group = p_rec.add_mutually_exclusive_group(required=True)
    group.add_argument("--notice-json", dest="notice_json", metavar="PATH", help="Notice payload JSON file")
    group.add_argument("--data", metavar="JSON", help="Inline notice payload as a JSON string")
    p_rec.add_argument("--model", default=None, help="Model bundle path (.pkl)")
    p_rec.add_argument("--lower-rate", dest="lower_rate", default=None, help="Lower-rate override")
    p_rec.add_argument("--tick", default=None, type=int, help="Tick size for bid rounding")
    p_rec.add_argument("--output", default=None, metavar="PATH", help="Write result JSON to disk")
    p_rec.set_defaults(func=cmd_recommend)

    p_stats = sub.add_parser("stats", help="Print database summary statistics")
    p_stats.add_argument("--db", default=None, help="SQLite database path")
    p_stats.set_defaults(func=cmd_stats)

    p_doctor = sub.add_parser("doctor", help="Check local environment and runtime assets")
    p_doctor.add_argument("--db", default=None, help="SQLite database path")
    p_doctor.add_argument("--model", default=None, help="Model bundle path (.pkl)")
    p_doctor.set_defaults(func=cmd_doctor)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    log_level = logging.DEBUG if getattr(args, "verbose", False) else logging.INFO
    _setup_logging(log_level)

    try:
        exit_code = args.func(args)
        sys.exit(exit_code or 0)
    except KeyboardInterrupt:
        logger.info("Interrupted by user.")
        sys.exit(130)
    except Exception as exc:
        logger.exception("Unexpected error: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
