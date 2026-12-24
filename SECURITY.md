# Security policy

Deftfolk's promise is that agents cannot act beyond the owner's authority. A report that breaks that promise is the most valuable contribution you can make.

## Reporting a vulnerability

Please report privately through [GitHub's private vulnerability reporting](https://github.com/Deftfolk/deftfolk/security/advisories/new). Do not open a public issue.

Include what an attacker controls, the steps, and the outcome. Any of these is in scope:

- a way for anyone other than the owner, or for injected text, to start agent work, merge, push to a default branch, or make an approval count;
- a way for a low-trust persona (one that reads the web or outside input) to gain write access or reach credentials;
- secrets exposed in logs, workflow files, chat, the board or backups;
- a way around the stop switch or the spend caps;
- `deftfolk upgrade` running unreviewed code.

We aim to acknowledge reports within three working days and to agree a disclosure date with you.

## How Deftfolk is secured

The design and its residual risks are in [docs/threat-model.md](docs/threat-model.md). The decisions behind each control are in [docs/decisions.md](docs/decisions.md): D-108 (first adversarial audit), D-116, D-118, D-119, D-122, D-126 and D-128. Negative tests (NT-*) are listed in [docs/acceptance.md](docs/acceptance.md).

## Supported versions

Deftfolk is alpha. Only the latest commit on `main` is supported.
