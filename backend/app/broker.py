"""Redis transports only investigation IDs. PostgreSQL owns job state and recovery."""
import logging
import threading
import time
import uuid

import psycopg
import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from .agent import Worker

log = logging.getLogger(__name__)
HEARTBEAT_TTL = 15


class Broker:
    def __init__(self, settings):
        self.client = redis.Redis.from_url(
            settings.redis_url, decode_responses=True, socket_timeout=3,
            socket_connect_timeout=2, retry=Retry(NoBackoff(), 0))
        self.ready = settings.queue_name + ':ready'
        self.workers = settings.queue_name + ':workers'

    def publish(self, pending):
        if pending:
            self.client.zadd(self.ready, pending, nx=True)

    def take(self, timeout=1):
        result = self.client.bzpopmin(self.ready, timeout=timeout)
        return result[1] if result else None

    def heartbeat(self, member):
        now = time.time()
        with self.client.pipeline() as pipe:
            pipe.zremrangebyscore(self.workers, '-inf', now - HEARTBEAT_TTL)
            pipe.zadd(self.workers, {member: now})
            pipe.expire(self.workers, HEARTBEAT_TTL)
            pipe.execute()


class Dispatcher:
    """Wake on inserts, then reconcile periodically even if a publish was lost."""

    def __init__(self, store, settings):
        self.store = store
        self.broker = Broker(settings)
        self.stop = threading.Event()
        self.wakeup = threading.Event()
        self.thread = threading.Thread(target=self.loop, name='traceci-dispatch', daemon=True)

    def start(self):
        self.thread.start()

    def shutdown(self):
        self.stop.set()
        self.wakeup.set()
        self.thread.join(timeout=10)
        self.broker.client.close()

    def alive(self):
        try:
            return self.thread.is_alive() and bool(self.broker.client.zcount(
                self.broker.workers, time.time() - HEARTBEAT_TTL, '+inf'))
        except redis.RedisError:
            return False

    def reconcile(self):
        self.store.recover()
        self.broker.publish(self.store.pending())

    def loop(self):
        while not self.stop.is_set():
            self.wakeup.clear()
            try:
                self.reconcile()
            except (redis.RedisError, psycopg.Error):
                log.warning('Queue sync failed. Retrying from persisted investigations.')
            self.wakeup.wait(4)


class Consumer:
    """One job at a time per process. Multiple consumers may share a queue."""

    def __init__(self, store, settings):
        self.broker = Broker(settings)
        self.worker = Worker(store, settings)
        self.member = uuid.uuid4().hex

    def heartbeat(self):
        while not self.worker.stop.is_set():
            try:
                self.broker.heartbeat(self.member)
            except redis.RedisError:
                log.warning('Worker heartbeat unavailable.')
            self.worker.stop.wait(4)

    def consume(self, timeout=1):
        identifier = self.broker.take(timeout)
        if identifier is None or self.worker.stop.is_set():
            return
        with self.worker.store.owned_job(identifier) as item:
            if item:
                self.worker.investigate(item)

    def run(self):
        pulse = threading.Thread(target=self.heartbeat, daemon=True)
        pulse.start()
        try:
            while not self.worker.stop.is_set():
                try:
                    self.consume()
                except (redis.RedisError, psycopg.Error):
                    log.warning('Worker lost a database or queue connection. Retrying.')
                    self.worker.stop.wait(2)
        finally:
            self.worker.stop.set()
            pulse.join(timeout=6)
            try:
                self.broker.client.zrem(self.broker.workers, self.member)
            except redis.RedisError:
                pass  # The heartbeat expires automatically.
            self.broker.client.close()
