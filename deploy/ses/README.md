# Amazon SES outbound (best-practice setup)

Usual pattern for a self-hosted mail server with weak IP reputation:

- **Stalwart** keeps owning inbound + mailbox DNS (MX, SPF, Stalwart DKIM, DMARC, SRV…) via Cloudflare Automatic DNS.
- **Amazon SES** is the outbound smart host for remote recipients (Gmail, Outlook, …).
- This folder only automates **SES-specific** work: domain identity, Easy DKIM CNAMEs, and `bounce.<domain>` MAIL FROM records.

Do **not** put SES Easy DKIM under Stalwart’s managed record set; selectors differ and both can coexist.

## One-time AWS / Cloudflare

1. Finish the SES “Get set up” wizard for `vela.bd` (Essentials, no dedicated IP, no tenants).
2. Create an IAM user (or role) with SES + enough IAM to create SMTP credentials.
3. Create a Cloudflare API token: **Zone → Zone → Read**, **Zone → DNS → Edit**, scoped to your zones.
4. Request **SES production access** (sandbox can only mail verified addresses).

## Provision a sending domain

```bash
cd deploy
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r ses/requirements.txt

export AWS_ACCESS_KEY_ID=...
export AWS_SECRET_ACCESS_KEY=...
export AWS_REGION=ap-south-1          # must match the SES console region
export CF_API_TOKEN=...

python ses/provision_domain.py vela.bd
python ses/provision_domain.py distrofyent.com
python ses/provision_domain.py ambershelf.com
```

The script:

1. Creates the SES domain identity (Easy DKIM RSA-2048)
2. Sets MAIL FROM to `bounce.<domain>` with **Use default on MX failure**
3. Upserts Cloudflare records: 3× DKIM CNAMEs, `bounce` MX + SPF TXT
4. Waits until SES marks the identity verified

## Wire Stalwart to SES (once)

1. SES console → **SMTP settings → Create SMTP credentials**. Save username + password.
2. On the VPS, append to `/etc/stalwart/stalwart.env` (mode `0640`, `root:stalwart`):

```bash
SES_SMTP_PASSWORD='the-smtp-password'
```

3. Set the SMTP username on the `ses` route (password stays in the env file, not in git):

```bash
export STALWART_URL=https://mail.distrofyent.com
export STALWART_USER='admin@distrofyent.com'
# STALWART_PASSWORD=...

# Replace the placeholder in plan.ndjson, then:
#   authUsername: "<smtp-username>"
# host must be email-smtp.<your-region>.amazonaws.com

deploy/deploy.sh stalwart
ssh ubuntu@158.69.221.107 'sudo systemctl restart stalwart'
```

`plan.ndjson` already contains:

- Relay route `ses` → SES SMTP `:587` STARTTLS, password from `SES_SMTP_PASSWORD`
- Outbound strategy: local domains → `local`, everything else → `ses`

## Verify

Send from a mailbox to Gmail → Show original:

- SPF / DKIM / DMARC should pass
- SES console → Sending statistics should show the message accepted

## What we deliberately skip

| Feature | Why skipped |
| --- | --- |
| Dedicated IPs | Costly; needs high steady volume |
| Virtual Deliverability Manager | Paid analytics; optional later |
| Engagement tracking | Rewrites links; wrong for staff mailbox mail |
| Tenant management | Multi-customer ESP feature |

## Adding a new brand domain later

1. Add the domain in Stalwart (Automatic DNS + Automatic DKIM + Automatic cert), as in the main deploy README.
2. Run `python ses/provision_domain.py newbrand.example`.
3. No Stalwart relay change needed if the `ses` route is already global.
