"""One module per applicant-tracking system. Each has read_fields(page), fill(page, fields, answers)
and submit(page). Nothing here decides what to answer; that is jobbot.answers."""

from jobbot.fillers import recruitee

FILLERS = {"recruitee": recruitee}
