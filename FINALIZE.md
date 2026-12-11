# FINALIZE: remaining release steps

Everything below needs your accounts, your credentials or your judgement. Run the commands from
the repository root.

## 0. Status of the build-time gaps

- [x] `env.example` renamed to `.env.example`.
- [x] CI ran green on the first push (Python 3.10/3.12/3.13, Node 22/24, codegen check).
- [x] Live Brave smoke tests passed locally and in CI.
- [x] GitHub repository created and pushed.
- Lockfiles use public registry URLs. Running `uv` against an internal mirror rewrites `uv.lock`;
  set `UV_FROZEN=1` and never commit that change (the mirror hostname must not appear in
  `git show HEAD:uv.lock`).
- Commit author is `rendord <rendord@users.noreply.github.com>` (repo-local git config).
- The TypeScript server needs Node >= 22.13 (`node:sqlite`); see `docs/decisions.md`.

## 1. Review checklist

- [ ] `README.md` and `docs/decisions.md` read right.
- [ ] `make bootstrap && make check && make test` is green on your machine.
- [ ] Package names are free: `pip index versions lionsearch`, `pip index versions lionsearch-mcp`,
      `npm view @rendord/lionsearch`, `npm view @rendord/lionsearch-mcp` (404 = free).
- [ ] Optional: repository secret `BRAVE_SEARCH_API_KEY` so CI runs the live smoke tests
      (`gh secret set BRAVE_SEARCH_API_KEY --repo rendord/lionsearch`). Five parallel jobs share
      Brave's per-second limit, so an occasional `rate_limited` failure is possible.

## 2. Publish to PyPI (trusted publishing, no token)

`.github/workflows/publish-pypi.yml` publishes both packages from a GitHub release.

1. On https://pypi.org/manage/account/publishing/ add a **pending publisher** for each project.
   PyPI rejects two publishers with identical settings, so the environments differ:

   | Project | Owner | Repository | Workflow | Environment |
   |---|---|---|---|---|
   | `lionsearch` | `Rendord` | `lionsearch` | `publish-pypi.yml` | `pypi` |
   | `lionsearch-mcp` | `Rendord` | `lionsearch` | `publish-pypi.yml` | `pypi-mcp` |

   If PyPI says a matching publisher is already registered for a different project name, an
   earlier attempt is still listed under *Pending publishers*: delete it there, then re-add.
2. In the GitHub repo create the environments `pypi` and `pypi-mcp` (Settings, Environments) and
   add yourself as a required reviewer on both.
3. Make sure the tag matches both `pyproject.toml` versions (`0.1.0`), then create the release:
   ```bash
   gh release create v0.1.0 --generate-notes
   ```
   Approve `pypi` when GitHub asks, then `pypi-mcp`. The client is published first, then the server.
4. Verify: `uvx --refresh lionsearch-mcp stats --db /tmp/none.sqlite` (errors about the missing
   database, which proves the binary starts).

A published version can never be re-uploaded; fix problems with a new version.

## 3. Publish to npm

1. Create an account at https://www.npmjs.com/signup and enable 2FA. The `@rendord` scope is your
   username scope and exists automatically.
2. `npm login`, then, client first:
   ```bash
   npm ci
   npm run build --workspaces
   npm test --workspaces
   npm pack --dry-run --workspace typescript/client
   npm pack --dry-run --workspace typescript/mcp
   npm publish --workspace typescript/client --access public
   npm publish --workspace typescript/mcp --access public
   ```
3. Verify: `npx -y @rendord/lionsearch-mcp stats --db /tmp/none.sqlite` (errors about the missing
   database, which proves the binary starts).

npm also supports trusted publishing once the packages exist; a workflow like the PyPI one can
replace the manual step later.

## 4. Add the server to Pi and Claude Code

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
