"""限时单会话试点：只读本地脱敏快照，不调用或控制 pi。"""
import json
import time

from tower_app import local_config
from tower_plugins.forecast.observer_estimate import RANGES


def read_trial():
    path = local_config.env_file().with_name('observer-pi.json')
    try:
        with path.open('rb') as stream:
            data = json.loads(stream.read(2049))
        if isinstance(data, dict) and 0 < data['until'] - time.time() <= 8 * 3600:
            return data
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return {}


def estimate(trial, sample):
    if sample and sample.turn and trial.get('turn') == [sample.turn[0], sample.turn[2]]:
        stamp, percent, eta = trial.get('at'), trial.get('percent'), trial.get('eta')
        if (type(stamp) in (int, float) and 0 <= time.time() - stamp < 125
                and type(percent) is int and 0 <= percent < 100):
            return percent, eta if eta in RANGES else '', ''
    return None, '', '空心环'
