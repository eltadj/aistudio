"""What the studio learns from the decisions of a person (docs/plan.md 15; ADR 0019).

calibration.py  how sure to be of a clip, from the clips kept and refused so far (M9-05)
outcomes.py     what came of each clip, read from the decisions
identity_head.py  telling the characters of a universe apart (M9-04)
heads.py        what that needs from the database, and when it is learned again
references.py   which images go with a clip, tried on half of them first (M9-06)
canaries.py     every video model filmed on the same few shots (M9-07)
router.py       which model films a clip
service.py      what the night learns, and what the page « Qualité » shows

Nothing here writes canon, approves anything or changes a decision already taken.
"""
