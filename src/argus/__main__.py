"""Entry point: `python -m argus <command>` from src/ (or with src on PYTHONPATH).

Commands:
  run                                  runner service: heartbeat + live trade
                                       sync + equity snapshots (default)
  trade buy  SYMBOL LOTS --reason ...  open a manual long  (logged with its why)
  trade sell SYMBOL LOTS --reason ...  open a manual short (logged with its why)
       [--sl PRICE] [--tp PRICE]       broker-side stop-loss / take-profit
  trade close POSITION_ID              close a position, record realized P&L
  trade positions                      list open positions at the broker

Manual trades are Stage-1-era plumbing: the same execution + audit layer the
Stage 4 engine will drive, with a human pulling the trigger until Stage 3
shows a defensible edge (control/stage-gates.md).
"""

import argparse
import asyncio

from . import config
from .storage.supabase_client import SupabaseClient


def main():
    parser = argparse.ArgumentParser(prog="argus", description="argus bot runner")
    sub = parser.add_subparsers(dest="command")

    run_parser = sub.add_parser("run", help="runner service (heartbeat + trade sync)")
    run_parser.add_argument("--interval", type=int, default=None,
                            help="cycle interval in seconds (default: from config)")

    trade_parser = sub.add_parser("trade", help="manual trade operations")
    trade_sub = trade_parser.add_subparsers(dest="trade_command", required=True)

    for side, label in (("buy", "long"), ("sell", "short")):
        p = trade_sub.add_parser(side, help=f"open a manual {label}")
        p.add_argument("symbol", help="exact broker symbol, case-sensitive (e.g. US30m)")
        p.add_argument("lots", type=float, help="e.g. 0.05")
        p.add_argument("--reason", required=True,
                       help="why this trade — recorded in the log, no anonymous trades")
        p.add_argument("--sl", type=float, default=None,
                       help="stop-loss price override (default: risk profile's -X%%)")
        p.add_argument("--tp", type=float, default=None,
                       help="take-profit price override (default: risk profile's +Y%%)")
        p.add_argument("--no-exits", action="store_true",
                       help="deliberately open without SL/TP (not recommended)")

    close_parser = trade_sub.add_parser("close", help="close a position")
    close_parser.add_argument("position_id", help="position id (see `trade positions`)")

    trade_sub.add_parser("positions", help="list open positions")

    bt_parser = sub.add_parser(
        "backtest", help="Stage 3 replay: simulated prediction over history")
    bt_parser.add_argument("--days", type=int, default=5,
                           help="how many days of 1m candles to replay (default 5)")

    sweep_parser = sub.add_parser(
        "sweep", help="overnight extreme sweep: config grid (walk-forward) "
                      "+ news correlation study")
    sweep_parser.add_argument("--refine", action="store_true",
                              help="fine pass around the adopted winner, "
                                   "incl. SL/TP exit tuning")

    review_parser = sub.add_parser(
        "review", help="critic layer 2: the judgement review of a session")
    review_parser.add_argument("--days", type=int, default=2,
                               help="how many days of record to review "
                                    "(default 2)")

    deep_parser = sub.add_parser(
        "deep-review", help="deep strategy review: Fable 5.1 at max effort "
                            "over the full record, with per-trade MFE/MAE")
    deep_parser.add_argument("--days", type=int, default=10)

    val_parser = sub.add_parser(
        "validate", help="permutation null + score null + rolling "
                         "walk-forward: is the edge real or an artifact?")
    val_parser.add_argument("--sims", type=int, default=100)
    val_parser.add_argument("--folds", type=int, default=6)
    val_parser.add_argument("--days", type=int, default=700)

    hyp_parser = sub.add_parser(
        "hypotheses", help="do any signal families beat their own "
                           "permutation null? (Bonferroni-corrected)")
    hyp_parser.add_argument("--sims", type=int, default=60)
    hyp_parser.add_argument("--days", type=int, default=700)

    comp_parser = sub.add_parser(
        "components", help="quintile forward-return table per evidence "
                           "component - does any single input predict?")
    comp_parser.add_argument("--horizon", type=int, default=12)
    comp_parser.add_argument("--days", type=int, default=900)

    gate_parser = sub.add_parser(
        "gate", help="run a pre-registered candidate through all offline "
                     "gate conditions (nothing trades until it passes)")
    gate_parser.add_argument("--candidate", default=None)
    gate_parser.add_argument("--sims", type=int, default=500)
    gate_parser.add_argument("--days", type=int, default=1600)
    gate_parser.add_argument("--index", action="store_true",
                             help="run on the underlying indices "
                                  "(^GSPC/^NDX/^DJI) instead of the broker's "
                                  "short CFD archive")

    hc_parser = sub.add_parser(
        "healthcheck", help="daily broker check: MetaApi token + Exness "
                            "reachability; emails only on failure")
    hc_parser.add_argument("--dry-run", action="store_true")
    hc_parser.add_argument("--force-email", action="store_true",
                           help="send even when healthy, to test delivery")

    rep_parser = sub.add_parser(
        "daily-report", help="email the day's state via Resend")
    rep_parser.add_argument("--dry-run", action="store_true",
                            help="render and print, send nothing")
    rep_parser.add_argument("--no-ai", action="store_true",
                            help="skip the Claude written read")

    args = parser.parse_args()
    settings = config.load()

    if args.command == "backtest":
        from . import backtest
        asyncio.run(backtest.run(days=args.days))
        return

    if args.command == "daily-report":
        from . import report
        report.run(dry_run=args.dry_run, no_ai=args.no_ai)
        return

    if args.command == "healthcheck":
        from . import healthcheck
        raise SystemExit(healthcheck.run(dry_run=args.dry_run,
                                         force_email=args.force_email))

    if args.command == "gate":
        from .backtest import gate
        gate.run(candidate=args.candidate, sims=args.sims, days=args.days,
                 index=args.index)
        return

    if args.command == "components":
        from .backtest import components
        components.run(horizon=args.horizon, days=args.days)
        return

    if args.command == "hypotheses":
        from .backtest import hypotheses
        hypotheses.run(sims=args.sims, days=args.days)
        return

    if args.command == "validate":
        from .backtest import validate
        validate.run(sims=args.sims, folds=args.folds, days=args.days)
        return

    if args.command == "deep-review":
        from . import deep_review
        deep_review.run(days=args.days)
        return

    if args.command == "review":
        from . import critic_review
        critic_review.run(days=args.days)
        return

    if args.command == "sweep":
        from .backtest import sweep
        asyncio.run(sweep.run(refine=args.refine))
        return

    if args.command == "trade":
        from . import trading  # lazy: pulls in the MetaApi SDK
        if args.trade_command in ("buy", "sell"):
            side = "long" if args.trade_command == "buy" else "short"
            # Symbols pass through as typed — MT5 names are case-sensitive
            # (Exness's 'm' suffix is lowercase: US30m, not US30M).
            asyncio.run(trading.open_trade(settings, args.symbol, side,
                                           args.lots, args.reason,
                                           stop_loss=args.sl, take_profit=args.tp,
                                           no_exits=args.no_exits))
        elif args.trade_command == "close":
            asyncio.run(trading.close_trade(settings, args.position_id))
        elif args.trade_command == "positions":
            asyncio.run(trading.list_positions(settings))
        return

    # default: runner service
    from .runner import Runner  # lazy: may pull in the MetaApi SDK
    supabase = SupabaseClient(
        settings["supabase"]["url"],
        settings["supabase"]["service_role_key"],
    )
    interval = getattr(args, "interval", None) or settings["bot"]["heartbeat_interval_seconds"]
    asyncio.run(Runner(supabase, settings, interval).run())


if __name__ == "__main__":
    main()
