import argparse
import sys


def main() -> int:
    # COM threads Glowbeat starts (audio, Apple Music window) use the multithreaded apartment
    sys.coinit_flags = 0
    ap = argparse.ArgumentParser(prog="glowbeat", description="Ambient edge light that follows your music.")
    ap.add_argument("--demo", action="store_true", help="show the light and lyrics with fake music")
    ap.add_argument("--diagnose", action="store_true", help="print what Glowbeat can see, then exit")
    ap.add_argument("--verbose", action="store_true", help="more detail in the log")
    ap.add_argument("--selftest", metavar="FILE", help="check the install works, write a report to FILE, then exit")
    args, _extra = ap.parse_known_args()   # tolerate a stray script path from older restarts
    if args.selftest:
        from .selftest import run as selftest
        return selftest(args.selftest)

    from . import log
    log.setup(verbose=args.verbose)
    lg = log.get("main")

    def excepthook(t, v, tb):
        lg.error("unhandled error", exc_info=(t, v, tb))
    sys.excepthook = excepthook

    if args.diagnose:
        from .diagnose import run as diag
        return diag()
    from .app import run
    return run(demo=args.demo)


if __name__ == "__main__":
    sys.exit(main())
