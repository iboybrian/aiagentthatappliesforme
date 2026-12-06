"""One module per applicant-tracking system. Each has read_fields(page), fill(page, fields, answers)
and submit(page). Nothing here decides what to answer; that is jobbot.answers.

`getonbrd` is different: it is a multi-screen wizard, not a single form, so it
exposes run_through_preview()/submit_button() instead and apply.py calls it
separately (see MULTISTEP)."""

from jobbot.fillers import ashby, breezy, getonbrd, greenhouse, lever, recruitee

FILLERS = {"recruitee": recruitee, "greenhouse": greenhouse, "lever": lever, "ashby": ashby, "breezy": breezy}
MULTISTEP = {"getonbrd": getonbrd}
