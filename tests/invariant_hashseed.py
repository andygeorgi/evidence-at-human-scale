"""One state that makes several checks list several things at once, answered in the order the checks give them and printed as JSON.

The architecture test runs this file under several values of PYTHONHASHSEED. A set of strings is iterated in an order that depends on the seed, so an answer that follows the order of a set differs from one run to
the next, and an answer that puts its items in order of their identity does not. The state has:

* four records of which two versions are current together (one LIFE008 finding for each version, and the order of the records is the order of the findings);
* a review log whose rows for the packet of the stored approval all fall outside the window of the approval, with four different reasons (ROLE004 names them all in one message);
* two inferences of the stored packet that rest on the same three origins and do not say so (COR002 names the origins in one message);
* four version names that share one place in the order (the names that take part in the ambiguity, and why);
* ten version names of which six have no number (every name takes part in the ambiguity, in the order of the names).
"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import support  # noqa: E402,F401  (puts scripts/ on the path)

import invariant_fixtures as fx  # noqa: E402
from eahs import semantics  # noqa: E402
from eahs.model import ambiguous_versions, version_problems  # noqa: E402

PACKET = ("C04", "PKT-0417", "v1")
TOO_EARLY = ("2026-11-23T14:00:00Z", "2026-11-23T13:00:00Z")      # before the as-of time of the packet that the approval rests on
TOO_LATE = ("2026-11-23T15:30:00Z", "2026-11-23T15:45:00Z")       # after the approval was issued


def state():
    scenario = fx.Scenario()
    for name in ("ANC-Q1", "ANC-Q2", "ANC-Q3", "ANC-Q4"):
        fx.node(scenario, name, "v1", kind="leaf")
        fx.node(scenario, name, "v2", kind="leaf")

    def rows(raw):
        log = raw["accountability"]["review_log"]
        template = next(row for row in log if row["packet"] == "PKT-0417 v2")
        raw["accountability"]["review_log"] = [row for row in log if row["packet"] != "PKT-0417 v2"] + [dict(template, time=when) for when in TOO_EARLY + TOO_LATE]
    scenario.registry_edit(rows)

    def share_three_origins(data):
        for index in (0, 1):
            inference = data["labeled_inferences"][index]
            reference = copy.deepcopy(inference["supporting_references"][0])
            reference.update(record_id="M3W-0417", version="v1")
            inference["supporting_references"] = [reference]
            inference["limitations"] = ["Model output; not verified against any source."]
    scenario.edit(PACKET, share_three_origins)
    return scenario.model()


def main():
    found = [[f.code, os.path.basename(f.file), f.location, f.message] for f in semantics.run_all(state())]
    names = ["v1", "v01", "v001", "v0001"]
    unnumbered = names + ["latest", "next", "draft", "final", "tip", "head"]
    print(json.dumps({"findings": found, "ambiguous": ambiguous_versions(names), "problems": version_problems(names), "unnumbered": ambiguous_versions(unnumbered)}))


if __name__ == "__main__":
    main()
