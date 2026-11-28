# Copy this template

`pre_registered_experiment.py` is a standalone experiment-setup plan. Copy the file, fill in the hypothesis, the success event (`metric_event`), and a stable identifier prefix, then run `validate_plan` (or `python3 templates/pre_registered_experiment.py`) before you send any traffic.

It does not talk to Flagsmith on import and does not print secrets. A random id per request can look like a healthy split with meaningless results. A metric that does not match the hypothesis is the same class of mistake TieGuard flags as metric/goal mismatch.

The example uses `checkout_completed` as the pre-registered success event and `visitor-` as a persisted-id prefix. Those names are illustrations, not live Flagsmith writes and not real users.
