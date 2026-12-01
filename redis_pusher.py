import copy
import json
import logging
import time

from extra_solar import ExtraSolar, STATE_FILE
from read_handler_interface import ReadHandlerInterface
from redis_queue import RedisQueue


class RedisPusher(ReadHandlerInterface):
    def __init__(self, logger: logging.Logger, queue_names, max_queue_sizes=None):
        self.redis_queues = []
        # Per portal name; None or missing means unlimited
        self.max_queue_sizes = {f'queue:normal_{name}': size for name, size in (max_queue_sizes or {}).items()}

        for queue_name in queue_names:
            self.redis_queues.append(RedisQueue(f'normal_{queue_name}'))

        self.logger: logging.Logger = logger
        self.last_run = None
        self.extra_solar = ExtraSolar(STATE_FILE, logger)

    def handle_read(self, data: dict) -> None:
        energy_data = copy.deepcopy(data)
        energy_data.pop('allSolar')
        self.extra_solar.add_to(energy_data)

        for redis_queue in self.redis_queues:
            try:
                redis_queue.put(json.dumps(energy_data), self.max_queue_sizes.get(redis_queue.key))
            except Exception as e:
                self.logger.error(f'Failed to put data in redis queue ({redis_queue.key})', exc_info=e)

        self.last_run = time.time()

    def get_name(self) -> str:
        return 'RedisPusher'

    def seconds_since_last_run_time(self) -> float:
        if self.last_run is None:
            return None

        return time.time() - self.last_run
