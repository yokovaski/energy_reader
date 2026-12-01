# Install energy_reader

## Clone this repo
* `cd ~ && git clone https://yokovaski@bitbucket.org/yokovaski/energy_reader.git`

## Install energy_reader
* `sudo ./install.sh`

## Configuration
* Set the parameters in config.json
* An entry in `energy_portals` or `mqtt` with `"enabled": false` is skipped entirely: no sender, queue or publisher.

### Optional settings per entry in `energy_portals`
For a portal that is allowed to be offline or misconfigured, such as a test server, without affecting the others:

| Setting | Default | Meaning |
|---|---|---|
| `max_queue_size` | unlimited | Keep only the newest N messages in this portal's Redis queues, so a portal that is down for days cannot fill the device's memory. At one reading per 15 seconds, 8640 is about 36 hours. |
| `stop_on_unauthorized` | `true` | A 401 (rejected key) stops all senders and exits. With `false`, only this portal's sender pauses for 5 minutes and retries, and the batch is kept. |

## start systemd service
* `sudo systemctl start energy-reader.service`

Check if the service is running with: `sudo systemctl status energy-reader`
## Tests
The tests use `unittest` and `unittest.mock`; hardware, Redis, MQTT and HTTP are mocked, but the packages from `requirements.txt` must be installed (use the venv).
* `python3 -m unittest discover -p 'test_*.py'`
* Coverage: `pip install coverage`, then `coverage run -m unittest discover -p 'test_*.py' && coverage report`

CI (`.github/workflows/tests.yml`) runs the tests on Python 3.7, the Pi Zero's version, for every pull request and
push to `master`, and fails below 100% line and branch coverage. `master` only accepts a PR once that check passes,
so new code needs tests that cover it. Exclude a line with `# pragma: no cover` only when it truly cannot be tested.
