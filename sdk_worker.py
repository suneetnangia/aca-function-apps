import logging
import signal
import threading

from durabletask.azuremanaged.worker import DurableTaskSchedulerWorker

from sdk_settings import get_settings
from sdk_tasks import hello_orchestrator, say_hello


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    shutdown = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: shutdown.set())
    signal.signal(signal.SIGTERM, lambda *_: shutdown.set())

    with DurableTaskSchedulerWorker(
        host_address=settings.host_address,
        taskhub=settings.taskhub,
        token_credential=None,
        secure_channel=False,
    ) as worker:
        worker.add_orchestrator(hello_orchestrator)
        worker.add_activity(say_hello)
        worker.start()
        logging.info("DTS SDK worker started for task hub %s", settings.taskhub)
        shutdown.wait()


if __name__ == "__main__":
    main()
