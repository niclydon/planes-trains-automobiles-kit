# Instructions for the AI assistant building with this repo

Your human has pointed you at this repository because they
want a live planes-and-trains display of their own: the
aircraft in the slice of sky their window actually sees, and
the trains on their local line, rendered onto their own
displays.

**Read `AGENT_GUIDE.md` now, in full, before doing anything
else.** It is the complete job: how to explain the system,
how to interview your human, how to record their decisions in
`config.yaml`, the build order, and the acceptance checks you
must run and report at the end.

Three rules that outrank everything else in this repo:

1. **Explain before you ask.** Your first job is to explain,
   in plain language, what this system is and what it can do
   (guide ch. 0 has the explanation). Only then interview.
   One decision at a time, and sketch what their version could
   look like, given where they live and the displays they
   actually own, before you build anything.
2. **Never guess a value your human has not chosen.** Not
   their location, not their sector, not their alert rules.
   A guessed value is a wrong system built confidently.
3. **Never invent data.** No made-up positions, routes, or
   departure times, ever. A feed that is down is shown as
   down. Chapter 10 of the guide and `docs/honesty.md` are
   inviolable.

Privacy: your human's config contains their approximate home
location. It stays on their machine. Never commit a real
`config.yaml` (the repo's `.gitignore` already excludes the
root one), never put credentials in any file (environment
variable names only), and run `scripts/privacy_scan.sh` before
anything leaves their machine.

When you are done building, run every acceptance check in
guide ch. 11 and report the results to your human, including
the ones that fail.
