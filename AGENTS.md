# telegram-modbot: rules for people and agents

## Delivery

- `master` changes only through a pull request with green CI. Never push to `master` directly
  (`git config core.hooksPath .githooks` enables the guard; the repository has no server rule).
- Conventional Commits.
- Before a pull request: `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy`,
  `uv run pytest`. New or changed lines need 80% test coverage (CI gate).
- Dependencies are exact pins plus `uv.lock`. Shared libraries follow the central version policy;
  CI rejects a different version.

## Layout

- `src/telegram_modbot/` is the L3 package: `infrastructure/` (database, state, paths, nudenet,
  Telegram client, observability), `modules/{scam,moderation,analytics}/` (`domain` imports no
  framework; `application` uses `domain` and `infrastructure`), `presentation/bot/` (filters and
  handlers), `runtime/` (startup and monitoring wiring), `i18n/` (Fluent catalogues).
- `main.py` is a thin entry point for Procfile, nixpacks and `modbot.service`; keep it that way.
- Texts live in `i18n/locales/{uz,ru,en}/*.ftl`: every key in all three, same variables.

## Data and behaviour

- Settings are stored in SQLite (`MOD_DB`); environment variables give only the first values.
- Never add a feature that is not in the code: this file and the README describe what exists.
- Tests: `tests/unit/` (single modules), `tests/characterization/` (moderation flow with a fake
  Telegram client; runs against the legacy file with `MODBOT_TARGET=legacy`).

## Safety

- Never commit `.env`, session strings or plain secrets. Encrypted files go in `secrets/` as
  `*.enc.*` (sops, `.sops.yaml` holds the shared public key).
- Never log or report tokens, passwords, session strings or private messages. Sentry and
  Healthchecks receive no message text and no user ids.
