---
title: "Invariant 6 · Nothing leaves machines the mathematician controls without the mathematician's explicit consent"
order: 70
---
# Invariant 6 · Nothing leaves machines the mathematician controls without the mathematician's explicit consent

Data goes to a machine the mathematician does not control only for a component the mathematician has consented to, and only while that consent stands. "The mathematician" is the person who works on the page and whose installation it is. How consent is shown, set and enforced is consent (`7-platform/consent.md`) (R-107, R-18).

## The rules

1. **Per component, for the whole installation.** Consent is given in the settings, one check-mark per component: the agents' models, speech, Mathlib search, literature search, web research, experiments, kernel checks and telemetry (R-107).
2. **At any time.** Consent can be given or withdrawn at any time. A withdrawal takes effect at the next request; a request already sent is not recalled.
3. **Without consent: on the mathematician's machines, or off.** A component without consent runs on a machine the mathematician controls, or it is off, and the page says which at the button that would use it.
4. **Consent permits; it does not require.** A component configured on a machine the mathematician controls may still be preferred for quality, speed or cost. What can be hosted on a machine the mathematician controls is hosted there in preference (R-71).
5. **Enforced where the traffic leaves.** Every endpoint states whether the mathematician controls it. The metering proxy, the egress gateway and the choice of kernel and sandbox enforce the consent. The egress gateway makes every outside request itself. Either the caller names a service and gives keywords or an identifier, and the gateway builds the request; or the caller gives a URL to a fetch route, and the gateway fetches it with one request that carries no body. At every request the gateway checks the consent, refuses addresses on the machines' own networks, controls its traffic and records the request with its whole URL (R-72).
6. **Visible and on the record.** Every outside destination is named in the status strip with its count of calls; a service's terms of use are read before it is offered; every change of consent is logged; every job's `told` record names where each of its calls went and what consent was in force.
7. **No opt-out.** No component is on where the consent file does not name it. Web research is the search for and the download of works out of copyright, the web search, the pages and the sources fetched by their URL, and the search for a theorem by its meaning (R-166). It may carry the mathematician's question.
8. **Whatever is consented:**
   - the tablet talks only to the workspace's machine;
   - the page's records stay where the workspace runs;
   - programs a model wrote have no network wherever they run, Lean included (R-63);
   - no consent changes how a mark is computed (invariant 1, invariant 2).
9. **A tier sets only the defaults**: Tier 3 none, Tier 2 models, speech, Mathlib search and literature search, Tier 1 all but telemetry and web research (`7-platform/tiers-and-install.md`). No tier turns web research on.
10. **In a hosted installation** each person is the mathematician of their own installation, and the machines are the operator's: the records stay on the operator's machine, which holds them and directs only to services the operator trusts. What the operator sees of the data and does with it is theirs to say, in a notice the welcome page shows before anything else (R-117).
11. **Money and time are not part of this invariant.** Ceilings on spending are money and storage (`6-runtime/money-and-storage.md`) (R-50, R-108).
