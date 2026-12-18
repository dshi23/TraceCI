"""Entry point for the optional external worker process."""
import signal

from dotenv import load_dotenv

from .broker import Consumer
from .config import ROOT, Settings
from .db import Store


def main():
    load_dotenv(ROOT / '.env')
    settings = Settings.from_env()
    if not settings.redis_url:
        raise SystemExit('Set TRACE_DATABASE_URL and TRACE_REDIS_URL before starting a worker.')
    store = Store(settings.data_dir / 'traceci.db', settings.database_url)
    consumer = Consumer(store, settings)

    def stop(*_):
        consumer.worker.stop.set()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    print(f'Listening for TraceCI jobs on {settings.queue_name}.', flush=True)
    consumer.run()


if __name__ == '__main__':
    main()
