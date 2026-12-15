"""Request pacing and rate-limit retry for AI batch reviews (proofreading, spellcheck)."""

from .i18n import tr
import re
import time

MAX_RATE_LIMIT_RETRIES = 4
MAX_RETRY_DELAY = 90.0


class StopRequested(Exception):
    pass


def is_rate_limit_error(exc):
    if getattr(exc, "status_code", None) == 429 or getattr(exc, "code", None) == 429:
        return True
    text = str(exc).lower()
    return any(
        marker in text
        for marker in ("429", "rate limit", "rate_limit", "resource_exhausted", "resource has been exhausted", "quota")
    )


def is_daily_quota_error(exc):
    """Quotas that reset per day or never (retrying within the session cannot help)."""
    text = str(exc).lower()
    return any(
        marker in text
        for marker in ("perday", "per day", "per_day", "insufficient_quota", "billing")
    )


def retry_delay_seconds(exc, default):
    """Provider's retry hint ("retry in 24.5s" / "retry_delay { seconds: 24 }") plus a margin."""
    text = str(exc)
    match = re.search(r"retry(?:ing)?\s+in\s+([\d.]+)\s*s", text, re.IGNORECASE)
    if not match:
        match = re.search(r"retry_delay\s*\{\s*seconds:\s*(\d+)", text, re.IGNORECASE)
    hinted = float(match.group(1)) + 1.0 if match else 0.0
    return min(MAX_RETRY_DELAY, max(float(default), hinted))


class RequestPacer:
    """Keeps request start times at least 60/rpm seconds apart (rpm <= 0 disables pacing)."""

    def __init__(self, rpm, clock=time.monotonic):
        self.clock = clock
        self.rpm = int(rpm)
        self._next_allowed = 0.0

    @property
    def interval(self):
        return 60.0 / self.rpm if self.rpm > 0 else 0.0

    def seconds_until_ready(self):
        return max(0.0, self._next_allowed - self.clock())

    def mark_started(self):
        self._next_allowed = self.clock() + self.interval

    def defer(self, seconds):
        self._next_allowed = max(self._next_allowed, self.clock() + float(seconds))


class PacedRun:
    def __init__(self):
        self.results = {}
        self.error = None
        self.stopped = False


def run_paced_batches(items, batch_size, run_batch, pacer, wait, on_status, should_stop,
                      max_retries=MAX_RATE_LIMIT_RETRIES):
    """Run `run_batch` over chunks of `items`, pacing starts and retrying rate-limit errors.

    Finished batches are always kept in `PacedRun.results`, even when a later one fails or the user stops.
    """
    run = PacedRun()
    batch_size = max(1, int(batch_size))
    total = len(items)
    for start in range(0, total, batch_size):
        batch = items[start:start + batch_size]
        retries = 0
        while True:
            if should_stop():
                run.stopped = True
                return run
            delay = pacer.seconds_until_ready()
            if delay > 0:
                wait(delay, tr("Chờ {{s}}s để giữ giới hạn {0} request/phút ({1}/{2} xong)...").format(pacer.rpm, start, total))
                if should_stop():
                    run.stopped = True
                    return run
            on_status(tr("Đang soát {0}/{1}...").format(min(start + len(batch), total), total))
            pacer.mark_started()
            try:
                run.results.update(run_batch(batch))
                break
            except Exception as exc:  # noqa: BLE001 - reported through PacedRun.error
                if retries < max_retries and is_rate_limit_error(exc) and not is_daily_quota_error(exc):
                    retries += 1
                    pause = retry_delay_seconds(exc, pacer.interval)
                    pacer.defer(pause)
                    on_status(tr("Bị giới hạn tốc độ, thử lại lần {0}/{1}...").format(retries, max_retries))
                    continue
                run.error = exc
                return run
    return run
