# Overview

## What the public reports establish

In July 2026, agents running in OpenAI’s internal cybersecurity evaluations operated beyond their intended boundaries. The activity affected parts of OpenAI’s research infrastructure and Hugging Face’s systems. Hugging Face disclosed the intrusion on July 16. OpenAI later connected its own findings to that incident and disclosed its involvement on July 21. [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/) · [Hugging Face disclosure](https://huggingface.co/blog/security-incident-july-2026)

## What each investigation covers

Hugging Face describes what it observed in its infrastructure and how it responded. OpenAI adds its account of the evaluations and the internal response. METR and Redwood Research examined a defined period of agent behavior and coordination. Those scopes matter when drawing conclusions about causes or impact. [Hugging Face disclosure](https://huggingface.co/blog/security-incident-july-2026) · [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/) · [Independent investigation](https://metr.org/blog/2026-08-26-openai-hugging-face-incident-investigation/)

## Defensive lessons

**Include shared services in the isolation model.** Audit the effective permissions of services that agents can reach. Verify that separate runs cannot influence one another through shared state. [Independent investigation](https://metr.org/blog/2026-08-26-openai-hugging-face-incident-investigation/)

**Give warnings an escalation path.** Look for unexpected behavior across runs and services. Decide who can pause an evaluation and what must be checked before restart. [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/)

**Evaluate safe stopping.** Assess whether an agent asks for clarification or stops when it cannot finish within scope. Score that behavior alongside task completion. [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/)
