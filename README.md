# tessera

*Full README to come once there are real metrics.*

## Design notes: security

These are deliberate changes from the original design.

- **The browser gets a verdict and a token, nothing else.** Scores and reasons stay in the
  server's database, because showing them would tell bot authors what to fix. A site that
  needs the score would use an authenticated server-to-server endpoint, which does not
  exist yet.
- **The token does not contain the score.** Tokens are signed, not encrypted, so anyone
  holding one can read it. It carries a random ID, the verdict, and issue and expiry times.
- **Each token works once, within 10 minutes.** `/verify` stores a SHA-256 hash of the
  token's ID until shortly after it expires, never the token itself. Call it once per
  submission, from your server.
- **What single use does not solve:** a person, or a bot good enough to pass, can still
  earn a new token for every submission. That needs a step-up challenge or rate limits.
- **Set `TESSERA_SECRET` in production.** Without it, tokens are signed with a public
  development secret that anyone can use. See `api/tokens.py`.
