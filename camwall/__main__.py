"""Application entry point, including the frozen decoder subprocess."""
import sys

def main():
    if sys.argv[1:] == ["--dvrip-worker"]:
        from camwall.dvrip_worker import run
        return run()
    from camwall.app import main as gui_main
    return gui_main()

if __name__ == "__main__":
    raise SystemExit(main())
