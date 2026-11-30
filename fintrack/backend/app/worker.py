"""Фоновый процесс уведомлений: `python -m app.worker`. Раз в минуту проверяет, что пора отправить."""
import logging
import signal
import time

from app.bot.telegram import get_telegram
from app.db import get_session
from app.services import notifications

log = logging.getLogger("fintrack.worker")
_stop = False


def _handle(*_):
    global _stop
    _stop = True


def main(interval: int = 60) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    log.info("worker started")
    while not _stop:
        gen = get_session()
        db = next(gen)
        try:
            sent = notifications.run_scheduled(db, get_telegram())
            if sent:
                log.info("sent: %s", ", ".join(sent))
        except Exception as e:
            db.rollback()
            log.error("scheduled run failed: %s", type(e).__name__)
        finally:
            gen.close()
        for _ in range(interval):
            if _stop:
                break
            time.sleep(1)


if __name__ == "__main__":
    main()
