"""Start separately: python -m platform_app.worker. No API request runs a model."""
import argparse
import time
from .store import Store
from .runtime import process


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    store = Store()
    from .recovery import worker_lock, mark_interrupted
    try:
        with worker_lock(store):
            mark_interrupted(store)
            while True:
                run = store.claim()
                if run:
                    process(store, run)
                if args.once:
                    break
                if not run:
                    time.sleep(.5)
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    main()
