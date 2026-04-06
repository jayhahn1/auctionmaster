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


def _resolve_report_comparison_snapshot(
    conn,
    report_type: str,
    compare_snapshot_id: int | None,
) -> tuple[dict | None, str]:
    """Resolve either a selected snapshot id or the latest snapshot for comparison."""
    from auctionmaster.db import get_latest_report_snapshot, get_report_snapshot_by_id

    if compare_snapshot_id is not None:
        snapshot = get_report_snapshot_by_id(conn, compare_snapshot_id, report_type=report_type)
        if snapshot is None:
            raise ValueError(
                f"Snapshot #{compare_snapshot_id} was not found for report type '{report_type}'."
            )
        return snapshot, "selected"

    return get_latest_report_snapshot(conn, report_type), "latest"


def cmd_quality_report(args: argparse.Namespace) -> int:
    from auctionmaster.config import DB_PATH
    from auctionmaster.db import create_report_snapshot, db_session, init_db
    from auctionmaster.quality import build_quality_report
    from auctionmaster.reporting import build_report_comparison

    db_path = args.db or DB_PATH
    if not Path(db_path).exists():
        logger.error("DB file not found: %s", db_path)
        return 1

    snapshot_id = None
    init_db(db_path)
    with db_session(db_path) as conn:
        report = build_quality_report(conn, min_training_rows=args.min_training_rows)
        previous_snapshot, comparison_mode = _resolve_report_comparison_snapshot(
            conn,
            "quality",
            getattr(args, "compare_snapshot_id", None),
        )
        report["comparison"] = build_report_comparison("quality", report, previous_snapshot)
        report["comparison_mode"] = comparison_mode
        if getattr(args, "save", False):
            snapshot_id = create_report_snapshot(
                conn,
                "quality",
                report,
                db_path=db_path,
                params={"min_training_rows": args.min_training_rows},
            )

    if args.format == "json":
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
    else:
        rendered = _render_quality_report(report, db_path)

    if args.output:
        output_path = Path(args.output)
        output_path.write_text(rendered + ("\n" if not rendered.endswith("\n") else ""), encoding="utf-8")
        logger.info("Wrote quality report: %s", output_path)
    else:
        print(rendered)

    if snapshot_id is not None:
        logger.info("Saved quality snapshot: #%s", snapshot_id)

    return 0


def _render_quality_report(report: dict, db_path: str) -> str:
    lines: list[str] = []
    width = 72
    lines.append("")
    lines.append("=" * width)
    lines.append("  AuctionMaster Data Quality Report")
    lines.append("=" * width)
    lines.append(f"  DB file               {db_path}")
    lines.append(f"  Generated at          {report.get('generated_at', '-')}")
    lines.append("-" * width)

    totals = report.get("totals", {})
    lines.append("  [Totals]")
    lines.append(f"  Tenders               {totals.get('tenders', 0):>12,}")
    lines.append(f"  Reserve rows          {totals.get('reserve_prices', 0):>12,}")
    lines.append(f"  My bids               {totals.get('my_bids', 0):>12,}")
    lines.append(f"  Build runs            {totals.get('build_runs', 0):>12,}")
    lines.append(f"  Train runs            {totals.get('train_runs', 0):>12,}")

    training = report.get("training", {})
    reserve_prices = report.get("reserve_prices", {})
    lines.append("-" * width)
    lines.append("  [Readiness]")
    lines.append(
        f"  Training-ready        {training.get('ready_rows', 0):>12,}  ({training.get('ready_pct', 0.0):>6.2f}%)"
    )
    lines.append(
        f"  Reserve covered       {reserve_prices.get('covered_tenders', 0):>12,}  ({reserve_prices.get('covered_pct', 0.0):>6.2f}%)"
    )

    coverage = report.get("coverage", {})
    lines.append("-" * width)
    lines.append("  [Coverage]")
    for key in (
        "notice_name",
        "org_name",
        "region",
        "work_type",
        "base_amount",
        "open_datetime",
        "est_price",
        "win_bid",
        "bidders_count",
        "lower_rate",
    ):
        entry = coverage.get(key, {})
        label = key.replace("_", " ").title()
        lines.append(f"  {label:<20} {entry.get('count', 0):>10,}  ({entry.get('pct', 0.0):>6.2f}%)")

    anomalies = report.get("anomalies", {})
    lines.append("-" * width)
    lines.append("  [Anomalies]")
    for key in (
        "p_ratio_out_of_range",
        "lower_rate_out_of_range",
        "negative_or_zero_base_amount",
        "negative_or_zero_est_price",
        "negative_or_zero_win_bid",
        "future_open_datetime",
    ):
        label = key.replace("_", " ").title()
        lines.append(f"  {label:<28} {anomalies.get(key, 0):>10,}")

    freshness = report.get("freshness", {})
    lines.append("-" * width)
    lines.append("  [Freshness]")
    lines.append(f"  Open datetime range   {freshness.get('open_datetime_min')} ~ {freshness.get('open_datetime_max')}")
    lines.append(f"  Latest tender update  {freshness.get('latest_tender_update')}")

    shape = report.get("shape", {})
    lines.append("-" * width)
    lines.append("  [Shape]")
    lines.append(f"  Notice multi-orders   {shape.get('notices_with_multiple_orders', 0):>12,}")
    top_regions = shape.get("top_regions", [])
    if top_regions:
        top_regions_text = ", ".join(f"{row['label']}:{row['count']}" for row in top_regions)
        lines.append(f"  Top regions           {top_regions_text}")
    top_work_types = shape.get("top_work_types", [])
    if top_work_types:
        top_work_text = ", ".join(f"{row['label']}:{row['count']}" for row in top_work_types)
        lines.append(f"  Top work types        {top_work_text}")

    recent_runs = report.get("recent_runs", {})
    latest_build = recent_runs.get("build")
    latest_train = recent_runs.get("train")
    lines.append("-" * width)
    lines.append("  [Recent Runs]")
    if latest_build:
        build_range = f"{latest_build.get('start_date')} -> {latest_build.get('end_date')}"
        lines.append(
            f"  Build                 #{latest_build.get('id')} {latest_build.get('status')} {build_range}"
        )
        lines.append(
            f"  Build rows            open={latest_build.get('opening_rows', 0)} "
            f"reserve={latest_build.get('reserve_price_rows', 0)} "
            f"award={latest_build.get('award_rows', 0)} "
            f"notice={latest_build.get('notice_rows', 0)}"
        )
    else:
        lines.append("  Build                 (none)")
    if latest_train:
        lines.append(
            f"  Train                 #{latest_train.get('id')} {latest_train.get('status')} "
            f"rows={latest_train.get('raw_training_rows', 0)}->{latest_train.get('prepared_rows', 0)}"
        )
        mae = latest_train.get("test_mae")
        rmse = latest_train.get("test_rmse")
        if mae is not None or rmse is not None:
            lines.append(
                f"  Train metrics         MAE={mae if mae is not None else '-'} "
                f"RMSE={rmse if rmse is not None else '-'}"
            )
    else:
        lines.append("  Train                 (none)")

    warnings = report.get("warnings", [])
    lines.append("-" * width)
    lines.append("  [Warnings]")
    if warnings:
        for warning in warnings:
            lines.append(f"  - {warning}")
    else:
        lines.append("  - No immediate quality warnings.")

    comparison = report.get("comparison")
    if comparison:
        lines.append("-" * width)
        comparison_mode = report.get("comparison_mode", "latest")
        heading = "Compared To Selected Snapshot" if comparison_mode == "selected" else "Compared To Latest Snapshot"
        lines.append(f"  [{heading}]")
        lines.append(
            f"  Snapshot              #{comparison.get('previous_snapshot_id')} "
            f"{comparison.get('previous_generated_at')}"
        )
        if comparison.get("previous_label"):
            lines.append(f"  Label                 {comparison.get('previous_label')}")
        lines.append(
            f"  Warning delta         {comparison.get('warning_delta_display')} "
            f"({comparison.get('warning_count_previous', 0)} -> {comparison.get('warning_count_current', 0)})"
        )
        for metric in comparison.get("metrics", []):
            lines.append(
                f"  {metric['label']:<20} {metric['previous_display']} -> "
                f"{metric['current_display']} ({metric['delta_display']})"
            )

    lines.append("=" * width)
    lines.append("")
    return "\n".join(lines)


def cmd_validation_report(args: argparse.Namespace) -> int:
    from auctionmaster.config import DB_PATH, MODEL_PATH
    from auctionmaster.db import create_report_snapshot, db_session, init_db
    from auctionmaster.reporting import build_report_comparison
    from auctionmaster.validation import build_validation_report

    db_path = args.db or DB_PATH
    model_path = args.model or MODEL_PATH
    if not Path(db_path).exists():
        logger.error("DB file not found: %s", db_path)
        return 1
    if not Path(model_path).exists():
        logger.error("Model bundle not found: %s", model_path)
        return 1

    snapshot_id = None
    init_db(db_path)
    with db_session(db_path) as conn:
        report = build_validation_report(
            conn,
            model_path=model_path,
            filter_regions=getattr(args, "filter_region", None) or [],
            filter_work_types=getattr(args, "filter_work_type", None) or [],
            date_start=args.date_start,
            date_end=args.date_end,
            max_rows=args.max_rows,
            tick=args.tick,
            n_mc_samples=args.mc_samples,
        )
        previous_snapshot, comparison_mode = _resolve_report_comparison_snapshot(
            conn,
            "validation",
            getattr(args, "compare_snapshot_id", None),
        )
        report["comparison"] = build_report_comparison("validation", report, previous_snapshot)
        report["comparison_mode"] = comparison_mode
        if getattr(args, "save", False):
            snapshot_id = create_report_snapshot(
                conn,
                "validation",
                report,
                db_path=db_path,
                model_path=model_path,
                params={
                    "filter_regions": getattr(args, "filter_region", None) or [],
                    "filter_work_types": getattr(args, "filter_work_type", None) or [],
                    "date_start": args.date_start,
                    "date_end": args.date_end,
                    "max_rows": args.max_rows,
                    "mc_samples": args.mc_samples,
                    "tick": args.tick,
                },
            )

    if args.format == "json":
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
    else:
        rendered = _render_validation_report(report, db_path, model_path)

    if args.output:
        output_path = Path(args.output)
        output_path.write_text(rendered + ("\n" if not rendered.endswith("\n") else ""), encoding="utf-8")
        logger.info("Wrote validation report: %s", output_path)
    else:
        print(rendered)

    if snapshot_id is not None:
        logger.info("Saved validation snapshot: #%s", snapshot_id)

    return 0


def _render_validation_report(report: dict, db_path: str, model_path: str) -> str:
    lines: list[str] = []
    width = 72
    lines.append("")
    lines.append("=" * width)
    lines.append("  AuctionMaster Validation Report")
    lines.append("=" * width)
    lines.append(f"  DB file               {db_path}")
    lines.append(f"  Model file            {model_path}")
    lines.append(f"  Generated at          {report.get('generated_at', '-')}")

    model = report.get("model", {})
    scope = report.get("scope", {})
    lines.append("-" * width)
    lines.append("  [Model]")
    lines.append(f"  Train date            {model.get('train_date')}")
    lines.append(f"  Quantiles             {model.get('quantiles')}")
    lines.append(f"  Scope source          {scope.get('filter_source')}")
    lines.append(f"  Region filters        {scope.get('filter_regions') or 'ALL'}")
    lines.append(f"  Work-type filters     {scope.get('filter_work_types') or 'ALL'}")
    lines.append(f"  Date range            {scope.get('date_start') or '-'} ~ {scope.get('date_end') or '-'}")

    lines.append("-" * width)
    lines.append("  [Rows]")
    lines.append(f"  Raw rows              {scope.get('raw_rows', 0):>12,}")
    lines.append(f"  Prepared rows         {scope.get('prepared_rows', 0):>12,}")
    lines.append(f"  Evaluated rows        {scope.get('evaluated_rows', 0):>12,}")
    lines.append(f"  Sampled               {str(scope.get('sampled', False)):>12}")
    lines.append(f"  Max rows              {scope.get('max_rows', 0):>12,}")

    calibration = report.get("calibration", {})
    lines.append("-" * width)
    lines.append("  [Calibration]")
    lines.append(f"  Q20 coverage          {calibration.get('q20_coverage', 0.0) * 100:>10.2f}%")
    lines.append(f"  Q50 coverage          {calibration.get('q50_coverage', 0.0) * 100:>10.2f}%")
    lines.append(f"  Q80 coverage          {calibration.get('q80_coverage', 0.0) * 100:>10.2f}%")
    lines.append(
        f"  20-80 interval cover  {calibration.get('interval_20_80_coverage', 0.0) * 100:>10.2f}%"
    )

    errors = report.get("errors", {})
    lines.append("-" * width)
    lines.append("  [Errors]")
    lines.append(f"  P_ratio MAE           {errors.get('p_ratio_mae', 0.0):>12.6f}")
    lines.append(f"  P_ratio RMSE          {errors.get('p_ratio_rmse', 0.0):>12.6f}")
    lines.append(f"  Est-price MAE         {errors.get('est_price_mae', 0.0):>12.2f}")
    lines.append(f"  Est-price RMSE        {errors.get('est_price_rmse', 0.0):>12.2f}")

    backtest = report.get("backtest", {})
    lines.append("-" * width)
    lines.append("  [Backtest]")
    lines.append(f"  Rows                  {backtest.get('rows', 0):>12,}")
    lines.append(f"  Valid rate            {backtest.get('valid_rate', 0.0) * 100:>10.2f}%")
    lines.append(f"  Invalid below         {backtest.get('invalid_below_rate', 0.0) * 100:>10.2f}%")
    lines.append(f"  Invalid above         {backtest.get('invalid_above_rate', 0.0) * 100:>10.2f}%")
    lines.append(f"  Avg MC valid prob     {backtest.get('avg_mc_valid_probability', 0.0) * 100:>10.2f}%")
    lines.append(f"  Avg bid-lower diff    {backtest.get('avg_bid_vs_actual_lower_diff', 0.0):>12.2f}")
    lines.append(
        f"  Est abs err pct MAE   {backtest.get('est_price_abs_error_pct_mae', 0.0):>10.2f}%"
    )

    recent_train = report.get("recent_train_run")
    lines.append("-" * width)
    lines.append("  [Recent Train Run]")
    if recent_train:
        lines.append(
            f"  Train run             #{recent_train.get('id')} {recent_train.get('status')} "
            f"{recent_train.get('started_at')} -> {recent_train.get('completed_at')}"
        )
        lines.append(
            f"  Train rows            {recent_train.get('raw_training_rows', 0)} -> "
            f"{recent_train.get('prepared_rows', 0)}"
        )
    else:
        lines.append("  Train run             (none)")

    periods = report.get("periods", [])
    lines.append("-" * width)
    lines.append("  [Periods]")
    if periods:
        for period in periods[-6:]:
            lines.append(
                f"  {period['period']}  rows={period['rows']:<4} "
                f"valid={period['valid_rate'] * 100:>6.2f}% "
                f"below={period['invalid_below_rate'] * 100:>6.2f}% "
                f"above={period['invalid_above_rate'] * 100:>6.2f}%"
            )
    else:
        lines.append("  (none)")

    drift_summary = report.get("drift_summary", {})
    lines.append("-" * width)
    lines.append("  [Monthly Drift]")
    lines.append(f"  Status                {drift_summary.get('status', '-')}")
    lines.append(f"  Latest period         {drift_summary.get('latest_period') or '-'}")
    baseline_periods = drift_summary.get("baseline_periods") or []
    lines.append(
        f"  Baseline periods      {', '.join(baseline_periods) if baseline_periods else '(none)'}"
    )
    drift_signals = drift_summary.get("signals", [])
    if drift_signals:
        for signal in drift_signals:
            lines.append(
                f"  {signal['label']:<20} {signal['baseline_display']} -> "
                f"{signal['latest_display']} ({signal['delta_display']}, {signal['severity']})"
            )
    else:
        lines.append(f"  {drift_summary.get('reason', 'No monthly drift summary available.')}")

    warnings = report.get("warnings", [])
    lines.append("-" * width)
    lines.append("  [Warnings]")
    if warnings:
        for warning in warnings:
            lines.append(f"  - {warning}")
    else:
        lines.append("  - No immediate validation warnings.")

    comparison = report.get("comparison")
    if comparison:
        lines.append("-" * width)
        comparison_mode = report.get("comparison_mode", "latest")
        heading = "Compared To Selected Snapshot" if comparison_mode == "selected" else "Compared To Latest Snapshot"
        lines.append(f"  [{heading}]")
        lines.append(
            f"  Snapshot              #{comparison.get('previous_snapshot_id')} "
            f"{comparison.get('previous_generated_at')}"
        )
        if comparison.get("previous_label"):
            lines.append(f"  Label                 {comparison.get('previous_label')}")
        lines.append(
            f"  Warning delta         {comparison.get('warning_delta_display')} "
            f"({comparison.get('warning_count_previous', 0)} -> {comparison.get('warning_count_current', 0)})"
        )
        for metric in comparison.get("metrics", []):
            lines.append(
                f"  {metric['label']:<24} {metric['previous_display']} -> "
                f"{metric['current_display']} ({metric['delta_display']})"
            )

    lines.append("=" * width)
    lines.append("")
    return "\n".join(lines)


def cmd_report_history(args: argparse.Namespace) -> int:
    from auctionmaster.config import DB_PATH
    from auctionmaster.db import db_session, init_db, list_report_snapshots

    db_path = args.db or DB_PATH
    if not Path(db_path).exists():
        logger.error("DB file not found: %s", db_path)
        return 1

    report_type = None if args.report_type == "all" else args.report_type
    init_db(db_path)
    with db_session(db_path) as conn:
        snapshots = list_report_snapshots(
            conn,
            report_type=report_type,
            limit=args.limit,
        )

    if args.format == "json":
        rendered = json.dumps(snapshots, ensure_ascii=False, indent=2)
    else:
        rendered = _render_report_history(snapshots, db_path)

    if args.output:
        output_path = Path(args.output)
        output_path.write_text(rendered + ("\n" if not rendered.endswith("\n") else ""), encoding="utf-8")
        logger.info("Wrote report history: %s", output_path)
    else:
        print(rendered)

    return 0


def cmd_snapshot_compare(args: argparse.Namespace) -> int:
    from auctionmaster.config import DB_PATH
    from auctionmaster.db import db_session, get_report_snapshot_by_id, init_db
    from auctionmaster.reporting import build_snapshot_pair_comparison

    db_path = args.db or DB_PATH
    if not Path(db_path).exists():
        logger.error("DB file not found: %s", db_path)
        return 1

    init_db(db_path)
    with db_session(db_path) as conn:
        current_snapshot = get_report_snapshot_by_id(conn, args.current_id, report_type=args.report_type)
        previous_snapshot = get_report_snapshot_by_id(conn, args.previous_id, report_type=args.report_type)

    if current_snapshot is None:
        logger.error("Snapshot #%s was not found for type %s.", args.current_id, args.report_type)
        return 1
    if previous_snapshot is None:
        logger.error("Snapshot #%s was not found for type %s.", args.previous_id, args.report_type)
        return 1

    comparison = build_snapshot_pair_comparison(args.report_type, current_snapshot, previous_snapshot)
    if comparison is None:
        logger.error("Could not compare snapshot #%s against #%s.", args.current_id, args.previous_id)
        return 1

    payload = {
        "report_type": args.report_type,
        "current_snapshot": current_snapshot,
        "previous_snapshot": previous_snapshot,
        "comparison": comparison,
    }

    if args.format == "json":
        rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        rendered = _render_snapshot_compare(payload, db_path)

    if args.output:
        output_path = Path(args.output)
        output_path.write_text(rendered + ("\n" if not rendered.endswith("\n") else ""), encoding="utf-8")
        logger.info("Wrote snapshot comparison: %s", output_path)
    else:
        print(rendered)

    return 0


def cmd_validation_trend(args: argparse.Namespace) -> int:
    from auctionmaster.config import DB_PATH
    from auctionmaster.db import db_session, init_db, list_report_snapshots
    from auctionmaster.reporting import build_validation_snapshot_trend

    db_path = args.db or DB_PATH
    if not Path(db_path).exists():
        logger.error("DB file not found: %s", db_path)
        return 1

    init_db(db_path)
    with db_session(db_path) as conn:
        snapshots = list_report_snapshots(conn, report_type="validation", limit=args.limit)

    trend = build_validation_snapshot_trend(snapshots)

    if args.format == "json":
        rendered = json.dumps(trend, ensure_ascii=False, indent=2)
    else:
        rendered = _render_validation_trend(trend, db_path)

    if args.output:
        output_path = Path(args.output)
        output_path.write_text(rendered + ("\n" if not rendered.endswith("\n") else ""), encoding="utf-8")
        logger.info("Wrote validation trend: %s", output_path)
    else:
        print(rendered)

    return 0


def cmd_run_history(args: argparse.Namespace) -> int:
    from auctionmaster.config import DB_PATH
    from auctionmaster.db import db_session, init_db, list_build_runs, list_train_runs

    db_path = args.db or DB_PATH
    if not Path(db_path).exists():
        logger.error("DB file not found: %s", db_path)
        return 1

    init_db(db_path)
    with db_session(db_path) as conn:
        build_runs = list_build_runs(conn, limit=args.limit) if args.run_type in {"all", "build"} else []
        train_runs = list_train_runs(conn, limit=args.limit) if args.run_type in {"all", "train"} else []

    payload = {
        "build_runs": build_runs,
        "train_runs": train_runs,
    }

    if args.format == "json":
        rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        rendered = _render_run_history(payload, db_path)

    if args.output:
        output_path = Path(args.output)
        output_path.write_text(rendered + ("\n" if not rendered.endswith("\n") else ""), encoding="utf-8")
        logger.info("Wrote run history: %s", output_path)
    else:
        print(rendered)

    return 0


def _render_report_history(snapshots: list[dict], db_path: str) -> str:
    lines: list[str] = []
    width = 96
    lines.append("")
    lines.append("=" * width)
    lines.append("  AuctionMaster Report Snapshot History")
    lines.append("=" * width)
    lines.append(f"  DB file               {db_path}")
    lines.append(f"  Snapshots             {len(snapshots):,}")
    lines.append("-" * width)

    if not snapshots:
        lines.append("  No saved report snapshots.")
        lines.append("=" * width)
        lines.append("")
        return "\n".join(lines)

    for snapshot in snapshots:
        summary = snapshot.get("summary", {})
        lines.append(
            f"  #{snapshot['id']:<4} {snapshot['report_type']:<10} "
            f"{snapshot.get('generated_at') or snapshot.get('created_at')}"
        )
        if snapshot["report_type"] == "quality":
            lines.append(
                f"      tenders={summary.get('tenders', 0)} "
                f"training_ready={summary.get('training_ready_rows', 0)} "
                f"warnings={summary.get('warning_count', 0)} "
                f"anomalies={summary.get('anomaly_count', 0)}"
            )
        elif snapshot["report_type"] == "validation":
            valid_rate = summary.get("valid_rate")
            q50_coverage = summary.get("q50_coverage")
            lines.append(
                f"      rows={summary.get('evaluated_rows', 0)} "
                f"valid={(valid_rate * 100):.2f}% "
                f"q50={(q50_coverage * 100):.2f}% "
                f"warnings={summary.get('warning_count', 0)}"
                if valid_rate is not None and q50_coverage is not None
                else f"      rows={summary.get('evaluated_rows', 0)} "
                f"warnings={summary.get('warning_count', 0)}"
            )
        else:
            lines.append(f"      warnings={summary.get('warning_count', 0)}")

        if snapshot.get("label"):
            lines.append(f"      label={snapshot['label']}")

    lines.append("=" * width)
    lines.append("")
    return "\n".join(lines)


def _render_snapshot_compare(payload: dict[str, dict], db_path: str) -> str:
    comparison = payload["comparison"]
    current_snapshot = payload["current_snapshot"]
    previous_snapshot = payload["previous_snapshot"]

    lines: list[str] = []
    width = 96
    lines.append("")
    lines.append("=" * width)
    lines.append("  AuctionMaster Snapshot Comparison")
    lines.append("=" * width)
    lines.append(f"  DB file               {db_path}")
    lines.append(f"  Report type           {payload['report_type']}")
    lines.append(
        f"  Current snapshot      #{current_snapshot.get('id')} "
        f"{comparison.get('current_generated_at') or '-'}"
    )
    if comparison.get("current_label"):
        lines.append(f"  Current label         {comparison.get('current_label')}")
    lines.append(
        f"  Previous snapshot     #{previous_snapshot.get('id')} "
        f"{comparison.get('previous_generated_at') or '-'}"
    )
    if comparison.get("previous_label"):
        lines.append(f"  Previous label        {comparison.get('previous_label')}")
    lines.append("-" * width)
    lines.append(
        f"  Warning delta         {comparison.get('warning_delta_display')} "
        f"({comparison.get('warning_count_previous', 0)} -> {comparison.get('warning_count_current', 0)})"
    )
    for metric in comparison.get("metrics", []):
        lines.append(
            f"  {metric['label']:<24} {metric['previous_display']} -> "
            f"{metric['current_display']} ({metric['delta_display']})"
        )
    lines.append("=" * width)
    lines.append("")
    return "\n".join(lines)


def _render_validation_trend(trend: dict[str, Any], db_path: str) -> str:
    lines: list[str] = []
    width = 96
    lines.append("")
    lines.append("=" * width)
    lines.append("  AuctionMaster Validation Snapshot Trend")
    lines.append("=" * width)
    lines.append(f"  DB file               {db_path}")
    lines.append(f"  Status                {trend.get('status', '-')}")
    lines.append(f"  Snapshots considered  {trend.get('snapshots_considered', 0):,}")
    lines.append(f"  Latest snapshot       #{trend.get('latest_snapshot_id') or '-'} {trend.get('latest_generated_at') or '-'}")
    if trend.get("latest_label"):
        lines.append(f"  Latest label          {trend.get('latest_label')}")
    baseline_ids = trend.get("baseline_snapshot_ids") or []
    lines.append(
        f"  Baseline snapshots    {', '.join('#' + str(snapshot_id) for snapshot_id in baseline_ids) if baseline_ids else '(none)'}"
    )
    lines.append("-" * width)
    lines.append("  [Signals]")
    signals = trend.get("signals", [])
    if signals:
        for signal in signals:
            lines.append(
                f"  {signal['label']:<24} {signal['baseline_display']} -> "
                f"{signal['latest_display']} ({signal['delta_display']}, {signal['severity']})"
            )
    else:
        lines.append(f"  {trend.get('reason', 'No validation trend signals available.')}")

    lines.append("-" * width)
    lines.append("  [History]")
    history = trend.get("history", [])
    if history:
        for row in history[-5:]:
            lines.append(
                f"  #{row['snapshot_id']:<4} {row.get('generated_at') or '-'} "
                f"valid={row.get('valid_rate_pct')} "
                f"q50={row.get('q50_coverage_pct')} "
                f"p_ratio_mae={row.get('p_ratio_mae')} "
                f"warnings={row.get('warning_count', 0)}"
            )
    else:
        lines.append("  No saved validation snapshots.")

    lines.append("=" * width)
    lines.append("")
    return "\n".join(lines)


def _render_run_history(payload: dict[str, list[dict]], db_path: str) -> str:
    build_runs = payload.get("build_runs", [])
    train_runs = payload.get("train_runs", [])
    lines: list[str] = []
    width = 104
    lines.append("")
    lines.append("=" * width)
    lines.append("  AuctionMaster Pipeline Run History")
    lines.append("=" * width)
    lines.append(f"  DB file               {db_path}")
    lines.append(f"  Build runs            {len(build_runs):,}")
    lines.append(f"  Train runs            {len(train_runs):,}")

    lines.append("-" * width)
    lines.append("  [Build Runs]")
    if build_runs:
        for run in build_runs:
            lines.append(
                f"  #{run['id']:<4} {run.get('status', '-'):>10}  "
                f"{run.get('started_at') or '-'} -> {run.get('completed_at') or '-'}"
            )
            lines.append(
                f"      range={run.get('start_date') or '-'}..{run.get('end_date') or '-'} "
                f"regions={run.get('filter_regions') or 'ALL'} "
                f"opening={run.get('opening_rows', 0)} reserve={run.get('reserve_price_rows', 0)} "
                f"award={run.get('award_rows', 0)} tenders={run.get('total_tenders_after') or 0}"
            )
            if run.get("error_message"):
                lines.append(f"      error={run['error_message']}")
    else:
        lines.append("  No build runs recorded.")

    lines.append("-" * width)
    lines.append("  [Train Runs]")
    if train_runs:
        for run in train_runs:
            lines.append(
                f"  #{run['id']:<4} {run.get('status', '-'):>10}  "
                f"{run.get('started_at') or '-'} -> {run.get('completed_at') or '-'}"
            )
            lines.append(
                f"      regions={run.get('filter_regions') or 'ALL'} "
                f"work_types={run.get('filter_work_types') or 'ALL'} "
                f"rows={run.get('raw_training_rows', 0)}->{run.get('prepared_rows', 0)} "
                f"test_mae={run.get('test_mae') if run.get('test_mae') is not None else '-'} "
                f"valid={((run.get('sim_valid_rate') or 0.0) * 100):.2f}%"
            )
            if run.get("error_message"):
                lines.append(f"      error={run['error_message']}")
    else:
        lines.append("  No train runs recorded.")

    lines.append("=" * width)
    lines.append("")
    return "\n".join(lines)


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
  python main.py quality-report
  python main.py quality-report --compare-snapshot-id 3
  python main.py validation-report
  python main.py validation-report --compare-snapshot-id 7
  python main.py validation-trend
  python main.py report-history --type all
  python main.py snapshot-compare --type quality --current-id 4 --previous-id 2
  python main.py run-history --type all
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

    p_quality = sub.add_parser(
        "quality-report",
        help="Print a database quality report",
        description="Summarize completeness, readiness, and anomaly counts for the SQLite database.",
    )
    p_quality.add_argument("--db", default=None, help="SQLite database path")
    p_quality.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format",
    )
    p_quality.add_argument(
        "--output",
        default=None,
        metavar="PATH",
        help="Write the report to disk instead of stdout",
    )
    p_quality.add_argument(
        "--min-training-rows",
        type=int,
        default=30,
        metavar="N",
        help="Warning threshold for training-ready rows",
    )
    p_quality.add_argument(
        "--save",
        action="store_true",
        help="Persist the generated report as a snapshot in SQLite",
    )
    p_quality.add_argument(
        "--compare-snapshot-id",
        type=int,
        default=None,
        metavar="ID",
        help="Compare against a specific saved quality snapshot instead of the latest one",
    )
    p_quality.set_defaults(func=cmd_quality_report)

    p_validation = sub.add_parser(
        "validation-report",
        help="Print a retrospective validation report",
        description="Summarize calibration and backtest scaffolding against historical rows.",
    )
    p_validation.add_argument("--db", default=None, help="SQLite database path")
    p_validation.add_argument("--model", default=None, help="Model bundle path (.pkl)")
    p_validation.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format",
    )
    p_validation.add_argument(
        "--output",
        default=None,
        metavar="PATH",
        help="Write the report to disk instead of stdout",
    )
    p_validation.add_argument(
        "--filter-region",
        dest="filter_region",
        action="append",
        metavar="KW",
        default=[],
        help="Validation region filter; repeatable",
    )
    p_validation.add_argument(
        "--filter-work-type",
        dest="filter_work_type",
        action="append",
        metavar="KW",
        default=[],
        help="Validation work-type filter; repeatable",
    )
    p_validation.add_argument("--date-start", default=None, metavar="YYYY-MM-DD", help="Validation start date")
    p_validation.add_argument("--date-end", default=None, metavar="YYYY-MM-DD", help="Validation end date")
    p_validation.add_argument(
        "--max-rows",
        type=int,
        default=50,
        metavar="N",
        help="Maximum retrospective rows to evaluate",
    )
    p_validation.add_argument(
        "--mc-samples",
        type=int,
        default=1000,
        metavar="N",
        help="Monte Carlo samples per retrospective row",
    )
    p_validation.add_argument(
        "--tick",
        type=int,
        default=1,
        metavar="N",
        help="Tick size for retrospective bid rounding",
    )
    p_validation.add_argument(
        "--save",
        action="store_true",
        help="Persist the generated report as a snapshot in SQLite",
    )
    p_validation.add_argument(
        "--compare-snapshot-id",
        type=int,
        default=None,
        metavar="ID",
        help="Compare against a specific saved validation snapshot instead of the latest one",
    )
    p_validation.set_defaults(func=cmd_validation_report)

    p_history = sub.add_parser(
        "report-history",
        help="Show saved quality/validation snapshot history",
        description="Print persisted report snapshot summaries from SQLite.",
    )
    p_history.add_argument("--db", default=None, help="SQLite database path")
    p_history.add_argument(
        "--type",
        dest="report_type",
        choices=("all", "quality", "validation"),
        default="all",
        help="Snapshot type filter",
    )
    p_history.add_argument(
        "--limit",
        type=int,
        default=10,
        metavar="N",
        help="Maximum snapshots to print",
    )
    p_history.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format",
    )
    p_history.add_argument(
        "--output",
        default=None,
        metavar="PATH",
        help="Write the history to disk instead of stdout",
    )
    p_history.set_defaults(func=cmd_report_history)

    p_validation_trend = sub.add_parser(
        "validation-trend",
        help="Summarize trend across saved validation snapshots",
        description="Review saved validation snapshot movement over time from SQLite history.",
    )
    p_validation_trend.add_argument("--db", default=None, help="SQLite database path")
    p_validation_trend.add_argument(
        "--limit",
        type=int,
        default=10,
        metavar="N",
        help="Maximum saved validation snapshots to analyze",
    )
    p_validation_trend.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format",
    )
    p_validation_trend.add_argument(
        "--output",
        default=None,
        metavar="PATH",
        help="Write the trend report to disk instead of stdout",
    )
    p_validation_trend.set_defaults(func=cmd_validation_trend)

    p_snapshot_compare = sub.add_parser(
        "snapshot-compare",
        help="Compare two saved report snapshots",
        description="Diff two persisted quality or validation snapshots from SQLite.",
    )
    p_snapshot_compare.add_argument("--db", default=None, help="SQLite database path")
    p_snapshot_compare.add_argument(
        "--type",
        dest="report_type",
        choices=("quality", "validation"),
        required=True,
        help="Saved snapshot report type",
    )
    p_snapshot_compare.add_argument(
        "--current-id",
        type=int,
        required=True,
        metavar="ID",
        help="Snapshot id to treat as the current/newer side",
    )
    p_snapshot_compare.add_argument(
        "--previous-id",
        type=int,
        required=True,
        metavar="ID",
        help="Snapshot id to treat as the baseline side",
    )
    p_snapshot_compare.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format",
    )
    p_snapshot_compare.add_argument(
        "--output",
        default=None,
        metavar="PATH",
        help="Write the comparison to disk instead of stdout",
    )
    p_snapshot_compare.set_defaults(func=cmd_snapshot_compare)

    p_run_history = sub.add_parser(
        "run-history",
        help="Show recent build/train pipeline runs",
        description="Print persisted build/train execution metadata from SQLite.",
    )
    p_run_history.add_argument("--db", default=None, help="SQLite database path")
    p_run_history.add_argument(
        "--type",
        dest="run_type",
        choices=("all", "build", "train"),
        default="all",
        help="Run type filter",
    )
    p_run_history.add_argument(
        "--limit",
        type=int,
        default=10,
        metavar="N",
        help="Maximum runs to print for each selected type",
    )
    p_run_history.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format",
    )
    p_run_history.add_argument(
        "--output",
        default=None,
        metavar="PATH",
        help="Write the history to disk instead of stdout",
    )
    p_run_history.set_defaults(func=cmd_run_history)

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
