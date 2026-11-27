# Bulwark webmail

Browser inbox for Stalwart (mail, calendar, contacts, files over JMAP).

| Piece | Value |
| --- | --- |
| Public URL | `https://webmail.distrofyent.com` |
| JMAP / mail API | `https://mail.distrofyent.com` |
| Container | `ghcr.io/bulwarkmail/webmail:1` on Docker network `distrofy-net` |

Stalwart stays on systemd; Bulwark is only the web UI.

## 1. DNS (Cloudflare)

Add for `distrofyent.com`:

| Type | Name | Content | Proxy |
| --- | --- | --- | --- |
| A or CNAME | `webmail` | same as your other web hostnames (or the VPS IP) | match your other sites |

## 2. Stalwart: allow browser CORS

Bulwark and Stalwart are different origins, so turn on permissive CORS:

**WebUI:** Settings → Network → HTTP → Security → **Permissive CORS policy** = on  

Or with CLI:

```bash
stalwart-cli update Http --field usePermissiveCors=true
stalwart-cli create Action/ReloadSettings
```

## 3. Start Bulwark on the VPS

```bash
# copy deploy/bulwark/ to the VPS, then:
cd /path/to/bulwark
docker compose up -d
docker logs bulwark --tail 80
```

Confirm the container is on `distrofy-net` (same network as `distrofy-gateway`).

## 4. Caddy site

Copy `deploy/caddy/webmail.caddy` into the gateway sites dir (same place as `mail.caddy`), then reload Caddy — or extend `deploy/deploy.sh` the same way as the mail site.

## 5. First-time setup

1. Open `https://webmail.distrofyent.com`
2. If the wizard asks for a setup token: `docker logs bulwark` and copy the `SETUP REQUIRED` token
3. JMAP server URL: `https://mail.distrofyent.com`
4. Set an admin password for Bulwark’s own admin console (not the mailbox password)
5. Leave OAuth off for now (password login with Stalwart accounts is enough)

## 6. Sign in

Users open `https://webmail.distrofyent.com` and sign in with their full address + mailbox password, e.g. `dev@vela.bd`.

## Notes

- Need **Bulwark ≥ 1.18** if Stalwart is 1.x; pin `:1` or a specific tag.
- Outlook/IMAP keep working; Bulwark is an extra client.
- Optional later: Bulwark admin → Authentication → **Set up with Stalwart** for OAuth / 2FA self-service.
