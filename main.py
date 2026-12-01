#!/usr/bin/env python3
import os
import signal
import sys

from domoticz_pusher import DomoticzPusher
from mocker import Mocker
from mqtt_publisher import MqttPublisher
from read_handler_interface import ReadHandlerInterface
from reader import Reader
from energyportalsender import EnergyPortalSender
import threading
import json
import logging
import logging.handlers as handlers
import time
from urllib.parse import urlparse

from redis_pusher import RedisPusher


class MainEnergyReader(threading.Thread):
    def __init__(self):
        super(MainEnergyReader, self).__init__()

        self.daemon = True

        self.stop_reader_event = threading.Event()
        self.stop_sender_event = threading.Event()

        self.config = self.load_config()
        self.solar_ip = self.config["solar_ip"]
        self.solar_url = self.config["solar_url"]
        self.local = True if self.config["local"] == "true" else False
        self.debug = True if self.config["debug"] == "true" else False
        self.push_to_domoticz = True if self.valid_uri(self.config["domoticz_url"]) else False
        self.push_solar = True if self.valid_uri(self.config["solar_ip"]) else False
        self.stop = False

        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        self.rotating_file_handler = handlers.RotatingFileHandler('energy_reader.log', maxBytes=1048576, backupCount=5)
        self.rotating_file_handler.setLevel(logging.DEBUG)
        self.rotating_file_handler.setFormatter(formatter)
        self.stream_handler = logging.StreamHandler()
        self.stream_handler.setLevel(logging.DEBUG)
        self.stream_handler.setFormatter(formatter)

        self.logger = self.create_logger('main')

    @staticmethod
    def load_config():
        with open("config.json") as config_file:
            config = json.load(config_file)

        return config

    def run(self):
        energy_portal_configs = self.get_energy_portal_configs()
        redis_queue_names = list(map(lambda c: c['name'], energy_portal_configs))

        read_handlers: list[ReadHandlerInterface] = [
            RedisPusher(logger=self.create_logger('RedisPusher'), queue_names=redis_queue_names,
                        max_queue_sizes={c['name']: c.get('max_queue_size') for c in energy_portal_configs}),
        ]

        domoticz_pusher = None

        if self.push_to_domoticz:
            domoticz_pusher = DomoticzPusher(config=self.config, logger=self.create_logger('DomoticzPusher'),
                                             stop_event=self.stop_reader_event, push_solar=self.push_solar)
            domoticz_pusher.start()
            read_handlers.append(domoticz_pusher)

        self.register_mqtt_publishers(read_handlers=read_handlers)

        if self.local:
            reader = Mocker(stop_event=self.stop_reader_event, logger=self.create_logger('Mocker'),
                            read_handlers=read_handlers)
        else:
            reader = Reader(config=self.config, stop_event=self.stop_reader_event, logger=self.create_logger('Reader'),
                            read_handlers=read_handlers)

        reader.start()

        senders = self.get_senders(energy_portal_configs=energy_portal_configs)

        for sender in senders:
            sender.start()

        while not self.stop:
            stop = False

            if not reader.is_alive():
                self.logger.error('Reader thread is dead, exit application')
                stop = True

            if domoticz_pusher is not None and not domoticz_pusher.is_alive():
                self.logger.error('Domoticz pusher thread is dead, exit application')
                stop = True

            for sender in senders:
                if not sender.is_alive():
                    self.logger.error(f'Sender thread {sender.name} is dead, exit application')
                    stop = True

            if stop:
                break

            self.validate_activity(read_handlers)
            time.sleep(1)

        self.logger.info('Shutting down...')
        reader.join()

        for sender in senders:
            sender.join()

        if domoticz_pusher is not None:
            domoticz_pusher.join()

    def stop_all_threads(self):
        self.logger.info('Stopping all threads...')
        self.stop_reader_event.set()
        self.stop_sender_event.set()
        self.stop = True

    @staticmethod
    def valid_uri(x):
        try:
            result = urlparse(x)
            return all([result.scheme, result.netloc])
        except Exception:
            return False

    def create_logger(self, name):
        logger = logging.getLogger(name)

        if self.debug:
            logger.setLevel(logging.DEBUG)
        else:
            logger.setLevel(logging.INFO)

        logger.addHandler(self.rotating_file_handler)
        logger.addHandler(self.stream_handler)

        return logger

    def get_energy_portal_configs(self):
        """The enabled portals. A disabled one gets no sender and no Redis queue at all: a sender thread
        that ends at once would shut the application down, and a queue nobody reads keeps growing."""
        if 'energy_portals' not in self.config:
            return [
                {
                    'name': 'default',
                    'enabled': True,
                    'api_url': self.config['api_url'],
                    'key': self.config['key'],
                    'max_batch_size': 20,
                }
            ]

        return self.enabled_only(self.config['energy_portals'], 'Energy portal')

    def enabled_only(self, configs, kind):
        enabled = []

        for config in configs:
            if config.get('enabled', True):
                enabled.append(config)
            else:
                self.logger.info(f'{kind} {config["name"]} is disabled, skipping it')

        return enabled

    def get_senders(self, energy_portal_configs):
        senders = []

        for config in energy_portal_configs:
            sender = EnergyPortalSender(stop_event=self.stop_sender_event, config=config,
                                        logger=self.create_logger(f'EnergyPortalSender ({config["name"]})'))
            senders.append(sender)

        return senders

    def register_mqtt_publishers(self, read_handlers):
        # A disabled publisher would still be handed every reading, into a queue nobody empties
        mqtt_configs = self.enabled_only(self.config.get('mqtt', []), 'MQTT publisher')

        for config in mqtt_configs:
            publisher = MqttPublisher(stop_event=self.stop_sender_event, config=config,
                                        logger=self.create_logger(f'MQTT Publisher ({config["name"]})'))
            publisher.start()
            read_handlers.append(publisher)

    def validate_activity(self, read_handlers):
        for handler in read_handlers:
            seconds_since_last_run_time = handler.seconds_since_last_run_time()
            
            if seconds_since_last_run_time is None:
                continue
            
            if seconds_since_last_run_time > 60:
                self.logger.error(f'{handler.get_name()} has not run in the last 60 seconds. Crash to restart.')
                os._exit(1)
            
            self.logger.debug(f'{handler.get_name()} last ran {handler.seconds_since_last_run_time()} seconds ago.')

if __name__ == '__main__':
    energy_reader = MainEnergyReader()
    energy_reader.start()

    try:
        while True:
            time.sleep(1)
    finally:
        energy_reader.stop_all_threads()
        sys.exit()
