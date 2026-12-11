# FINALIZE: what is left for the owner

Everything below needs your accounts, your credentials or your judgement, so it was not done for
you. Run the commands from the repository root, in order.

## 0. Known gaps from the build (read first)

1. **`env.example` -> `.env.example`.** The build environment refused to create any file whose
   name starts with `.env`. Rename it (the README and `.gitignore` assume the dotted name):
   ```bash
   git mv env.example .env.example
   ```
2. **Lockfiles were not generated against the public registries.** The build machine could only
   reach an internal mirror, so `uv.lock` and `package-lock.json` were rewritten to the public
   hosts (`pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`) by a mechanical URL
   substitution; the content hashes are untouched. Regenerate and confirm the diff is only noise,
   then re-run the tests:
   ```bash
   uv lock && npm install --package-lock-only
   git diff --stat uv.lock package-lock.json
   ```
3. **CI was written, not run** (`.github/workflows/ci.yml`). The first push is its first run.
4. **The live Brave smoke tests were never run** (no API key, no network on the build machine).
   Fixtures are hand-built from Brave's documented response shape. Run both live tests once with
   your key and eyeball the result; in particular check that news results map as you expect:
   ```bash
   BRAVE_SEARCH_API_KEY=... uv run pytest python/client/client_tests/test_live.py -q
   BRAVE_SEARCH_API_KEY=... npx vitest run --root typescript/client test/client.test.ts
   ```
5. **Git author.** Commits were made with the repo-local identity
   `rendord <rendord@users.noreply.github.com>` so no work e-mail address lands in a public
   history. Check `git log --format='%an <%ae>'`. To use a different identity, set
   `user.name`/`user.email` locally and run
   `git rebase -r --root --exec 'git commit --amend --no-edit --reset-author'`.
6. **Node and Python floors.** The TypeScript server needs Node >= 22.13 (`node:sqlite`); the
   brief suggested >= 20. See `docs/decisions.md`.

## 1. Review checklist

- [ ] `README.md` reads right.
- [ ] `docs/decisions.md`: skim the *(deviation)* and *(gap-fill)* items.
- [ ] `LICENSE` is MIT, "rendord"; package metadata and URLs say `rendord`.
- [ ] No secrets: `git grep -n 'BSA'` shows only obvious test placeholders.
- [ ] `make bootstrap && make check && make test` is green on your machine.
- [ ] Optional: `make codegen-check` (regenerates bindings and fails on any diff).
- [ ] Package names are free: `pip index versions lionsearch`, `pip index versions lionsearch-mcp`,
      `npm view @rendord/lionsearch`, `npm view @rendord/lionsearch-mcp` (404 = free).

## 2. Create the GitHub repository

```bash
gh auth status
gh repo create rendord/lionsearch --public \
  --description "Brave Search for agents: protobuf schema, Python and TypeScript clients, MCP servers with SQLite" \
  --source . --remote origin
```

## 3. Push

```bash
git push -u origin main
gh run watch
```

Fix anything that only shows up on Linux or on the older Python/Node versions before publishing.

## 4. Optional: repository secret for the live smoke test

```bash
gh secret set BRAVE_SEARCH_API_KEY --repo rendord/lionsearch      # paste the key when prompted
```

With the secret present the opt-in live tests run in CI; without it they are skipped. Use a key
with a small quota; secrets are not exposed to pull requests from forks.

## 5. Publish to PyPI

One-time setup:

1. Create an account at https://pypi.org/account/register/ and enable 2FA.
2. For the first upload create an API token at https://pypi.org/manage/account/token/ (scope: entire
   account). Afterwards add a **trusted publisher** per project (owner `rendord`, repo
   `lionsearch`) and delete the account-wide token.

Build and publish, client first (the server depends on it):

```bash
mkdir -p dist-py
uv build --package lionsearch --out-dir dist-py
uv build --package lionsearch-mcp --out-dir dist-py
uvx twine check dist-py/*
uv publish --token "$PYPI_TOKEN" dist-py/lionsearch-0.1.0*
uv publish --token "$PYPI_TOKEN" dist-py/lionsearch_mcp-0.1.0*
```

Try TestPyPI first if you like (`--publish-url https://test.pypi.org/legacy/`). Verify:

```bash
uvx --refresh lionsearch-mcp stats --db /tmp/none.sqlite   # errors about the missing database: the binary starts
```

## 6. Publish to npm

One-time setup:

1. Create an account at https://www.npmjs.com/signup and enable 2FA.
2. The `@rendord` scope is your username scope and exists automatically. (If you prefer an
   organisation, create it at https://www.npmjs.com/org/create with the same name.)
3. `npm login`.

Build, check and publish, client first:

```bash
npm ci
npm run build --workspaces
npm test --workspaces
npm pack --dry-run --workspace typescript/client
npm pack --dry-run --workspace typescript/mcp
npm publish --workspace typescript/client --access public
npm publish --workspace typescript/mcp --access public
```

Verify: `npx -y @rendord/lionsearch-mcp stats --db /tmp/none.sqlite` (errors about the missing
database, which proves the binary starts).

Tag the release:

```bash
git tag v0.1.0
git push origin v0.1.0
gh release create v0.1.0 --generate-notes
```

## 7. Add the server to Pi and Claude Code

Store the key in the Keychain once (the command prompts for it without echoing):

```bash
security add-generic-password -s lionsearch-brave-api-key -a "$USER" -w
```

Install the wrapper somewhere stable (or point at your checkout):

```bash
install -m 755 scripts/with-keychain-key ~/.local/bin/with-keychain-key
```

**Pi**

```bash
pi mcp add lionsearch -- ~/.local/bin/with-keychain-key -- uvx lionsearch-mcp
pi mcp list            # should show lionsearch with 6 tools
```

Or edit `~/.pi/agent/mcp.json` (see the README), then `/reload` in a running session.

**Claude Code**

```bash
claude mcp add lionsearch -- ~/.local/bin/with-keychain-key -- uvx lionsearch-mcp
claude mcp list
```

Use `npx -y @rendord/lionsearch-mcp` instead of `uvx lionsearch-mcp` for the TypeScript build.
Both builds can share one database; set the same `LIONSEARCH_DB_PATH` in each entry to be explicit.

Smoke test from inside the agent: ask it to run `search`, then `list_searches`; later run
`lionsearch-mcp stats` in a terminal.
