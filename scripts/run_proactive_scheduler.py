"""Run exactly one background proactive evaluation process."""
import logging
import signal

from backend.agent.scheduler import ProactiveRunner


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    runner = ProactiveRunner()
    signal.signal(signal.SIGTERM, lambda *_: runner.stop())
    signal.signal(signal.SIGINT, lambda *_: runner.stop())
    try:
        runner.run_forever()
    except KeyboardInterrupt:
        runner.stop()


if __name__ == "__main__":
    main()
