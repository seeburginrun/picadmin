# Security

## What picadmin protects, and what it doesn't

Run picadmin on your own home network only, and don't open it to the internet.

- The admin page asks for a password, but sends it over plain HTTP, so anyone who can watch your
  network traffic can read it.
- If you install with `--no-password`, anyone on your network can use the admin page until you set
  a password with `sudo picadmin-passwd`.
- Calls from the Picade itself don't need the password.
- The RomM token and scraper logins you save are kept unencrypted on the Picade. The page never
  shows them again, but anyone who can sign in to the Picade over SSH can read them.
- Don't run a reverse proxy on the Picade itself in front of picadmin. Every visitor would look like a call
  from the Picade, which needs no password for some actions.

Please don't report these known limits as vulnerabilities.

## Report a vulnerability

Report anything else privately through GitHub: open the repository's **Security** tab and click
**Report a vulnerability**. Please don't open a public issue for a security problem.

Include the picadmin version (at the foot of the admin page, or in `VERSION`), what you did and
what happened. You'll get a reply within 14 days. picadmin is a hobby project, so fixes go into
the next release with no fixed timescale.

Only the latest release gets security fixes.
