"""Opt-in, bounded, aggregate diagnostics; no request data is retained."""
import asyncio
import json
import logging
import math
import os
import time
from collections import deque
from contextlib import contextmanager

METRICS = frozenset({
    'loop_lag', 'ws_accept', 'ws_admission_db', 'ws_roster',
    'ws_snapshot', 'ws_entry_to_ready', 'ws_returning_entry_to_ready',
    'questions_db', 'answer_commit', 'answer_publish',
    'broadcast_roster', 'broadcast_answer_count', 'broadcast_other',
    'advance_request_db', 'advance_prepare_db', 'advance_question_ws',
    'advance_final_ws',
})


class PerfTelemetry:
    def __init__(self, enabled=False, capacity=4096):
        self.enabled = enabled
        self.capacity = capacity
        self.samples = {}
        self.counts = {}
        self.task = None

    def observe(self, metric, seconds):
        if not self.enabled or metric not in METRICS:
            return
        if not math.isfinite(seconds) or seconds < 0:
            return
        if metric not in self.samples:
            self.samples[metric] = deque(maxlen=self.capacity)
        self.samples[metric].append(seconds * 1000)
        self.counts[metric] = self.counts.get(metric, 0) + 1

    @contextmanager
    def measure(self, metric):
        if not self.enabled:
            yield
            return
        started = time.perf_counter()
        try:
            yield
        finally:
            self.observe(metric, time.perf_counter() - started)

    def drain(self):
        result = {}
        for metric, samples in self.samples.items():
            values = sorted(samples)
            if values:
                result[metric] = {
                    'count': self.counts[metric],
                    'sampled': len(values),
                    'p50_ms': round(values[math.ceil(len(values) * .50) - 1], 2),
                    'p95_ms': round(values[math.ceil(len(values) * .95) - 1], 2),
                    'max_ms': round(values[-1], 2),
                }
        self.samples.clear()
        self.counts.clear()
        return result

    async def run(self):
        loop = asyncio.get_running_loop()
        last_report = loop.time()
        while True:
            target = loop.time() + .05
            await asyncio.sleep(.05)
            now = loop.time()
            self.observe('loop_lag', max(0, now - target))
            if now - last_report >= 10:
                report = self.drain()
                if report:
                    logging.getLogger('uvicorn.error').info(
                        'QB_RCA03 %s', json.dumps(report, separators=(',', ':')))
                last_report = now

    def start(self):
        if self.enabled and self.task is None:
            self.task = asyncio.create_task(self.run())

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None


telemetry = PerfTelemetry(enabled=os.getenv('QB_RCA03_TELEMETRY', '0') == '1')
