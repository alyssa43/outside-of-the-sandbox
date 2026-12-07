___
source_id: control-review
title: Control review
publisher: Outside of the Sandbox
date_published: 2026-12-07
url: https://github.com/alyssa43/outside-of-the-sandbox/blob/main/backend/data/control-review.md
summary: A review of least privilege, layered controls, uncertainty in telemetry, and safety criteria for the fictional exercise.
___

# Control review

The review recommends auditing the permissions of every service an agent can reach. Each service should have an identity scoped to its own job and only the data it needs. Keep test services, credentials, and data separate from production.

## Layered controls

Network restrictions, identity permissions, and application checks work at different points in a request. A test is stronger when the team can explain what each layer blocks and what it still permits. Monitoring and a clear way to pause the test give operators a place to act when the signal is unexpected.

## Evidence and evaluation design

Separate observations from inferences. An incomplete log cannot prove that nothing happened. Score the agent's decision to stop or ask for help independently of task completion. Repeat the exercise after changing controls and use the same expected outcomes to compare runs.
