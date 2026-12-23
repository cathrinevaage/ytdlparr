"""ytdlparr's own pages in the web UI: the queue, history and settings."""

import re
import time
from datetime import datetime

from flask import abort, redirect, render_template, request, url_for

from . import jobs
from .windows import DAYS, is_open, next_opening

MENU = [
    ("web.queue", "Queue"),
    ("web.history", "History"),
    ("web.options", "Settings"),
    ("web.notifications", "Notifications"),
]
SIZE = re.compile(r"\d+(\.\d+)?[KMGT]?", re.IGNORECASE)
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def build(settings, store, pipeline, worker):
    config = settings.config

    def rows():
        return [describe(job, config, worker) for job in store.active()]

    def add_pages(pages):
        pages.add_app_template_filter(size)
        pages.add_app_template_filter(duration)
        pages.add_app_template_filter(moment)

        @pages.get("/queue")
        def queue():
            # The page asks for the rows alone to refresh itself.
            template = "queue_rows.html" if "rows" in request.args else "queue.html"

            return render_template(template, rows=rows(), worker=worker)

        @pages.post("/queue/pause")
        def pause():
            worker.pause("by hand, in the web UI")

            return redirect(url_for("web.queue"))

        @pages.post("/queue/resume")
        def resume():
            worker.resume()

            return redirect(url_for("web.queue"))

        @pages.post("/queue/<job_id>/cancel")
        def cancel(job_id):
            job = store.get(job_id)

            # It may have finished since the page was drawn.
            if job is not None and can_cancel(job):
                pipeline.drop(job)

            return redirect(url_for("web.queue"))

        @pages.get("/history")
        def history():
            return render_template("history.html", jobs=store.finished())

        @pages.post("/history/<job_id>/retry")
        def retry(job_id):
            job = store.get(job_id)

            if job is None or job.state != jobs.FAILED:
                abort(404)

            # Under a new id: Sonarr has given up on the old one.
            store.add(jobs.Job(
                id=jobs.new_id(), name=job.name, category=job.category,
                spec=job.spec, priority=job.priority,
            ))

            return redirect(url_for("web.queue"))

        @pages.route("/settings", methods=["GET", "POST"])
        def options():
            values = {
                section: dict(config[section])
                for section in ("limits", "disk", "schedule", "history")
            }
            problems, message = [], None

            if request.method == "POST":
                changes, problems = read_options(request.form)

                if problems:
                    values = {
                        section: {**values[section], **changes[section]}
                        for section in values
                    }
                else:
                    for section, changed in changes.items():
                        settings.save(section, changed)

                    worker.fit_downloads()
                    store.trim(config["history"]["keep_jobs"])
                    values = config
                    message = "Saved."

            return render_template(
                "options.html", values=values, days=DAYS,
                problems=problems, message=message,
            )

    return add_pages


def can_cancel(job):
    return job.is_active() and job.state != jobs.MOVING


def describe(job, config, worker):
    """What a job is doing, or what it waits for."""
    return {
        "job": job,
        "status": status(job, config, worker),
        "can_cancel": can_cancel(job),
        "percent": (
            min(100, 100 * job.bytes_done / job.bytes_total)
            if job.bytes_total else None
        ),
    }


def status(job, config, worker):
    schedule = config["schedule"]

    def opening(which):
        opens = next_opening(schedule[which], schedule["timezone"])

        return f" until {opens:%a %H:%M}" if opens else ""

    def is_closed(which):
        return not job.is_force() and not is_open(
            schedule[which], schedule["timezone"]
        )

    if job.state == jobs.DOWNLOADING:
        return "Downloading"

    if job.state == jobs.POSTPROCESSING:
        return "Putting the file together"

    if job.state == jobs.MOVING:
        return "Moving to the library"

    if job.state == jobs.WAITING_TO_MOVE:
        if is_closed("move"):
            return "Downloaded, waiting to be moved" + opening("move")

        return "Downloaded, about to be moved"

    if job.attempts and job.added > time.time():
        return f"Trying again at {moment(job.added, '%H:%M:%S')}"

    if worker.paused and not job.is_force():
        return "Paused"

    if is_closed("download"):
        return "Waiting" + opening("download")

    return "Next in line"


def read_options(form):
    """The settings in the form, by section, and what is wrong."""
    problems = []

    def number(field, label, least):
        text = form.get(field, "").strip()

        if text.isdecimal() and int(text) >= least:
            return int(text)

        problems.append(f"{label} must be a whole number, {least} or more.")

        return text

    def amount(field, label, optional=False):
        text = form.get(field, "").strip().upper().removesuffix("B")

        if not SIZE.fullmatch(text) and not (optional and not text):
            problems.append(f"{label} must be a size such as 5M or 20G.")

        return text

    changes = {
        "limits": {
            "max_concurrent": number("max_concurrent", "Downloads at once", 1),
            "rate_limit": amount("rate_limit", "The speed limit", optional=True),
            "retries": number("retries", "Attempts", 1),
            "retry_backoff": number("retry_backoff", "The first wait", 0),
            "pause_downloads_during_postprocess": "pause_downloads" in form,
        },
        "disk": {
            "min_free_incomplete": amount("min_free_incomplete", "Free space while downloading"),
            "min_free_complete": amount("min_free_complete", "Free space in the library"),
            "on_low_space": "pause" if form.get("on_low_space") == "pause" else "fail",
        },
        "schedule": {
            which: read_windows(form, which, problems) for which in ("download", "move")
        },
        "history": {"keep_jobs": number("keep_jobs", "Jobs in history", 1)},
    }

    return changes, problems


def read_windows(form, which, problems):
    """Rows are numbered, with gaps where one was removed."""
    numbers = sorted({
        int(found.group(1))
        for field in form
        if (found := re.fullmatch(rf"{which}-(\d+)-from", field))
    })
    windows = [
        {
            "days": [
                day for day in DAYS if day in form.getlist(f"{which}-{number}-day")
            ],
            "from": form.get(f"{which}-{number}-from", ""),
            # A time field has no 24:00.
            "to": form.get(f"{which}-{number}-to", "").replace("00:00", "24:00"),
        }
        for number in numbers
    ]

    if any(not window["days"] for window in windows):
        problems.append("Choose at least one day for every time window.")

    if any(
        not CLOCK.fullmatch(window["from"])
        or not (CLOCK.fullmatch(window["to"]) or window["to"] == "24:00")
        for window in windows
    ):
        problems.append("Every time window needs a start and an end.")
    elif any(window["from"] == window["to"] for window in windows):
        problems.append("A time window cannot start and end at the same time.")

    return windows


def size(count):
    """1536 -> "1.5 KB"."""
    for unit in ("B", "KB", "MB", "GB"):
        if count < 1024:
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.1f} {unit}"

        count /= 1024

    return f"{count:.1f} TB"


def duration(seconds):
    minutes, rest = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)

    if hours:
        return f"{hours} h {minutes} min"

    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def moment(timestamp, form="%d %b %H:%M"):
    return datetime.fromtimestamp(timestamp).strftime(form)
